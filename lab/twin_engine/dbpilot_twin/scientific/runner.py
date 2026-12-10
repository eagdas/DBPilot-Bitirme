from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from hashlib import sha256
import json
from statistics import quantiles
from threading import Barrier, BrokenBarrierError, Event
from time import perf_counter_ns, thread_time_ns

from ..benchmark import counters, execution_delta, workload_batch
from ..profiles.model import identifier
from ..results import distribution, error_info, json_text
from ..safety import CROSSOVER_TWINS, OWNER_PROPERTY, SCIENCE_TWINS, STABILITY_TWINS, MeasurementError, SafetyError, Target, execute, owner_marker, require_owner, rows, value
from .journal import PackedJournal, read_records
from .telemetry import busy_pct, windows_cpu_ticks


MODES = ("reference", "light", "detail", "packed", "spool")
COMMIT_TARGETS = (*SCIENCE_TWINS[Target.SOURCE], *STABILITY_TWINS[Target.SOURCE])
EXPERIMENT_TARGETS = {target for collection in (SCIENCE_TWINS, STABILITY_TWINS, CROSSOVER_TWINS) for pair in collection.values() for target in pair}
PHASE_NAMES = ("cpu_ms", "logical_reads", "physical_reads", "physical_writes", "wait_ms", "lock_wait_ms", "lock_wait_count")
GUARD = """
    IF DB_NAME()<>? OR NOT EXISTS (
        SELECT 1 FROM sys.extended_properties WHERE class=0 AND name=? AND CONVERT(nvarchar(256),value)=?
    ) THROW 51051, 'Deney kapsam ve sahiplik denetimi basarisiz.', 1;
"""


def permit(target, transaction):
    if not isinstance(target, Target) or target not in EXPERIMENT_TARGETS:
        raise SafetyError("Ölçüm yalnızca Aşama 5B ikizlerinde çalışabilir.")
    if transaction not in {"rollback", "commit"} or (transaction == "commit" and target not in COMMIT_TARGETS):
        raise SafetyError("Kalıcı işlem yalnızca izinli sentetik Aşama 5B ikizlerinde çalışabilir.")


def phase_counters(connection):
    session = tuple(rows(connection, """
        SELECT cpu_time,logical_reads,reads,writes FROM sys.dm_exec_sessions WHERE session_id=@@SPID
    """)[0])
    waits = tuple(rows(connection, """
        SELECT COALESCE(SUM(wait_time_ms),0),
               COALESCE(SUM(CASE WHEN wait_type LIKE N'LCK[_]M[_]%' THEN wait_time_ms ELSE 0 END),0),
               COALESCE(SUM(CASE WHEN wait_type LIKE N'LCK[_]M[_]%' THEN waiting_tasks_count ELSE 0 END),0)
        FROM sys.dm_exec_session_wait_stats WHERE session_id=@@SPID
    """)[0])
    return dict(zip(PHASE_NAMES, (*session, *waits), strict=True))


def statement(connection, sql, args, read):
    with closing(connection.cursor()) as cursor:
        cursor.execute(sql, *args)
        answer = None
        while True:
            if read and cursor.description is not None:
                dataset = cursor.fetchall()
                answer = tuple(dataset[0]) if len(dataset) == 1 else None
            elif not read and cursor.description is None and cursor.rowcount >= 0 and answer is None:
                answer = cursor.rowcount
            if not cursor.nextset():
                return answer


def measured_call(connection, compiled, guard_args, mode, transaction, plan_cache):
    work, batch, marker = compiled
    read = work.kind == "okuma"
    timed = mode != "reference"
    overhead = 0
    event = {}
    if mode == "detail":
        start = perf_counter_ns()
        prior = counters(connection, marker)
        overhead += perf_counter_ns() - start
    if not read:
        start = perf_counter_ns() if timed else 0
        execute(connection, "BEGIN TRANSACTION;")
        if timed:
            event["begin_us"] = (perf_counter_ns() - start) / 1000
    try:
        start = perf_counter_ns() if timed else 0
        observed = statement(connection, batch, (*guard_args, *work.parameters.values()), read)
        if timed:
            event["client_us"] = (perf_counter_ns() - start) / 1000
        if observed != work.expected:
            raise MeasurementError(f"{work.name}: sorgu sonucu eşleşmedi.", {**event, "result": observed})
        if not read and transaction == "commit":
            start = perf_counter_ns()
            execute(connection, "COMMIT TRANSACTION; IF @@TRANCOUNT<>0 THROW 51052,'Transaction open.',1;")
            event["commit_us"] = (perf_counter_ns() - start) / 1000
        if mode == "detail":
            start = perf_counter_ns()
            current = counters(connection, marker)
            data = execution_delta(prior, current, work, {**event, "result": observed})
            _, elapsed, cpu, logical, writes, physical = data
            event.update(engine_us=elapsed, cpu_us=cpu, logical_reads=logical, logical_writes=writes, physical_reads=physical)
            if work.name not in plan_cache:
                handle = next(key[0] for key, item in current.items() if item[0] - prior.get(key, (0,))[0] == 1)
                xml = value(connection, "SELECT CONVERT(nvarchar(max),query_plan) FROM sys.dm_exec_query_plan(CONVERT(varbinary(64),?,1))", handle)
                plan_cache[work.name] = xml
            overhead += perf_counter_ns() - start
            event["diagnostic_us"] = overhead / 1000
    finally:
        if not read and "commit_us" not in event:
            start = perf_counter_ns() if timed else 0
            # Geri alma ve işlem sayacı tek SQL çağrısında denetlenir.
            execute(connection, "IF XACT_STATE()<>0 ROLLBACK TRANSACTION; IF @@TRANCOUNT<>0 THROW 51052,'Transaction open.',1;")
            if timed:
                event["rollback_us"] = (perf_counter_ns() - start) / 1000
    return observed, event


