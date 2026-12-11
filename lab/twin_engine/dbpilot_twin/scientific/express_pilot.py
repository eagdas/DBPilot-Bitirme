"""5B.5 tek istemcili Express pilotunda her çağrı yalnız bir oturum çalıştırır."""

from argparse import ArgumentParser
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from random import Random
from statistics import mean
from time import perf_counter_ns
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile
import json
import os

import pyodbc

from ..__main__ import monitor_sessions, utc
from ..profiles import LAB
from ..results import error_info
from ..safety import EXPRESS_PILOT_TWINS, Lab, SafetyError, atomic_owner
from ..scenario import capture, digest, store
from ..twins import prepare
from .fixed_window import BASE_ORDERS, analyze, budget_guard, run_block
from .journal import read_records
from .reliability import backup_layout, verify_restore_block
from .reliability_probe import engine_delta, observe
from .study import environment, make_recipes, publish_hashes


TARGET = EXPRESS_PILOT_TWINS[1]
PROTOCOL = "s5b5-express-one-client-pilot-v1"
SEED = 20261211055
SESSION_BUDGET_S = 525
FINALIZATION_RESERVE_S = 30
MIN_GAP_H = 4
WINDOW_ORDERS = ((8, 16, 16, 8), (16, 8, 8, 16), (8, 16, 16, 8), (16, 8, 8, 16))
OBSERVED_ROLES = ("observed_a", "observed_b")
ENVIRONMENT_KEYS = ("sql", "sql_config", "hardware", "odbc", "python", "pyodbc", "platform")


def load(path):
    return json.loads(path.read_bytes())


