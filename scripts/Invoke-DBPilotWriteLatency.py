"""Run the approved, time-bounded insert/update rollback diagnostic."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
import json
import ntpath
import os
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import sys
from threading import Thread
from time import perf_counter, perf_counter_ns
from uuid import uuid4


mixed_path = Path(__file__).with_name("Invoke-DBPilotMixedValidation.py")
spec = spec_from_file_location("latency_mixed", mixed_path)
mixed = module_from_spec(spec)
spec.loader.exec_module(mixed)
four, paired, xe, study, ROOT = mixed.four, mixed.paired, mixed.xe, mixed.study, mixed.ROOT
from dbpilot_twin.session_guard import SessionGuard, snapshot
import write_latency_worker as worker


WORKER = mixed.WORKER.with_name("write_latency_worker.py")
EARLIER_RUNS = (
    ROOT / ".dbpilot-validation/mixed-workload/run-9241437ee2f24e56af214493bc28db86",
    ROOT / ".dbpilot-validation/mixed-workload/run-b8ddd7ba38854b79a355e6366417153b",
)
CAP_SECONDS = 1200
MAIN = ((3, 1, worker.KINDS), (5, 1, worker.KINDS[::-1]),
        (8, 4, worker.KINDS), (11, 4, worker.KINDS[::-1]))
CALIBRATE = ("reference", "xe", "timed", "detailed")
CAL = ((14, CALIBRATE), (16, CALIBRATE[::-1]))
WAIT_FIELDS = ("count", "total_ms", "signal_ms")
LOG_FIELDS = ("writes", "bytes", "stall_ms", "size_bytes")


def previous():
    result = mixed.prior_archives()
    for folder in EARLIER_RUNS:
        manifest = json.loads((folder / "sha256.json").read_bytes())
        if any(study.previous.file_hash(folder / name) != digest for name, digest in manifest.items()):
            raise study.SafetyError("Önceki karma koşunun arşiv özeti eşleşmedi.")
        result[folder.name] = study.previous.file_hash(folder / "sha256.json")
    return result


def counters(master, database_id, spids):
    started = perf_counter_ns()
    placeholders = ",".join("?" for _ in spids)
    waits = study.rows(master, f"""
        SELECT w.session_id,w.wait_type,w.waiting_tasks_count,w.wait_time_ms,w.signal_wait_time_ms
        FROM sys.dm_exec_session_wait_stats AS w
        JOIN sys.dm_exec_sessions AS s ON s.session_id=w.session_id
        WHERE s.database_id=? AND w.session_id IN ({placeholders})
        ORDER BY w.session_id, w.wait_type;
    """, database_id, *spids)
    log = study.rows(master, """
        SELECT f.file_id, v.num_of_writes, v.num_of_bytes_written, v.io_stall_write_ms, v.size_on_disk_bytes
        FROM sys.dm_io_virtual_file_stats(?,NULL) AS v
        JOIN sys.master_files AS f ON f.database_id=v.database_id AND f.file_id=v.file_id
        WHERE v.database_id=? AND f.type=1 ORDER BY f.file_id;
    """, database_id, database_id)
    if not log:
        raise study.SafetyError("Araştırma ikizinin log dosyası sayacı bulunamadı.")
    return {"readNs": started, "finishedNs": perf_counter_ns(),
            "wait": [list(row) for row in waits], "log": [list(row) for row in log]}


def delta(before, after):
    earlier = {(spid, kind): values for spid, kind, *values in before["wait"]}
    current = {(spid, kind): values for spid, kind, *values in after["wait"]}
    if earlier.keys() - current.keys():
        raise study.SafetyError("SQL oturum bekleme sayacı sıfırlandı veya oturum kayboldu.")
    waits = []
    for (spid, kind), got in current.items():
        diff = [a - b for a, b in zip(got, earlier.get((spid, kind), (0, 0, 0)), strict=True)]
        if min(diff) < 0:
            raise study.SafetyError("SQL oturum bekleme sayacı geriledi.")
        if any(diff):
            waits.append({"session_id": spid, "type": kind, **dict(zip(WAIT_FIELDS, diff, strict=True))})
    if [row[0] for row in before["log"]] != [row[0] for row in after["log"]]:
        raise study.SafetyError("Araştırma ikizinin log dosyası listesi değişti.")
    log = {field: sum(a[i] - b[i] for a, b in zip(after["log"], before["log"], strict=True))
           for i, field in enumerate(LOG_FIELDS, 1)}
    if any(log[field] < 0 for field in LOG_FIELDS[:3]):
        raise study.SafetyError("Log dosyası yazma sayaçları geriledi.")
    return waits, log


def launch(stack, folder, owner, token, label, kind, mode, calls, deadline):
    folder.mkdir()
    path = folder / "request.json"
    study.store(path, {"owner": owner, "token": token, "label": label, "kind": kind, "mode": mode,
                       "calls": calls, "deadlineUtc": deadline})
    pipe = Queue()
    error = stack.enter_context((folder / "worker-stderr.log").open("xb"))
    process = subprocess.Popen([sys.executable, "-B", "-X", "utf8", str(WORKER), str(path)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=error,
                               text=True, encoding="utf-8", cwd=folder)
    thread = Thread(target=paired.read_messages, args=(process.stdout, pipe, folder / "worker-stdout.jsonl"), daemon=True)
    thread.start()
    return {"folder": folder, "pipe": pipe, "process": process, "thread": thread, "label": label}


def metric_columns(samples):
    metrics = {}
    for field, series in zip(worker.FIELDS, zip(*samples, strict=True), strict=True):
        if series[0] is None:
            continue
        valid = [x if field == "pending_log_bytes" else x / 1e6 for x in series if x >= 0]
        metrics[field] = {"stats": study.latency(valid), "negative": len(series) - len(valid),
                          "zero": series.count(0)}
    return metrics


def collect(folder, workers, ready, signals, measured, calls, kind, mode):
    raw = [json.loads((w["folder"] / "worker-result.json").read_bytes()) for w in workers]
    for w, row, r, signal, m in zip(workers, raw, ready, signals, measured, strict=True):
        if (row["label"] != w["label"] or row["identity"] != r["identity"] or row["kind"] != kind
                or row["mode"] != mode or row["failure"] or signal["failure"] or signal["completed"] != calls
                or len(row["samples"]) != calls or any(row[k] != m[k] for k in ("gateNs", "startNs", "endNs", "completed"))
                or any(len(sample) != len(worker.FIELDS) or sample[0] != sample[1] + sample[2]
                       or sample[0] <= 0 for sample in row["samples"])):
            raise study.SafetyError(f"İstemci ham yazma ölçümü doğrulanamadı: {folder.name}, {w['label']}")
    return [sample for row in raw for sample in row["samples"]]


def arm(capture, guard, folder, owner, label, kind, mode, clients, calls, limit, fingerprint, expected_context):
    folder.mkdir()
    before_state = mixed.verify_state(guard, owner, fingerprint, f"{folder.name}:initial-state")
    study.store(folder / "state-before.json", before_state)
    now = perf_counter()
    deadline = min(limit, now + 48)
    if deadline - now < 20:
        raise TimeoutError("Kalan süre güvenli kol kapanışına yetmiyor.")
    end_ns = perf_counter_ns() + int((deadline - now) * 1e9)
    expires = datetime.now(UTC) + timedelta(seconds=deadline - now)
    exits = deadline + 14
    workers, records = [], None
    running = False
    with ExitStack() as stack:
        try:
            for i in range(1, clients + 1):
                workers.append(launch(stack, folder / f"client-{i}", owner, capture.token, f"{label}c{i}",
                                      kind, mode, calls, expires))
            ready = [paired.await_message(w["pipe"], "ready", min(now + 22, deadline)) for w in workers]
            allowed = {(r["identity"]["SessionId"], mixed.protocol.APP, r["processId"]) for r in ready}
            guard.check_workers(f"{folder.name}:ready", allowed, ready=True,
                                configuration_ok=(len(allowed) == clients and
                                                  all(paired.context_key(r["identity"]) == expected_context for r in ready) and
                                                  all(r["warmups"] == worker.WARMUPS for r in ready)))
            study.store(folder / "ready.json", ready)
            if mode in worker.XE_MODES:
                capture.start()
                running = True
            spids = sorted(spid for spid, _, _ in allowed)
            before = counters(capture.master, capture.database_id, spids)
            gate = perf_counter_ns() + four.GATE_LEAD_NS
            for w in workers:
                four.tell(w, f"GO {gate}")
            measured = [paired.await_message(w["pipe"], "measured", exits) for w in workers]
            after = counters(capture.master, capture.database_id, spids)
            study.store(folder / "counters.json", {"before": before, "after": after})
            study.store(folder / "measured.json", measured)
            starts = [r["startNs"] for r in measured]
            ends = [r["endNs"] for r in measured]
            if (any(r["gateNs"] != gate or r["completed"] != calls
                    or not gate <= r["startNs"] <= gate + four.START_TOLERANCE_NS
                    or not r["startNs"] < r["endNs"] <= end_ns for r in measured) or min(ends) <= max(starts)):
                raise study.SafetyError("Yazma ölçüm penceresi veya çağrı sayısı doğrulanamadı.")
            guard.check_workers(f"{folder.name}:measured", allowed, ready=True)
            for w in workers:
                four.tell(w, "FINALIZE")
            signals = [paired.await_message(w["pipe"], "done", exits) for w in workers]
        finally:
            try:
                for w in workers:
                    w["process"].stdin.close()
                exit_codes = [w["process"].wait(timeout=max(.1, exits - perf_counter())) for w in workers]
                for w in workers:
                    w["thread"].join(timeout=1)
            finally:
                if running:
                    records = capture.finish(folder)
                    study.store(folder / "decoded.json", records)
    if any(exit_codes):
        raise study.SafetyError(f"Yazma işçileri güvenli kapanmadı: {exit_codes}")
    mixed.wait_for_disconnect(guard, allowed, f"{folder.name}:disconnect")
    after_state = mixed.verify_state(guard, owner, fingerprint, f"{folder.name}:final-state")
    study.store(folder / "state-after.json", after_state)
    samples = collect(folder, workers, ready, signals, measured, calls, kind, mode)
    waits, log = delta(before, after)
    totals = defaultdict(Counter)
    for item in waits:
        totals[item["type"]].update({field: item[field] for field in WAIT_FIELDS})
    wall = (max(ends) - gate) / 1e9
    result = {"kind": kind, "mode": mode, "clients": clients, "calls": len(samples), "wall_s": wall,
              "throughput": len(samples) / wall, "metrics": metric_columns(samples), "waits": waits,
              "wait_totals": totals, "log": log, "state_probe_s": before_state["seconds"] + after_state["seconds"],
              "counters_probe_s": ((before["finishedNs"] - before["readNs"]) +
                                   (after["finishedNs"] - after["readNs"])) / 1e9,
              "start_lag_ms": (max(starts) - gate) / 1e6,
              "overlap_pct": 100 * (min(ends) - max(starts)) / (max(ends) - gate)}
    if records is not None:
        expected = Counter({(w["label"], r["identity"]["SessionId"], kind): calls
                            for w, r in zip(workers, ready, strict=True)})
        observed = Counter((e["label"], e["session_id"], e["kind"]) for e in records)
        if observed != expected or len({e["sequence"] for e in records}) != len(records):
            raise study.SafetyError("XE olayları istemci, işlem türü ve ölçüm çağrılarıyla eşleşmedi.")
        result["xe"] = {"count": len(records), "engine_ms": study.latency([e["duration"] / 1000 for e in records]),
                        "cpu_ms": study.latency([e["cpu_time"] / 1000 for e in records]),
                        **{key: sum(e[key] for e in records) for key in ("logical_reads", "physical_reads", "writes")}}
    study.store(folder / "result.json", result)
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--execute", required=True, action="store_true")
    parser.parse_args()
    token = uuid4().hex
    folder = ROOT / ".dbpilot-validation/write-latency" / f"run-{token}"
    source = folder / "source"
    source.mkdir(parents=True)
    for path in (Path(__file__), mixed_path, WORKER, Path(mixed.protocol.__file__),
                 Path(sys.modules[SessionGuard.__module__].__file__), Path(study.__file__),
                 Path(xe.__file__), Path(paired.__file__), Path(four.__file__),
                 WORKER.with_name("python_worker.py"), *WORKER.parent.glob("*.sql")):
        shutil.copy2(path, source / path.name)
    prior = previous()
    state = json.loads((xe.PREVIOUS_RUN / "session.json").read_bytes())
    owner, fingerprint = state["restore"]["owner"], state["target_after"]
    expected_context = paired.context_key(json.loads((EARLIER_RUNS[0] / "pilot/ready.json").read_bytes())[0]["identity"])
    study.store(folder / "preregistration.json", {
        "registered_utc": study.previous.utc(), "target": study.DATABASE, "max_seconds": CAP_SECONDS,
        "pilot": {"clients": 4, "calls_per_client": worker.PILOT_CALLS, "kinds": worker.KINDS},
        "main": MAIN, "roles": CAL, "calibration_kind": "guncelleme", "calibration_clients": 4,
        "sample_mode": {"calls_per_kind": worker.LOG_SAMPLES, "clients": 1, "position": "after calibration if time remains"},
        "warmups": worker.WARMUPS, "calls_per_client": worker.CALLS,
        "aa_pct": 5, "overhead_pct": 5, "ci": 95, "required_confirmation_blocks": 6,
        "decision": "diagnostic, no acceptance or training labels from two blocks",
        "stop_rule": "stop at first safety or integrity failure; no live retries",
    })
    started = perf_counter()
    report = {"started_utc": study.previous.utc(), "status": "başladı", "pilot": [], "main": [],
              "calibration": [], "log_samples": [], "prior_before": prior}
    study.store(folder / "session.json", report)
    print(folder, flush=True)
    study.pyodbc.pooling = False
    os.environ["PYTHONIOENCODING"] = "utf-8"
    lab = study.Lab(study.pyodbc.connect)
    capture = None

    def record_guard(diagnostic):
        with (folder / "session-guard.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(diagnostic, ensure_ascii=False) + "\n")

    try:
        with lab.exclusive() as master:
            guard = SessionGuard(master, study.DATABASE, record_guard)
            inventory, sessions = study.inventory(master), xe.existing_sessions(master)
            dbid, directory = xe.verify_catalog(master)
            if shutil.disk_usage(ntpath.splitdrive(directory)[0] + "\\").free < 1024**3:
                raise study.SafetyError("XE dosyaları için yeterli alan yok.")
            report["target_dbid"] = dbid
            report["initial_state"] = mixed.verify_state(guard, owner, fingerprint, "run:initial-state")
            mixed.verify_write_target(owner)
            capture = mixed.MixedCapture(master, lab, token, directory, dbid, started + 1110, folder)
            limit = started + 1080

            def measure(name, label, kind, mode, clients, calls, hard_limit=limit):
                return arm(capture, guard, folder / name, owner, label, kind, mode, clients,
                           calls, hard_limit, fingerprint, expected_context)

            def save():
                study.store(folder / "session.json", report)

            try:
                capture.create(folder)
                for kind in worker.KINDS:
                    pilot = measure(f"pilot-{kind}", "p00", kind, "detailed", 4, worker.PILOT_CALLS, started + 140)
                    report["pilot"].append(pilot)
                    save()
                    if any(pilot["metrics"][field]["negative"] or not pilot["metrics"][field]["stats"]
                           for field in ("begin", "dml_batch", "rollback")):
                        raise study.SafetyError("SQL aşama saati ön denetimden geçmedi.")
                print("İki yazma ön denetimi geçti. 256 çağrı ve XE olayı eşleşti.", flush=True)
                for i, (minute, clients, order) in enumerate(MAIN, 1):
                    xe.until(started, minute)
                    block = []
                    report["main"].append(block)
                    for kind in order:
                        block.append(measure(f"main-{i}-{kind}", f"p{i:02d}", kind, "detailed", clients, worker.CALLS))
                        save()
                    print(f"Yazma ana tanı bloku {i}/4 tamamlandı.", flush=True)
                for i, (minute, modes) in enumerate(CAL, 1):
                    xe.until(started, minute)
                    block = []
                    report["calibration"].append(block)
                    for mode in modes:
                        block.append(measure(f"cal-{i}-{mode}", f"p{10+i:02d}", "guncelleme", mode, 4, worker.CALLS))
                        save()
                    print(f"Ölçüm ek yükü tanı bloku {i}/2 tamamlandı.", flush=True)
                if perf_counter() < limit - 45:
                    for kind in worker.KINDS:
                        report["log_samples"].append(measure(f"log-{kind}", "p20", kind, "log-sample", 1, worker.LOG_SAMPLES))
                        save()
                report["status"] = "tamamlandı"
            finally:
                report["cleanup"] = capture.remove()
                report["inventory_unchanged"] = study.inventory(master) == inventory
                report["sessions_unchanged"] = xe.existing_sessions(master) == sessions
                remaining = snapshot(master, study.DATABASE)
                report["remaining_target_sessions"] = [row for row in remaining if row["in_target"]]
                guard.idle("run:closing", remaining)
                report["final_state"] = mixed.verify_state(guard, owner, fingerprint, "run:final-state")
    except Exception as error:
        report.update(status="eksik", failure=f"{type(error).__name__}: {error}")
        print(report["failure"], flush=True)
    finally:
        if capture and capture.owned and not report.get("cleanup", {}).get("removed"):
            with lab.session(xe.safety.Target.MASTER) as master:
                report["cleanup"] = xe.cleanup(master, capture.name)
        report["prior_after"] = previous()
        report["elapsed_s"] = perf_counter() - started
        report["finished_utc"] = study.previous.utc()
        if (report["elapsed_s"] >= CAP_SECONDS or report["prior_after"] != prior
                or (report["status"] == "tamamlandı" and not
                    (report["inventory_unchanged"] and report["sessions_unchanged"] and report["final_state"]))):
            report.update(status="eksik", failure="Süre, oturum veya bütünlük denetimi geçersiz.")
        study.store(folder / "session.json", report)
        study.publish_hashes(folder)
    return int(report["status"] != "tamamlandı")


if __name__ == "__main__":
    raise SystemExit(main())
