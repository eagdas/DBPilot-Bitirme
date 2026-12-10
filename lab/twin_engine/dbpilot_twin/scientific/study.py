from argparse import ArgumentParser
from dataclasses import asdict, replace
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import platform
from random import Random
import shutil
import subprocess
from time import sleep
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pyodbc

from ..__main__ import monitor_sessions, utc
from ..profiles import ADVENTUREWORKS, LAB
from ..profiles.model import Index
from ..results import error_info
from ..safety import Lab, SCIENCE_TWINS, SafetyError, atomic_owner, execute, literal, require_owner, rows, value
from ..scenario import build_workloads, capture, digest, store
from ..scenario_cases import validate_candidate, workloads
from ..twins import build_index, named_rows, prepare, restore_twin, verify_index_delta
from .faults import fault_probes
from .runner import run_arm
from .statistics import effects


SEED = 2026121052
PRACTICAL_PCT = 5
OVERHEAD_TARGET_PCT = 5
MIN_BLOCKS = 8
PROTOCOL_ROLLBACK = "s5b-phase-mixed-rollback-v1"
PROTOCOL_COMMIT = "s5b-phase-commit-pilot-v1"
BALANCED_CALIBRATION = (("read", 1), ("insert", 4), ("update", 8), ("mixed", 4))
BLUEPRINT = {
    "primary": "paired completed calls per wall second",
    "hypotheses": {"aa": "95% CI wholly inside [-5,5] for practical equivalence",
                   "ab": "gain/loss if block CI lies past the corresponding ±5 bound",
                   "overhead": "median paired wall-time overhead light/reference <=5% in each stratum"},
    "min_blocks": MIN_BLOCKS, "bootstrap_draws": 10000, "seed": SEED, "practical_bound_pct": PRACTICAL_PCT,
    "overhead_target_pct": OVERHEAD_TARGET_PCT, "protocols": [PROTOCOL_ROLLBACK, PROTOCOL_COMMIT],
    "p99_min_observations": 200, "series_warmup_per_client": 24, "aa_interval_break_seconds": 12,
}


def catalog(profile):
    extra = (Index("dbo", "Orders", "IX_S4B_Orders_Status_Date", ("OrderStatus", "OrderDate"), ("CustomerId",))
             if profile is LAB else Index("Sales", "SalesOrderHeader", "IX_S4B_Header_Channel_Date", ("OnlineOrderFlag", "OrderDate"), ("TotalDue",)))
    return (profile.index, extra)