def planned_sessions():
    rng = Random(SEED)
    orders = {}
    for seconds in (8, 16):
        choices = [*BASE_ORDERS, BASE_ORDERS[0], BASE_ORDERS[-1]]
        rng.shuffle(choices)
        orders[seconds] = iter(choices)
    diagnostic_orders = (("plain", *OBSERVED_ROLES), ("observed_a", "observed_b", "plain"),
                         ("observed_b", "plain", "observed_a"), ("observed_b", "observed_a", "plain"))
    return [{"number": n, "main": [{"seconds": seconds, "order": list(next(orders[seconds]))} for seconds in windows],
             "diagnostic": {"seconds": 16 if n % 2 else 8, "order": list(diagnostic_orders[n-1])}}
            for n, windows in enumerate(WINDOW_ORDERS, 1)]


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def preregister(workspace, base, number):
    files = sorted((workspace/"lab/twin_engine/dbpilot_twin").rglob("*.py"))
    files += [workspace/"lab/twin_engine/requirements.txt"]
    design = {"protocol": PROTOCOL, "seed": SEED, "session_budget_s": SESSION_BUDGET_S,
              "budget_s": SESSION_BUDGET_S*len(WINDOW_ORDERS), "finalization_reserve_s": FINALIZATION_RESERVE_S,
              "min_gap_hours": MIN_GAP_H, "target": TARGET.value, "sessions": planned_sessions(),
              "source_sha256": {path.relative_to(workspace).as_posix(): file_hash(path) for path in files},
              "equivalence_pct": 5, "max_overhead_pct": 5, "ci_pct": 95,
              "training_eligible": False, "pilot_in_confirmation": False,
              "stop": "Oturum bütçesi, ilk güvenlik/ölçüm hatası veya planlanan blokların sonu."}
    path = base/"preregistration.json"
    if not path.exists():
        if number != 1 or any(base.glob("session-*")):
            raise SafetyError("Geçerli ilk oturum ön kaydı eksik.")
        base.mkdir(exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            json.dump({"registered_utc": utc(), **design}, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    recorded = load(path)
    recorded.pop("registered_utc")
    if recorded != design:
        raise SafetyError("Kilitlenen ilk ön kayıt veya protokol kaynakları değişti.")
    return design, file_hash(path)


def allow_session(base, number, design_sha, *, now):
    target = base/f"session-{number:02}"
    if target.exists():
        raise SafetyError("Bu pilot oturumu zaten açıldı. Otomatik tekrar yapılmaz.")
    if number == 1:
        return target, None
    previous = base/f"session-{number-1:02}"
    if not (previous/"sha256.json").is_file():
        raise SafetyError("Önceki oturumun kapatılmış kanıtı eksik.")
    payload = previous/"session.json"
    if load(previous/"sha256.json").get("session.json") != file_hash(payload):
        raise SafetyError("Önceki oturum kaydının SHA-256 değeri eşleşmiyor.")
    report = load(payload)
    if report.get("status") != "tamamlandı" or report.get("preregistration_sha256") != design_sha:
        raise SafetyError("Önceki oturum veya ön kayıt doğrulanamadı.")
    earliest = datetime.fromisoformat(report["finished_utc"])+timedelta(hours=MIN_GAP_H)
    if now < earliest:
        raise SafetyError(f"Ayrı dilim için en erken başlangıç {earliest.isoformat()} (UTC).")
    return target, report


def aligned_engine_metrics(block, role, recipes):
    arm = load(block/"block.json")["arms"][role]["measure"]
    worker = arm["workers"][0]
    records = [sample["client_us"] for _, _, _, sample in read_records(block/role/"client-0.bin", recipes[0])]
    if len(records) != worker["done"]:
        raise SafetyError("Ham istemci kaydı ve tamamlanan çağrı sayısı eşleşmiyor.")
    late = worker.get("late_completion")
    if late is not None:
        records.append(late["timing"]["client_us"])
    endpoints = arm["boundary_probe"]
    start, end = endpoints.get("start"), endpoints.get("end")
    engine = engine_delta(start, end, len(records))
    result = {"engine": engine, "client_calls_including_drain": len(records), "client_mean_us": mean(records),
              "boundary_probe_us": {key: row.get("probe_us") for key, row in endpoints.items()},
              "wait_types_ms": worker.get("wait_types_ms"), "phase_totals": arm["phase_totals"]}
    if engine["usable"]:
        result["sql_mean_elapsed_us"] = engine["counts"]["elapsed_us"]/len(records)
        result["sql_mean_cpu_us"] = engine["counts"]["cpu_us"]/len(records)
    return result


def run_session(workspace, folder, owner, specification, prior, report, deadline):
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    with lab.exclusive() as master:
        if monitor_sessions(master):
            raise SafetyError("Panel toplayıcısı etkin. Ölçüm için panel durumu değiştirilmedi.")
        metadata = report["environment"] = environment(workspace, master)
        if not metadata["sql"][1].startswith("Express Edition"):
            raise SafetyError("Bu pilot yalnız SQL Server Express örneğinde çalışabilir.")
        if prior:
            if any(digest(metadata[key]) != digest(prior["environment"][key]) for key in ENVIRONMENT_KEYS):
                raise SafetyError("Önceki oturuma göre sürüm, donanım veya kaydedilen SQL yapılandırması değişti.")
            if digest(capture(lab, LAB, LAB.source).export()) != prior["integrity"][LAB.source.value]:
                raise SafetyError("Kaynak veri özeti önceki oturumla eşleşmiyor.")
        with ZipFile(folder/"protocol-source.zip", "x", compression=ZIP_DEFLATED) as archive:
            for name in metadata["code_sha256"]:
                archive.write(workspace/name, name)
        setup = report["setup"] = {}
        budget_guard(deadline, reserve=40)
        source = prepare(lab, master, owner, uuid4().hex, setup, LAB, express_pilot=True)
        backup = setup["backup"]["file"]
        logical = backup_layout(master, backup)
        expected = digest(source.export())
        try:
            report["connection_diagnostic"] = verify_restore_block(lab, master, owner, backup, logical, target=TARGET)
            recipes = [[make_recipes(lab, LAB, TARGET, clients=1)[0][0]]]
            if recipes != [[LAB.workloads[0]]]:
                raise SafetyError("Pilotun sabit okuma şablonu veya beklenen sonucu değişti.")
            for index, block in enumerate(specification["main"], 1):
                seconds = block["seconds"]
                budget_guard(deadline, reserve=3*(seconds+14))
                result = run_block(folder/f"main-{index:02}", lab, master, owner, source, backup, logical, recipes,
                                   block["order"], seconds, deadline, target=TARGET, tag="5b5-main")
                report["main"].append(result)
                store(folder/"session.json", report)
                print(f"5B.5 oturum {specification['number']} ana blok {index}/4", flush=True)
            report["pilot_descriptive"] = {str(seconds): analyze([b for b in report["main"]
                                                                  if b["comparable_window_s"] == seconds])
                                           for seconds in (8, 16)}
            detail = specification["diagnostic"]
            budget_guard(deadline, reserve=3*(detail["seconds"]+14))
            path = folder/"diagnostic"
            report["diagnostic"] = run_block(
                path, lab, master, owner, source, backup, logical, recipes, detail["order"], detail["seconds"], deadline,
                target=TARGET, tag="5b5-diagnostic", boundary_probe=lambda: observe(lab, TARGET, "5b5-diagnostic"),
                observed_roles=OBSERVED_ROLES)
            report["diagnostic"]["aligned"] = {role: aligned_engine_metrics(path, role, recipes) for role in OBSERVED_ROLES}
            print(f"5B.5 oturum {specification['number']} tanı bloğu tamamlandı", flush=True)
        finally:
            report["integrity"] = {target.value: digest(capture(lab, LAB, target).export())
                                   for target in (*EXPRESS_PILOT_TWINS, LAB.source)}
            if any(checksum != expected for checksum in report["integrity"].values()):
                raise SafetyError("Express ikizlerinin veya kaynağın bitiş özeti değişti.")
            if monitor_sessions(master):
                raise SafetyError("Ölçüm sırasında panel toplayıcısı etkinleşti.")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=int, choices=range(1, 5), required=True)
    args = parser.parse_args()
    workspace = Path(__file__).resolve().parents[4]
    base = workspace/".dbpilot-stage5b5"
    design, checksum = preregister(workspace, base, args.session)
    folder, previous = allow_session(base, args.session, checksum, now=datetime.fromisoformat(utc()))
    memory = workspace/".dbpilot-stage5a/memory/experience.sqlite3"
    memory_before = file_hash(memory) if memory.is_file() else None
    folder.mkdir()
    started = perf_counter_ns()
    report = {"protocol": PROTOCOL, "status": "başladı", "started_utc": utc(), "session": args.session, "client_pid": os.getpid(),
              "preregistration_sha256": checksum, "budget_s": SESSION_BUDGET_S, "main": [], "training_eligible": False}
    print(f"5B.5 arşivi: {folder}", flush=True)
    try:
        owner = atomic_owner(base/"owner-id.txt")
        deadline = started+(SESSION_BUDGET_S-FINALIZATION_RESERVE_S)*1_000_000_000
        run_session(workspace, folder, owner, design["sessions"][args.session-1], previous, report, deadline)
        report["status"] = "tamamlandı"
    except (Exception, KeyboardInterrupt) as error:
        report.update(status="eksik", failure=error_info(error))
        print(str(error), flush=True)
    finally:
        report["memory_sha256_before"] = memory_before
        report["memory_sha256_after"] = file_hash(memory) if memory.is_file() else None
        if report["memory_sha256_after"] != memory_before:
            report.update(status="eksik", failure=error_info(SafetyError("Deneyim hafızası özeti çalışma sırasında değişti.")))
        report["finished_utc"] = utc()
        report["elapsed_s"] = (perf_counter_ns()-started)/1e9
        store(folder/"session.json", report)
        publish_hashes(folder)
    return report["status"] != "tamamlandı"


if __name__ == "__main__":
    raise SystemExit(main())
