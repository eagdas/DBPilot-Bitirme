"""Aynı Baseline üzerinde iki okuma yolunun yerel ek yük denetimi."""

from argparse import ArgumentParser
from dataclasses import asdict, replace
from decimal import Decimal
from hashlib import sha256
import os
from pathlib import Path
import platform
from statistics import median
from time import perf_counter_ns
from uuid import uuid4

import pyodbc

from .__main__ import monitor_sessions, utc
from .benchmark import execute_observed, sample, workload_batch
from .profiles import ADVENTUREWORKS, LAB
from .results import distribution, error_info
from .safety import Lab, MeasurementError, SCENARIO_TWINS, SafetyError, require_owner, rows, value
from .scenario import capture, digest, store
from .scenario_cases import workloads
from .scenario_run import Journal, run_side


AUDIT_GRID = ((LAB, (1, 4, 8)), (ADVENTUREWORKS, (4,)))
AUDIT_MODES = (("yalin", "dmv"), ("dmv", "yalin"), ("dmv", "yalin"), ("yalin", "dmv"))


def read_only_operation(mode, connection, target, owner, run_id, workload, measured):
    if workload.kind != "okuma" or workload.identity_insert is not None:
        raise SafetyError("Ek yük denetiminde yalnızca okuma iş yükü kullanılabilir.")
    start = perf_counter_ns()
    if mode == "dmv":
        result = sample(connection, target, owner, run_id, workload, measured)
    else:
        marker = f"/* DBPilotTwin {run_id} {workload.name} */"
        result = execute_observed(connection, workload_batch(workload, marker), workload)
        if result["result"] != workload.expected:
            raise MeasurementError("Yalın okumada sorgu sonucu eşleşmedi.", result)
    return {**result, "operation_elapsed_us": (perf_counter_ns() - start) / 1000}


def planned_reads(connection, profile, clients):
    plan = []
    for client in range(clients):
        recipes = []
        for workload in workloads(profile, client)[:2]:
            if workload.kind != "okuma":
                raise SafetyError("Okuma tarifi doğrulanamadı.")
            reference = tuple(rows(connection, workload_batch(workload), *workload.parameters.values())[0])
            if workload.expected and workload.expected != reference:
                raise MeasurementError("Önceki aşamadan bilinen okuma sonucu değişti.")
            if profile is ADVENTUREWORKS and client == 0 and not recipes and reference != (1675, Decimal("3687186.5903")):
                raise MeasurementError("AdventureWorks okuması Aşama 4A doğrulamasıyla eşleşmedi.")
            recipes.append(replace(workload, expected=reference))
        plan.append(recipes * 2)
    return plan