def plan(scenario, clients, calls, seed):
    generator = Random(seed)
    result = []
    for client in range(clients):
        if scenario == "read":
            operations = [0, 1] * (calls // 2) + [client % 2] * (calls % 2)
        elif scenario in {"insert", "update"}:
            operations = [2 if scenario == "insert" else 3] * calls
        elif scenario in {"mixed", "read90"}:
            if calls % 20:
                raise ValueError("Karma profil için çağrı sayısı 20'nin katı olmalı.")
            writes = calls * (5 if scenario == "read90" else 25) // 100
            reads = calls - writes * 2
            operations = [0, 1] * (reads // 2) + [2] * writes + [3] * writes
        else:
            raise ValueError("Bilinmeyen ölçüm senaryosu.")
        generator.shuffle(operations)
        result.append(operations)
    return result


def ratios(schedules, recipes):
    counts = {kind: 0 for kind in ("okuma", "ekleme", "guncelleme")}
    for operations, client in zip(schedules, recipes, strict=True):
        for number in operations:
            counts[client[number].kind] += 1
    return {kind: number * 100 / sum(counts.values()) for kind, number in counts.items()}


def environment(workspace, master):
    path = shutil.which("git") or r"C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\TeamFoundation\Team Explorer\Git\cmd\git.exe"
    try:
        commit = subprocess.check_output([path, "rev-parse", "HEAD"], cwd=workspace, text=True).strip()
        dirty = bool(subprocess.check_output([path, "status", "--porcelain"], cwd=workspace, text=True).strip())
    except (OSError, subprocess.CalledProcessError):
        commit, dirty = None, None
    files = sorted(list((workspace / "lab/twin_engine/dbpilot_twin").rglob("*.py")) +
                   [workspace / name for name in ("scripts/Invoke-DBPilotTwinExperiment.ps1", "lab/twin_engine/requirements.txt")])
    hardware = tuple(rows(master, "SELECT cpu_count,scheduler_count,physical_memory_kb FROM sys.dm_os_sys_info")[0])
    return {"git_head": commit,"git_dirty": dirty,
            "code_sha256": {item.relative_to(workspace).as_posix(): sha256(item.read_bytes()).hexdigest() for item in files},
            "python": platform.python_version(), "pyodbc": pyodbc.version, "odbc": master.getinfo(pyodbc.SQL_DRIVER_VER),
            "platform": platform.platform(), "processor": platform.processor(), "hardware": hardware,
            "sql": tuple(rows(master, "SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ProductVersion')), CONVERT(nvarchar(128),SERVERPROPERTY('Edition'))")[0]),
            "sql_config": [tuple(row) for row in rows(master, """
                SELECT name,CONVERT(int,value_in_use) FROM sys.configurations WHERE name IN
                  ('max degree of parallelism','max server memory (MB)','min server memory (MB)','cost threshold for parallelism') ORDER BY name
            """)]}


def verify(lab, profile, original, index, targets=SCIENCE_TWINS):
    first, second = targets[profile.source]
    states = (capture(lab, profile, first), capture(lab, profile, second))
    if states[0] != original:
        raise SafetyError("Baseline başlangıçla eşleşmiyor.")
    if index is None:
        if states[1] != original:
            raise SafetyError("A/A ikizleri eşleşmiyor.")
    else:
        verify_index_delta(states[1], original, index, profile)
    return [digest(state.export()) for state in states]


def install(lab, optimized, owner, profile, index):
    with lab.session(optimized) as connection:
        require_owner(connection, optimized, owner)
        problem = validate_candidate(connection, profile, index)
        if problem:
            raise SafetyError(problem)
        return build_index(connection, optimized, owner, index)


def restore_pair(lab, master, owner, profile, backup, targets=SCIENCE_TWINS):
    master.timeout = 120
    try:
        file_rows = named_rows(master, f"RESTORE FILELISTONLY FROM DISK={literal(backup)}")
        logical = {item["type"]: item["logicalname"] for item in file_rows}
        for target in targets[profile.source]:
            restore_twin(lab, master, target, owner, backup, logical)
    finally:
        master.timeout = lab.timeout


def make_recipes(lab, profile, baseline, clients):
    with lab.session(baseline) as connection:
        items = list(build_workloads(connection, profile, clients))
    return [[work for worker, work, _ in items if worker == client] for client in range(clients)]


def publish_hashes(directory):
    files = sorted(path for path in directory.rglob("*") if path.is_file() and path.name != "sha256.json")
    store(directory / "sha256.json", {path.relative_to(directory).as_posix(): sha256(path.read_bytes()).hexdigest() for path in files})


def paired_block(root, lab, owner, targets, ordering, recipes, schedules, mode="light", warmup=8, transaction="rollback"):
    root.mkdir()
    tag = uuid4().hex
    started = utc()
    store(root / "plan.json", {"schedules": schedules, "recipes": [[asdict(w) for w in client] for client in recipes],
                               "order": ordering, "warmup": warmup, "mode": mode, "transaction": transaction})
    body = {"started_utc": started, "arms": {}, "order": ordering, "mode": mode, "transaction": transaction}
    for name in ordering:
        body["arms"][name] = run_arm(lab, targets[name], owner, root / name, tag, recipes, schedules, mode,
                                      warmup=warmup, transaction=transaction)
        store(root / "block.json", body)
        if not body["arms"][name]["complete"]:
            raise SafetyError(f"Blok eksik: {root.name}/{name}: {body['arms'][name]['errors'][:1]}")
    reference = [w["result_sha256"] for w in body["arms"][ordering[0]]["workers"]]
    other = [w["result_sha256"] for w in body["arms"][ordering[1]]["workers"]]
    if reference != other:
        raise SafetyError("Eşleştirilmiş istemci sonuçları aynı değil.")
    body.update(finished_utc=utc(), outcome_sha256=reference)
    store(root / "block.json", body)
    return body


def calibration_pair(root, lab, owner, target, recipes, schedule, first, modes):
    root.mkdir()
    tag = uuid4().hex
    store(root / "plan.json", {"schedules": schedule, "recipes": [[asdict(w) for w in client] for client in recipes],
                               "order": first, "compared_modes": modes})
    result = {}
    for mode in first:
        result[mode] = run_arm(lab, target, owner, root/mode, tag, recipes, schedule, mode, warmup=4)
        store(root/"pair.json", result)
        if not result[mode]["complete"]:
            raise SafetyError(f"Kalibrasyon kolu eksik: {mode}: {result[mode]['errors'][:1]}")
    if [w["result_sha256"] for w in result[modes[0]]["workers"]] != [w["result_sha256"] for w in result[modes[1]]["workers"]]:
        raise SafetyError("Ölçüm kipleri aynı sonucu üretmedi.")
    return result


def calibrate(directory, lab, owner, profile, recipes, *, pilot):
    outcomes = []
    pairs = SCIENCE_TWINS[profile.source]
    designs = (("mixed", 1),) if pilot else BALANCED_CALIBRATION + (("read90", 4),)
    for scenario, clients in designs:
        for target in pairs:
            for modes, calls in ((("reference", "light"), 40 if pilot else 240), (("light", "detail"), 4 if scenario not in ("mixed", "read90") else 20)):
                phase = []
                for block in range(1 if pilot else 2):
                    planned = plan(scenario, clients, calls, SEED + block * 100)
                    root = directory / f"cal-{scenario}-{clients}-{target.value}-{modes[0]}-{block+1}"
                    outcome = calibration_pair(root, lab, owner, target, recipes[:clients], planned, modes if block % 2 == 0 else modes[::-1], modes)
                    phase.append((outcome[modes[0]]["wall_seconds"], outcome[modes[1]]["wall_seconds"]))
                analyzed = effects(phase, seed=SEED)
                outcomes.append({"database": profile.source.value, "target": target.value, "scenario": scenario, "clients": clients,
                                 "calls_per_client": calls, "modes": modes, "wall_overhead": analyzed})
                print(f"Kalibrasyon · {profile.name} · {scenario}/{clients} · {modes[0]}/{modes[1]}", flush=True)
    return outcomes


def run_series(folder, lab, owner, profile, original, recipes, index, scenario, clients, calls, kind):
    folder.mkdir()
    targets = dict(zip(("a", "b"), SCIENCE_TWINS[profile.source], strict=True))
    expected = verify(lab, profile, original, index)
    records = []
    for block in range(MIN_BLOCKS):
        # İki zaman diliminde de dengeli sıra.
        if block == MIN_BLOCKS // 2 and kind == "AA":
            sleep(BLUEPRINT["aa_interval_break_seconds"])
        seed = SEED + block * 101
        order = ("a", "b") if block % 4 in (0, 3) else ("b", "a")
        blockdir = folder / f"{block+1:02}"
        body = paired_block(blockdir, lab, owner, targets, order, recipes[:clients], plan(scenario, clients, calls, seed),
                            warmup=BLUEPRINT["series_warmup_per_client"])
        body.update(seed=seed, interval=1 if block < 4 else 2, verification=expected, kind=kind)
        records.append(body)
        store(blockdir/"block.json", body)
    after = verify(lab, profile, original, index)
    if after != expected:
        raise SafetyError("Seri sonunda veri veya indeks durumu değişti.")
    analysis = effects([(b["arms"]["a"]["throughput"], b["arms"]["b"]["throughput"]) for b in records], seed=SEED)
    latency_pairs = [(b["arms"]["a"]["summaries"]["tum"]["client_us"]["p95"],
                      b["arms"]["b"]["summaries"]["tum"]["client_us"]["p95"]) for b in records]
    analysis["p95_speed_ratio"] = effects(latency_pairs, seed=SEED, direction="lower")
    analysis["apparent_loss_blocks"] = sum(change <= -PRACTICAL_PCT for change in analysis["paired_change_pct"])
    analysis["apparent_gain_blocks"] = sum(change >= PRACTICAL_PCT for change in analysis["paired_change_pct"])
    summary = {"kind": kind, "database": profile.source.value, "scenario": scenario, "clients": clients,
               "calls": calls, "source_digest": digest(original.export()), "index": asdict(index) if index else None,
               "table_counts": {name: item["count"] for name, item in original.rows.items()},
               "ratios": ratios(plan(scenario, clients, calls, SEED), recipes[:clients]),
               "pre_and_post": expected, "analysis": analysis, "blocks": records}
    store(folder/"series.json", summary)
    print(f"{kind} · {profile.name} · {scenario}/{clients} · {analysis['decision']}", flush=True)
    return summary


def commit_pilot(directory, lab, master, owner, original, backup, *, targets=SCIENCE_TWINS,
                 ordering=("a", "b"), mode="light", runner=None, protocol=PROTOCOL_COMMIT):
    a, b = targets[LAB.source]
    # Her istemci, farklı sipariş kimlikleri ve ayrı güncelleme satırları alır.
    clients, calls = 4, 8
    recipes, schedules, keys = [], [], []
    for worker in range(clients):
        _, _, insert, update = workloads(LAB, worker)
        derived = []
        for event in range(calls):
            if event % 2:
                derived.append(update)
            else:
                offset = 2_000_000 + worker * 100_000 + event * 1000
                derived.append(replace(insert, parameters={**insert.parameters, "offset": offset}))
                keys.extend(range(offset + insert.parameters["firstCustomer"], offset + insert.parameters["lastCustomer"] + 1))
        recipes.append(derived)
        schedules.append(list(range(calls)))
    before = verify(lab, LAB, original, LAB.index, targets)
    try:
        run = runner or paired_block
        block = run(directory, lab, owner, {"a": a, "b": b}, ordering, recipes, schedules,
                    mode=mode, warmup=0, transaction="commit")
        expected_count = original.rows["Orders"]["count"] + len(keys)
        finals = [capture(lab, LAB, target) for target in (a, b)]
        verify_index_delta(finals[1], finals[0], LAB.index, LAB)
        if finals[0].rows["Orders"]["count"] != expected_count:
            raise SafetyError("Kalıcı sipariş sayısı eşleşmiyor.")
        with lab.session(a) as connection:
            observed = [row[0] for row in rows(connection, "SELECT OrderId FROM dbo.Orders WHERE OrderId>=2000000 ORDER BY OrderId")]
            invalid = value(connection, "SELECT COUNT(*) FROM dbo.Orders o LEFT JOIN dbo.Customers c ON o.CustomerId=c.CustomerId WHERE c.CustomerId IS NULL")
        # Kaynağa yazmadan, uygulanmış güncellemeyi bağımsız satır formülüyle kontrol et.
        with lab.session(LAB.source) as source:
            originals = {row[0]: row[1] for row in rows(source, "SELECT OrderId,OrderDate FROM dbo.Orders WHERE OrderId BETWEEN 10001 AND 10064")}
        for _ in range(calls // 2):
            originals = {key: date + timedelta(days=-1 if (date.month, date.day) == (12, 31) else 1) for key, date in originals.items()}
        with lab.session(a) as connection:
            updated = {row[0]: row[1] for row in rows(connection, "SELECT OrderId,OrderDate FROM dbo.Orders WHERE OrderId BETWEEN 10001 AND 10064")}
        if observed != sorted(keys) or invalid or updated != originals:
            raise SafetyError("Kalıcı yazma anahtarları, tarihleri veya yabancı anahtarları eşleşmiyor.")
        block.update(initial=before, final_rows=expected_count, final_equivalent=True, linked_customer_checks=True,
                     independent_date_check=True, protocol=protocol)
    finally:
        restore_pair(lab, master, owner, LAB, backup, targets)
        restored = verify(lab, LAB, original, None, targets)
        store(directory/"reset.json", {"after_reset": restored, "equivalent_to_source": True})
    store(directory/"commit.json", block)
    return block


def main():
    parser = ArgumentParser(description="Aşama 5B bilimsel SQL Server ölçümleri")
    parser.add_argument("--phase", choices=("pilot", "study"), required=True)
    parser.add_argument("--label", default="")
    parser.add_argument("--pilot", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[4]
    output = root/".dbpilot-stage5b"
    directory = output/f"{args.phase}-{uuid4().hex}"
    directory.mkdir(parents=True)
    pilot = args.phase == "pilot"
    if not pilot and args.pilot is None:
        parser.error("Onay deneyinden önce pilot kayıt dosyası gerekli.")
    registration = dict(BLUEPRINT, phase=args.phase, registered_utc=utc(), pilot=None)
    if not pilot:
        path = args.pilot.resolve()
        if not path.is_relative_to(output.resolve()):
            parser.error("Pilot kanıtı yalnız yerel Aşama 5B dizininden alınabilir.")
        pre = json.loads(path.read_text(encoding="utf-8"))
        if pre["status"] != "tamamlandı" or pre["phase"] != "pilot":
            parser.error("Onay öncesi tamamlanmış pilot gerekli.")
        registration["pilot"] = {"path": path.relative_to(root).as_posix(), "sha256": sha256(path.read_bytes()).hexdigest()}
        registration["calls"] = {"aa_read90_or_mixed": 240, "ab_intense_read_lab": 480, "other_ab": 240, "calibration_ref_light": 240}
        pilot_arms = sorted(path.parent.glob("*/cal-mixed-1-*-reference-1/pair.json"))
        registration["pilot_light_calls_per_second"] = [json.loads(p.read_text(encoding="utf-8"))["light"]["throughput"] for p in pilot_arms]
        registration["sample_rationale"] = "Kırk çağrılık pilot süreleri ve önceki yüksek gürültü. Çoğu pencerede 240, odak yoğun okumada 480 çağrı ve her seride sekiz blok. Pilot A/A içermediği için bu tasarım güç garantisi vermez."
    store(directory/"preregistration.json", registration)
    print(f"5B çıktı dizini: {directory}", flush=True)
    owner = atomic_owner(output/"owner-id.txt")
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    report = {"id": directory.name,"label": args.label, "phase":args.phase, "started_utc": utc(), "status":"başladı",
              "profiles": {}, "series": [], "calibration": [], "commit": None}
    store(directory/"study.json", report)
    try:
        with lab.exclusive() as master:
            report["environment"] = environment(root, master)
            with ZipFile(directory/"protocol-source.zip", "x", compression=ZIP_DEFLATED) as archive:
                for name in report["environment"]["code_sha256"]:
                    archive.write(root/name, name)
            before_sessions = monitor_sessions(master)
            if before_sessions:
                raise SafetyError("Ölçüm sırasında panel toplayıcıları kapalı olmalı.")
            for profile in (LAB, ADVENTUREWORKS):
                folder = directory/profile.name
                folder.mkdir()
                state = report["profiles"][profile.name] = {}
                original = prepare(lab, master, owner, uuid4().hex, state, profile, scientific=True)
                store(directory/"study.json", report)
                a, b = SCIENCE_TWINS[profile.source]
                backup = state["backup"]["file"]
                recipes = make_recipes(lab, profile, a, 8)
                if not pilot:
                    for scenario, clients in (("read90", 4), ("mixed", 8)):
                        target = folder/f"aa-{scenario}-{clients}"
                        run_series(target, lab, owner, profile, original, recipes, None, scenario, clients, 240, "AA")
                        report["series"].append(str(target.relative_to(directory)).replace("\\", "/"))
                        store(directory/"study.json", report)
                index, alternate = catalog(profile)
                state["primary_index_cost"] = install(lab, b, owner, profile, index)
                if pilot and profile is LAB:
                    report["commit"] = "lab/commit-pilot"
                    commit_pilot(folder/"commit-pilot", lab, master, owner, original, backup)
                    state["primary_index_cost"] = install(lab, b, owner, profile, index)
                report["calibration"].extend(calibrate(folder, lab, owner, profile, recipes, pilot=pilot))
                verify(lab, profile, original, index)
                store(directory/"study.json", report)
                if not pilot:
                    for variant, candidate, scenario, calls in (("primary", index, "read90", 480 if profile is LAB else 240),
                                                                 ("secondary", alternate, "mixed", 240)):
                        if variant == "secondary":
                            restore_pair(lab, master, owner, profile, backup)
                            state["secondary_index_cost"] = install(lab, b, owner, profile, candidate)
                        target = folder/f"ab-{variant}"
                        summary = run_series(target, lab, owner, profile, original, recipes, candidate, scenario, 4, calls, "AB")
                        summary["index_cost"] = state[f"{variant}_index_cost"]
                        store(target/"series.json", summary)
                        report["series"].append(str(target.relative_to(directory)).replace("\\", "/"))
                        store(directory/"study.json", report)
                state["source_unchanged"] = capture(lab, profile, profile.source) == original
                if not state["source_unchanged"]:
                    raise SafetyError("Kaynak veri özeti değişti.")
            report["dbpilot_sessions_before_after"] = [before_sessions, monitor_sessions(master)]
            if report["dbpilot_sessions_before_after"][1]:
                raise SafetyError("Ölçüm sonunda toplayıcı oturumu tespit edildi.")
            if not pilot:
                store(directory/"live-faults.json", fault_probes(lab, owner))
            report["status"] = "tamamlandı"
    except (Exception, KeyboardInterrupt) as error:
        report.update(status="eksik", failure=error_info(error))
        print(str(error), flush=True)
    finally:
        report["finished_utc"] = utc()
        store(directory/"study.json", report)
        publish_hashes(directory)
        print(f"5B kayıtları: {directory / 'study.json'}", flush=True)
    return int(report["status"] != "tamamlandı")


if __name__ == "__main__":
    raise SystemExit(main())