def latency(values):
    summary = distribution(values)
    if summary and len(values) >= 200:
        summary["p99"] = quantiles(values, n=100, method="inclusive")[98]
    return summary


def raw_summaries(folder, recipes=None):
    observations = defaultdict(lambda: defaultdict(list))
    for file in sorted(folder.glob("client-*.jsonl")):
        with file.open(encoding="utf-8") as stream:
            for line in stream:
                item = json.loads(line)
                for group in ("tum", item["kind"], f"sorgu/{item['query']}"):
                    for key, measured in item["timing"].items():
                        observations[group][key].append(measured)
    if recipes is not None:
        for client, workloads in enumerate(recipes):
            for _, kind, query, timing in read_records(folder / f"client-{client}.bin", workloads):
                for group in ("tum", kind, f"sorgu/{query}"):
                    for key, measured in timing.items():
                        observations[group][key].append(measured)
    return {group: {metric: latency(values) for metric, values in metrics.items()} for group, metrics in observations.items()}


def run_arm(lab, target, owner, directory, tag, recipes, schedules, mode, *, warmup=8, transaction="rollback",
            warmup_plans=None, stability=False, deadline_ns=None):
    permit(target, transaction)
    if mode not in MODES or len(recipes) != len(schedules) or not schedules or any(not plan for plan in schedules):
        raise ValueError("Ölçüm modu veya istemci planı geçersiz.")
    if max(map(len, schedules)) > 5000:
        raise ValueError("İstemci başına çağrı üst sınırı aşıldı.")
    if transaction == "commit" and (mode not in {"light", "packed"} or warmup or warmup_plans):
        raise SafetyError("COMMIT pilotu yalnızca hafif, yazma ısınması olmayan modda çalışır.")
    if warmup_plans is not None and len(warmup_plans) != len(schedules):
        raise ValueError("Isınma planının istemci sayısı uyuşmuyor.")
    binary = mode in {"packed", "spool"}
    directory.mkdir()
    host = {}
    barrier = Barrier(len(schedules), action=(lambda: host.update(start=windows_cpu_ticks())) if stability else None, timeout=60)
    drained = Barrier(len(schedules), action=lambda: host.update(end=windows_cpu_ticks()), timeout=60) if stability else None
    cancelled = Event()

    def worker(client):
        schedule = schedules[client]
        guard_args = target.value, OWNER_PROPERTY, owner_marker(owner, target)
        compiled = [(work, GUARD + workload_batch(work, marker), marker) for work in recipes[client]
                    for marker in (f"/* DBPilot5B {tag} {client} {work.name} */",)]
        plans = {}
        expected_bytes = [(json_text(work.expected) + "\n").encode("utf-8") for work in recipes[client]] if stability else None
        state = {"client": client, "done": 0, "errors": [], "journal_probe_us": []}
        checked = sha256()
        current = None
        try:
            start = perf_counter_ns()
            with lab.session(target) as connection, ExitStack() as stack:
                ready = perf_counter_ns()
                require_owner(connection, target, owner)
                state["connection_setup_us"] = (ready - start) / 1000
                state["initial_owner_us"] = (perf_counter_ns() - ready) / 1000
                identity = {work.identity_insert for work in recipes[client] if work.identity_insert}
                if len(identity) > 1:
                    raise SafetyError("Oturum bir kimlik ekleme tablosuyla sınırlıdır.")
                if identity:
                    table = ".".join(map(identifier, next(iter(identity))))
                    execute(connection, f"SET IDENTITY_INSERT {table} ON;")
                if binary:
                    stream = stack.enter_context((directory / f"client-{client}.bin").open("xb", buffering=0))
                    journal = PackedJournal(stream, len(schedule), spool=mode == "spool")
                    stack.callback(journal.flush)
                elif mode != "reference":
                    stream = stack.enter_context((directory / f"client-{client}.jsonl").open("x", encoding="utf-8", buffering=65536, newline="\n"))
                warm_times = defaultdict(list)
                warmup_sequence = schedule[:warmup] if warmup_plans is None else warmup_plans[client]
                for ordinal, number in enumerate(warmup_sequence):
                    if deadline_ns is not None and ordinal % 16 == 0 and perf_counter_ns() >= deadline_ns:
                        raise TimeoutError("Ön kayıtlı oturum bütçesi tükendi.")
                    warm_start = perf_counter_ns() if stability else 0
                    measured_call(connection, compiled[number], guard_args, "reference", "rollback", plans)
                    if stability:
                        warm_times[compiled[number][0].name].append((perf_counter_ns() - warm_start) / 1000)
                if stability:
                    state["warmup"] = {name: {"n": len(times), "first_half": latency(times[:len(times)//2]),
                                               "second_half": latency(times[len(times)//2:])} for name, times in warm_times.items()}
                before = phase_counters(connection) if mode != "reference" or stability else None
                waiting = perf_counter_ns()
                barrier.wait()
                cpu_start = thread_time_ns() if stability else None
                state["start_ns"] = perf_counter_ns()
                state["start_barrier_us"] = (state["start_ns"] - waiting) / 1000
                for ordinal, number in enumerate(schedule):
                    if cancelled.is_set():
                        break
                    current = ordinal
                    if deadline_ns is not None and ordinal % 16 == 0 and perf_counter_ns() >= deadline_ns:
                        raise TimeoutError("Ön kayıtlı oturum bütçesi tükendi.")
                    observed, timing = measured_call(connection, compiled[number], guard_args, mode, transaction, plans)
                    checked.update(expected_bytes[number] if stability else (json_text(observed) + "\n").encode("utf-8"))
                    work = compiled[number][0]
                    if mode != "reference":
                        probe = perf_counter_ns() if ordinal % (64 if stability else 16) == 0 else None
                        if binary:
                            journal.append(ordinal, number, timing)
                        else:
                            stream.write(json_text({"ordinal": ordinal, "kind": work.kind, "query": work.name, "result": observed, "timing": timing}) + "\n")
                        if probe is not None:
                            state["journal_probe_us"].append((perf_counter_ns() - probe) / 1000)
                    state["done"] += 1
                state["end_ns"] = perf_counter_ns()
                if stability:
                    state["python_thread_cpu_us"] = (thread_time_ns() - cpu_start) / 1000
                    drained.wait()
                if before is not None:
                    after = phase_counters(connection)
                    state["phase_counters"] = {key: after[key] - before[key] for key in PHASE_NAMES}
                    if min(state["phase_counters"].values()) < 0:
                        raise MeasurementError("Oturum sayacı ölçüm sırasında geriledi.")
                    if mode != "reference":
                        flush = perf_counter_ns()
                        (journal.flush if binary else stream.flush)()
                        state["flush_us"] = (perf_counter_ns() - flush) / 1000
                if plans:
                    with (directory / f"plans-{client}.json").open("x", encoding="utf-8") as file:
                        file.write(json_text(plans))
        except (Exception, KeyboardInterrupt) as error:
            cancelled.set()
            barrier.abort()
            if drained is not None:
                drained.abort()
            state["errors"].append({"ordinal": current, **error_info(error),
                                    "cancelled_barrier": isinstance(error, BrokenBarrierError)})
        state["result_sha256"] = checked.hexdigest()
        return state

    with ThreadPoolExecutor(max_workers=len(schedules)) as pool:
        workers = list(pool.map(worker, range(len(schedules))))
    errors = [error for worker_ in workers for error in worker_["errors"]]
    completed = all(worker_["done"] == len(schedule) for worker_, schedule in zip(workers, schedules, strict=True)) and not errors
    wall = None
    if completed:
        wall = (max(w["end_ns"] for w in workers) - min(w["start_ns"] for w in workers)) / 1e9
    summaries = raw_summaries(directory, recipes if binary else None) if completed and mode != "reference" else {}
    totals = Counter()
    for w in workers:
        totals.update(w.get("phase_counters", {}))
    return {"target": target.value, "mode": mode, "transaction": transaction, "complete": completed, "wall_seconds": wall,
            "throughput": sum(w["done"] for w in workers) / wall if wall else None, "workers": workers,
            "summaries": summaries, "phase_totals": dict(totals), "errors": errors,
            **({"windows_cpu_busy_pct": busy_pct(host.get("start"), host.get("end"))} if stability else {})}