def run_arm(root, lab, target, owner, tag, order, plan, mode):
    def measure(*args):
        return read_only_operation(mode, *args)

    with (root / f"{mode}.jsonl").open("x", encoding="utf-8", newline="\n") as file:
        journal = Journal(file)
        try:
            workers = run_side(lab, target, owner, tag, ("isinma", "olcum"), plan, order, journal, operation=measure)
        finally:
            file.flush()
            os.fsync(file.fileno())
    rows_ = [event for event in journal.records if event["phase"] == "olcum" and event["status"] == "geçti"]
    errors = [event for event in journal.records if event.get("status") not in (None, "geçti")]
    expected = sum(len(client) for client in order)
    arm = {"calls_expected": expected, "calls_valid": len(rows_), "errors": errors,
           "client_elapsed_us": distribution([event["client_elapsed_us"] for event in rows_]),
           "operation_elapsed_us": distribution([event["operation_elapsed_us"] for event in rows_]),
           "outside_client_timer_us": distribution([event["operation_elapsed_us"] - event["client_elapsed_us"] for event in rows_])}
    if not errors and len(rows_) == expected and len(workers) == len(order):
        elapsed = (max(worker["end_ns"] for worker in workers) - min(worker["start_ns"] for worker in workers)) / 1e9
        arm.update(status="tamamlandı", wall_seconds=elapsed, calls_per_second=expected / elapsed)
    else:
        arm["status"] = "eksik"
    return arm


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3] / ".dbpilot-stage4b" / f"overhead-{uuid4().hex}"
    root.mkdir(parents=True)
    report = {"label": args.label, "started_utc": utc(), "status": "başladı", "cases": [], "state": {},
              "python": platform.python_version(), "pyodbc": pyodbc.version,
              "code_sha256": {name: sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                              for name in ("audit_overhead.py", "benchmark.py", "scenario_run.py", "scenario_cases.py")}}
    store(root / "audit.json", report)
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    try:
        owner = (root.parent / "owner-id.txt").read_text(encoding="utf-8").strip()
        with lab.exclusive() as master:
            report["sql_version"] = value(master, "SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ProductVersion'))")
            report["odbc_driver_version"] = master.getinfo(pyodbc.SQL_DRIVER_VER)
            report["dbpilot_sessions_before"] = monitor_sessions(master)
            if report["dbpilot_sessions_before"] != 0:
                raise SafetyError("Kalibrasyon başlangıcında DBPilot oturumu açık.")
            for profile, levels in AUDIT_GRID:
                target = SCENARIO_TWINS[profile.source][0]
                with lab.session(target) as connection:
                    require_owner(connection, target, owner)
                    recipes = planned_reads(connection, profile, max(levels))
                initial = capture(lab, profile, target)
                state = report["state"][target.value] = {"before_sha256": digest(initial.export())}
                try:
                    for clients in levels:
                        directory = root / f"{profile.name}-{clients}"
                        directory.mkdir()
                        order = [[(call + client) % 2 for call in range(12)] for client in range(clients)]
                        store(directory / "plan.json", {"calls_by_client": order,
                              "workloads_by_client": [[asdict(workload) for workload in items] for items in recipes[:clients]]})
                        case = {"database": target.value, "clients": clients, "blocks": []}
                        report["cases"].append(case)
                        for number, modes in enumerate(AUDIT_MODES, start=1):
                            folder = directory / str(number)
                            folder.mkdir()
                            tag = uuid4().hex
                            block = {"order": modes, "arms": {}}
                            case["blocks"].append(block)
                            for mode in modes:
                                arm = run_arm(folder, lab, target, owner, tag, order, recipes[:clients], mode)
                                block["arms"][mode] = arm
                                store(root / "audit.json", report)
                            first, second = (block["arms"][mode] for mode in ("yalin", "dmv"))
                            if first["status"] == second["status"] == "tamamlandı":
                                block["wall_overhead_pct"] = (second["wall_seconds"] / first["wall_seconds"] - 1) * 100
                            print(f"{profile.name} · {clients} istemci · blok {number}/4", flush=True)
                        valid = [block["wall_overhead_pct"] for block in case["blocks"] if "wall_overhead_pct" in block]
                        case["valid_blocks"] = len(valid)
                        case["median_wall_overhead_pct"] = median(valid) if valid else None
                        store(root / "audit.json", report)
                finally:
                    final = capture(lab, profile, target)
                    state.update(after_sha256=digest(final.export()), unchanged=initial == final)
                    if not state["unchanged"]:
                        raise SafetyError("Salt okunur denetimde ikiz parmak izi farklı.")
            report["dbpilot_sessions_after"] = monitor_sessions(master)
        report["status"] = ("tamamlandı" if all(case["valid_blocks"] == len(AUDIT_MODES) for case in report["cases"])
                            and report["dbpilot_sessions_after"] == 0 else "eksik")
    except Exception as error:
        report.update(status="eksik", failure=error_info(error))
        print(str(error), flush=True)
    finally:
        report["finished_utc"] = utc()
        store(root / "audit.json", report)
        print(f"Ek yük denetimi: {root / 'audit.json'}", flush=True)
    return int(report["status"] != "tamamlandı")


if __name__ == "__main__":
    raise SystemExit(main())
