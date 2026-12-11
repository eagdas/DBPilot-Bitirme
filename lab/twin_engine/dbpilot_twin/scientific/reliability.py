"""5B.3, tek hedeften başlayarak ölçüm güvenilirliğini ayrıştırır."""

from argparse import ArgumentParser
from dataclasses import asdict
from hashlib import sha256
import json
from math import ceil, log, log1p
import ntpath
from pathlib import Path
from random import Random
import re
from statistics import median, stdev
from time import perf_counter_ns, sleep
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pyodbc

from ..__main__ import monitor_sessions, utc
from ..profiles import LAB
from ..results import error_info
from ..safety import RELIABILITY_TWINS, Lab, MeasurementError, RestoreBlocked, SafetyError, atomic_owner, lab_file, literal, require_owner, value
from ..scenario import capture, digest, store
from ..twins import named_rows, prepare, restore_sessions, restore_twin, verify_index_delta
from .reliability_probe import engine_delta, observe, sql_loop
from .runner import run_arm
from .stability import warmups
from .statistics import effects
from .study import environment, install, make_recipes, publish_hashes, ratios


TARGET = RELIABILITY_TWINS[1]
CASES = (("read1-short", "read", 1, 40), ("read1-long", "read", 1, 260),
         ("read4", "read", 4, 200), ("read8", "read", 8, 180),
         ("insert4", "insert", 4, 200), ("update4", "update", 4, 200), ("mixed4", "mixed", 4, 200))
ORDERS = (("ref", "a", "server", "b"), ("a", "b", "ref", "server"),
          ("b", "server", "a", "ref"), ("server", "ref", "b", "a"))
POLICY = {"protocol": "s5b3-reliability-v1", "seed": 20261211053, "equivalence_pct": 5, "observer_pct": 5,
          "pilot_budget_s": 480, "study_max_s": 1260, "min_blocks": 8, "max_blocks": 12,
          "target_window_s": 2.6, "minimum_accepted_arm_s": 1.5, "calls_cap": 1200,
          "bootstrap_draws": 10000, "warmup_per_template": 24, "training_eligible": False,
          "ab_priority": ["read1-long", "read4", "read8", "mixed4", "insert4", "update4"],
          "stop": "Ölçüm hatası, süre sınırı veya ön kayıtlı blok sayısı. Otomatik tekrar yok."}


def schedule_for(kind, clients, calls, seed):
    operations = {"read": [0]*calls, "insert": [2]*calls, "update": [3]*calls}
    if kind == "mixed":
        if calls % 4:
            raise ValueError("Karma çağrı sayısı dördün katı olmalı.")
        series = [0]*(calls//2) + [2]*(calls//4) + [3]*(calls//4)
    else:
        series = operations[kind]
    rng = Random(seed)
    result = []
    for _ in range(clients):
        current = series.copy()
        rng.shuffle(current)
        result.append(current)
    return result


def design(pilot=None):
    if pilot is None:
        return {"budget_s": POLICY["pilot_budget_s"], "cases": {name: {"n": 4 if clients == 1 else 2, "calls": size}
                for name, _, clients, size in CASES}}
    chosen = {}
    base_seconds = 100
    for name, _, clients, size in CASES:
        records = pilot["cases"][name]["blocks"]
        sigma = max(stdev(log(block["wall_s"][b]/block["wall_s"][a]) for block in records)
                    for a, b in (("a", "b"), ("ref", "a")))
        needed = ceil((1.96*sigma/log1p(POLICY["equivalence_pct"]/100))**2)
        rates = [block["throughput"][arm] for block in records for arm in ("a", "b")]
        calls = size if name == "read1-short" else max(80, min(POLICY["calls_cap"], 20*ceil(median(rates)/clients*POLICY["target_window_s"]/20)))
        windows = median(sum(block["wall_s"].values()) for block in records)
        other = max(0, median(block["elapsed_s"] for block in records)-windows)
        chosen[name] = {"n": POLICY["min_blocks"], "calls": calls, "pilot_log_sd_max": sigma,
                        "approx_blocks_uncapped": needed, "block_projection_s": other+windows*calls/size}
    projection = base_seconds + sum(row["n"]*row["block_projection_s"] for row in chosen.values())
    for row in chosen.values():
        extra = (POLICY["max_blocks"]-POLICY["min_blocks"])*row["block_projection_s"]
        if row["approx_blocks_uncapped"] > 8 and 1.18*(projection+extra)+230 <= POLICY["study_max_s"]:
            row["n"] = POLICY["max_blocks"]
            projection += extra
    return {"cases": chosen, "projection_s": projection, "ab_contingency_s": 230,
            "budget_s": min(POLICY["study_max_s"], 30*ceil((1.18*projection+230)/30))}


def check_deadline(deadline):
    if perf_counter_ns() >= deadline:
        raise TimeoutError("5B.3 ön kayıtlı ölçüm bütçesi tükendi.")


def results_digest(arms):
    digests = {tuple(w["result_sha256"] for w in arm["workers"]) for arm in arms}
    if len(digests) != 1:
        raise SafetyError("Eşleştirilmiş koşuların sorgu sonuçları farklı.")
    return list(digests.pop())


def arm_measure(lab, owner, folder, tag, recipes, schedule, warm, mode, deadline, *, observe_sql=False):
    check_deadline(deadline)
    before = perf_counter_ns()
    probe = (lambda: observe(lab, TARGET, tag)) if observe_sql else None
    arm = run_arm(lab, TARGET, owner, folder, tag, recipes, schedule, mode, warmup=0, warmup_plans=warm,
                  stability=True, deadline_ns=deadline, boundary_probe=probe)
    arm["end_to_end_s"] = (perf_counter_ns()-before)/1e9
    if observe_sql:
        endpoints = arm["boundary_probe"]
        arm["engine"] = engine_delta(endpoints.get("start"), endpoints.get("end"), sum(map(len, schedule)))
    return arm


def ensure_complete(arm):
    if arm["complete"]:
        return
    cause = next((item for item in arm["errors"] if not item.get("cancelled_barrier")), None)
    if cause and cause["error_type"] == "TimeoutError":
        raise TimeoutError(cause["error"])
    raise SafetyError(f"Ölçüm kolu tamamlanmadı {cause or arm['errors'][:1]}")


def analyze(blocks, short=False):
    def contrast(a, b, metric, direction="higher"):
        return effects([(row[metric][a], row[metric][b]) for row in blocks], seed=POLICY["seed"], direction=direction)

    aa = contrast("a", "b", "throughput")
    overhead = contrast("ref", "a", "wall_s")
    server = contrast("a", "server", "wall_s")
    clock_overhead = contrast("a", "server", "end_to_end_s")
    windows_ok = all(min(row["wall_s"].values()) >= POLICY["minimum_accepted_arm_s"] for row in blocks)
    calibrated = (overhead.get("ci95_pct") is not None and overhead["ci95_pct"][1] <= POLICY["observer_pct"]
                  and overhead["median_pct"] <= POLICY["observer_pct"])
    return {"aa": aa, "packed_overhead": overhead, "server_window_overhead": server,
            "server_end_to_end_overhead": clock_overhead, "latency_median": contrast("a", "b", "latency_us", "lower"),
            "aa_log_sd": stdev(log(row["throughput"]["b"]/row["throughput"]["a"]) for row in blocks),
            "windows_ok": windows_ok, "accepted": not short and windows_ok and calibrated and aa["decision"] == "eşdeğer"}


def run_case(root, lab, owner, recipes, case, selection, pilot, deadline, state):
    name, kind, clients, _ = case
    blocks = state["blocks"] = []
    state.update(calls=selection["calls"], clients=clients)
    tag = f"5b3-{'pilot' if pilot else 'study'}-{name}"
    recipes = recipes[:clients]
    for index in range(selection["n"]):
        check_deadline(deadline)
        started = perf_counter_ns()
        seed = POLICY["seed"] + (12007 if pilot else 51971) + index*167 + clients*83
        schedule = schedule_for(kind, clients, selection["calls"], seed)
        warm = warmups(schedule, seed+31)
        order = ORDERS[index % len(ORDERS)]
        folder = root/name/f"{index+1:02}"
        folder.mkdir(parents=True)
        store(folder/"plan.json", {"target": TARGET.value, "order": order, "schedule": schedule, "warmup": warm, "tag": tag, "seed": seed,
                                   "recipes": [[asdict(w) for w in recipe] for recipe in recipes], "ratios": ratios(schedule, recipes)})
        raw = {"started_utc": utc(), "arms": {}, "order": order}
        for role in order:
            arm = arm_measure(lab, owner, folder/role, tag, recipes, schedule, warm, "reference" if role == "ref" else "packed",
                              deadline, observe_sql=role == "server")
            raw["arms"][role] = arm
            store(folder/"block.json", raw)
            ensure_complete(arm)
        arms = raw["arms"]
        raw.update(finished_utc=utc(), result_sha256=results_digest(arms.values()))
        store(folder/"block.json", raw)
        blocks.append({"n": index+1, "elapsed_s": (perf_counter_ns()-started)/1e9,
                       "wall_s": {k: v["wall_seconds"] for k,v in arms.items()},
                       "end_to_end_s": {k: v["end_to_end_s"] for k,v in arms.items()},
                       "throughput": {k: v["throughput"] for k,v in arms.items()},
                       "latency_us": {k: v["summaries"]["tum"]["client_us"]["median"] for k,v in arms.items() if k != "ref"},
                       "engine_usable": arms["server"]["engine"]["usable"]})
        print(f"5B.3 {name} {index+1}/{selection['n']}", flush=True)
    state["analysis"] = analyze(blocks, short=name == "read1-short")


def backup_layout(master, path):
    items = named_rows(master, f"RESTORE FILELISTONLY FROM DISK={literal(path)}")
    logical = {item["type"]: item["logicalname"] for item in items}
    if len(items) != 2 or set(logical) != {"D", "L"}:
        raise SafetyError("Deney yedeği düzeni geçersiz.")
    return logical


def verify_restore_block(lab, master, owner, backup, logical, target=TARGET):
    blocked = []
    with lab.session(target) as connection:
        require_owner(connection, target, owner)
        spid = value(connection, "SELECT @@SPID")
        try:
            restore_twin(lab, master, target, owner, backup, logical)
        except RestoreBlocked as error:
            blocked = error.sessions
    before = next((item for item in blocked if item.get("session_id") == spid), None)
    started = perf_counter_ns()
    after = immediate = restore_sessions(master, target)
    while any(item["session_id"] == spid for item in after) and perf_counter_ns()-started < 2_000_000_000:
        sleep(0.05)
        after = restore_sessions(master, target)
    evidence = {"blocked_by": before, "all_blocking_sessions": blocked, "immediately_after_close": immediate,
                "sessions_after_context_close": after, "observation_ms": (perf_counter_ns()-started)/1e6,
                "force_disconnect": False}
    if before is None or any(item["session_id"] == spid for item in after):
        raise MeasurementError("Geri yükleme koruması veya normal bağlantı kapanışı doğrulanamadı.", evidence)
    return evidence


def warmup_probe(root, lab, owner, recipes, phase, deadline):
    report = []
    folder = root/"warmup"
    folder.mkdir()
    for number in range(2 if phase == "pilot" else 4):
        seed = POLICY["seed"]+number*137
        schedule = schedule_for("read", 1, 160, seed)
        first = warmups(schedule, seed+39)
        order = (24, 48) if number % 2 == 0 else (48, 24)
        block = {"order": order, "arms": {}}
        for n in order:
            arm = arm_measure(lab, owner, folder/f"{number+1:02}-{n}", f"5b3-{phase}-warm", recipes[:1], schedule,
                              [first[0]*(n//24)], "packed", deadline)
            block["arms"][str(n)] = arm
            store(folder/f"{number+1:02}.json", block)
            ensure_complete(arm)
        results_digest(block["arms"].values())
        report.append(block)
    return report


def bulk_probe(root, lab, owner, recipes, phase, deadline):
    report = []
    folder = root/"bulk"
    folder.mkdir()
    for n in range(2 if phase == "pilot" else 4):
        block = {}
        schedule = [[0]*180]
        order = ("python", "sql") if n % 2 == 0 else ("sql", "python")
        for mode in order:
            check_deadline(deadline)
            if mode == "sql":
                block[mode] = sql_loop(lab, TARGET, owner, 180)
            else:
                block[mode] = arm_measure(lab, owner, folder/f"python-{n+1}", f"5b3-{phase}-bulk", recipes[:1], schedule,
                                          [[0]*24], "packed", deadline)
            store(folder/f"{n+1:02}.json", {"order": order, **block})
        ensure_complete(block["python"])
        report.append(block)
    return report


def reset_twin(lab, master, owner, backup, logical):
    master.timeout = 120
    try:
        return restore_twin(lab, master, TARGET, owner, backup, logical)
    finally:
        master.timeout = lab.timeout


def run_index(root, lab, master, owner, recipes, source, backup, logical, report, deadline):
    eligible = [name for name in POLICY["ab_priority"] if report["cases"][name]["analysis"]["accepted"]]
    report["index"] = {"eligible": eligible, "runs": {}}
    # Uygulanabilir koşullar aynı fiziksel hedefte sırayla yürütülür. Her iki kol da aynı yedekten başlar.
    for name in eligible:
        _, kind, clients, _ = next(case for case in CASES if case[0] == name)
        count = report["cases"][name]["calls"]
        state = report["index"]["runs"][name] = {"fresh_aa": [], "ab": []}
        try:
            for stage in ("fresh_aa", "ab"):
                for index in range(POLICY["min_blocks"]):
                    seed = POLICY["seed"]+251*index+ (4111 if stage == "ab" else 0)
                    schedule = schedule_for(kind, clients, count, seed)
                    warm = warmups(schedule, seed+31)
                    folder = root/"index"/name/stage/f"{index+1:02}"
                    folder.mkdir(parents=True)
                    order = ("a", "b") if index%4 in (0, 3) else ("b", "a")
                    block = {"order": order, "arms": {}, "restore": {}, "index_cost": None}
                    store(folder/"plan.json", {"seed": seed, "target": TARGET.value, "schedule": schedule, "warmup": warm,
                                               "order": order, "recipes": [[asdict(w) for w in r] for r in recipes[:clients]]})
                    for role in order:
                        check_deadline(deadline)
                        block["restore"][role] = reset_twin(lab, master, owner, backup, logical)
                        if stage == "ab" and role == "b":
                            block["index_cost"] = install(lab, TARGET, owner, LAB, LAB.index)
                            verify_index_delta(capture(lab, LAB, TARGET), source, LAB.index, LAB)
                        arm = arm_measure(lab, owner, folder/role, f"5b3-index-{name}-{stage}", recipes[:clients], schedule,
                                          warm, "packed", deadline)
                        block["arms"][role] = arm
                        store(folder/"block.json", block)
                        ensure_complete(arm)
                    results_digest(block["arms"].values())
                    state[stage].append(block)
                state[f"{stage}_effect"] = effects([(row["arms"]["a"]["throughput"], row["arms"]["b"]["throughput"])
                                                        for row in state[stage]], seed=POLICY["seed"])
                if stage == "fresh_aa":
                    state["fresh_aa_windows_ok"] = all(min(arm["wall_seconds"] for arm in row["arms"].values()) >= POLICY["minimum_accepted_arm_s"]
                                                       for row in state[stage])
                    if state[f"{stage}_effect"]["decision"] != "eşdeğer" or not state["fresh_aa_windows_ok"]:
                        break
        finally:
            reset_twin(lab, master, owner, backup, logical)


def load_pilot(path, base, *, diagnostic=False):
    path = path.resolve()
    if not path.is_relative_to(base.resolve()) or path.name != "study.json" or not path.parent.name.startswith("pilot-"):
        raise ValueError("Geçerli yerel 5B.3 pilot yolu gerekli.")
    raw = path.read_bytes()
    checksum = sha256(raw).hexdigest()
    data = json.loads(raw)
    if (json.loads(path.with_name("sha256.json").read_bytes()).get("study.json") != checksum
            or data["protocol"] != POLICY["protocol"] or data["phase"] != "pilot"):
        raise ValueError("Pilot kanıtı doğrulanamadı.")
    if diagnostic:
        failure = data.get("failure", {}).get("error", "")
        if (data["status"] != "eksik" or not failure.startswith("Geri yükleme koruması veya normal bağlantı kapanışı")
                or len(set(data.get("integrity", {}).values())) != 1
                or set(data["cases"]) != {case[0] for case in CASES}
                or any("analysis" not in item for item in data["cases"].values())):
            raise ValueError("Yalnız ölçümleri ve veri doğrulaması biten pilotun kapanış tanısı tamamlanabilir.")
    elif data["status"] != "tamamlandı":
        raise ValueError("Onay için tamamlanmış pilot gerekir.")
    return data, checksum


def run(root, folder, report, selected, owner, deadline):
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    with lab.exclusive() as master:
        if monitor_sessions(master):
            raise SafetyError("Panel toplayıcıları ölçüm sırasında kapalı olmalı.")
        report["environment"] = environment(root, master)
        with ZipFile(folder/"protocol-source.zip", "x", compression=ZIP_DEFLATED) as source_zip:
            for name in report["environment"]["code_sha256"]:
                source_zip.write(root/name, name)
        state = report["setup"] = {}
        source = prepare(lab, master, owner, uuid4().hex, state, LAB, reliability=True)
        backup = state["backup"]["file"]
        logical = backup_layout(master, backup)
        recipes = make_recipes(lab, LAB, TARGET, 8)
        pilot = report["phase"] == "pilot"
        try:
            for case in CASES:
                name = case[0]
                run_case(folder, lab, owner, recipes, case, selected["cases"][name], pilot, deadline, report["cases"].setdefault(name, {}))
                store(folder/"study.json", report)
            report["connection_diagnostic"] = verify_restore_block(lab, master, owner, backup, logical)
            store(folder/"study.json", report)
            report["bulk"] = bulk_probe(folder, lab, owner, recipes, report["phase"], deadline)
            report["warmup"] = warmup_probe(folder, lab, owner, recipes, report["phase"], deadline)
            if not pilot:
                run_index(folder, lab, master, owner, recipes, source, backup, logical, report, deadline)
        finally:
            current = {target.value: digest(capture(lab, LAB, target).export()) for target in (*RELIABILITY_TWINS, LAB.source)}
            report["integrity"] = current
            if any(checksum != digest(source.export()) for checksum in current.values()):
                raise SafetyError("Son veri veya şema özeti başlangıçla eşleşmedi.")
            if monitor_sessions(master):
                raise SafetyError("Ölçüm bitişinde panel toplayıcısı etkin.")


def complete_pilot_diagnostics(root, folder, report, previous, owner, deadline):
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    with lab.exclusive() as master:
        if monitor_sessions(master):
            raise SafetyError("Tanı sırasında panel toplayıcısı etkin.")
        report["environment"] = environment(root, master)
        with ZipFile(folder/"protocol-source.zip", "x", compression=ZIP_DEFLATED) as source_zip:
            for name in report["environment"]["code_sha256"]:
                source_zip.write(root/name, name)
        backup = previous["setup"]["backup"]["file"]
        directory = value(master, "SELECT CONVERT(nvarchar(4000),SERVERPROPERTY('InstanceDefaultBackupPath'))")
        name = ntpath.basename(backup)
        if not re.fullmatch(r"DBPilotTwin_[0-9a-f]{32}\.bak", name) or lab_file(directory, name) != backup:
            raise SafetyError("Önceki pilot yedeği izinli laboratuvar dizininde değil.")
        prior = previous["integrity"]
        targets = (*RELIABILITY_TWINS, LAB.source)
        current = {target.value: digest(capture(lab, LAB, target).export()) for target in targets}
        if current != prior:
            raise SafetyError("Pilot tanısı veri özetiyle başlamadı.")
        logical = backup_layout(master, backup)
        report["connection_diagnostic"] = verify_restore_block(lab, master, owner, backup, logical)
        recipes = make_recipes(lab, LAB, TARGET, 1)
        report["bulk"] = bulk_probe(folder, lab, owner, recipes, "pilot", deadline)
        report["warmup"] = warmup_probe(folder, lab, owner, recipes, "pilot", deadline)
        report["integrity"] = {target.value: digest(capture(lab, LAB, target).export()) for target in targets}
        if report["integrity"] != prior:
            raise SafetyError("Pilot tanısı sonrası veriler değişti.")


def main():
    parser = ArgumentParser(description="DBPilot 5B.3 güvenilirlik deneyi")
    parser.add_argument("--phase", choices=("pilot", "pilot-diagnostics", "study"), required=True)
    parser.add_argument("--pilot", type=Path)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[4]
    base = root/".dbpilot-stage5b3"
    selected, checksum = design(), None
    previous = None
    if args.phase != "pilot":
        if args.pilot is None:
            parser.error("Onay için pilot kanıtı gerekli.")
        try:
            previous, checksum = load_pilot(args.pilot, base, diagnostic=args.phase == "pilot-diagnostics")
            selected = ({"budget_s": 180, "cases": {}, "scope": "yalnız eksik pilot tanıları"}
                        if args.phase == "pilot-diagnostics" else design(previous))
        except (ValueError, KeyError, OSError) as error:
            parser.error(str(error))
    folder = base/f"{args.phase}-{uuid4().hex}"
    folder.mkdir(parents=True)
    store(folder/"preregistration.json", {**POLICY, "phase": args.phase, "design": selected, "pilot_sha256": checksum,
                                         "registered_utc": utc()})
    owner = atomic_owner(base/"owner-id.txt")
    print(f"5B.3 kayıt dizini: {folder}", flush=True)
    report = {"protocol": POLICY["protocol"], "phase": "pilot" if args.phase == "pilot-diagnostics" else args.phase,
              "started_utc": utc(), "status": "başladı",
              "label": args.label, "cases": {}, "training_eligible": False}
    try:
        deadline = perf_counter_ns()+selected["budget_s"]*1_000_000_000
        if args.phase == "pilot-diagnostics":
            report.update(cases=previous["cases"], measurements_from=args.pilot.resolve().parent.relative_to(root).as_posix(),
                          measurements_sha256=checksum)
            complete_pilot_diagnostics(root, folder, report, previous, owner, deadline)
        else:
            run(root, folder, report, selected, owner, deadline)
        report["status"] = "tamamlandı"
    except (Exception, KeyboardInterrupt) as error:
        report.update(status="eksik", failure=error_info(error))
        print(str(error), flush=True)
    finally:
        report["finished_utc"] = utc()
        store(folder/"study.json", report)
        publish_hashes(folder)
    return report["status"] != "tamamlandı"


if __name__ == "__main__":
    raise SystemExit(main())
