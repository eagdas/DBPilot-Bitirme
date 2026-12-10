"""Dört istemcili yoğun okuma doğrulaması ve ayrı ölçüm ek yükü karşılaştırması."""

from argparse import ArgumentParser
from dataclasses import asdict
import os
from pathlib import Path
from random import Random
from statistics import median
from time import perf_counter_ns
from uuid import uuid4

import pyodbc

from .__main__ import monitor_sessions, utc
from .benchmark import sample
from .profiles import LAB
from .results import distribution, error_info
from .safety import CONFIRM_TWINS, Lab, SafetyError, atomic_owner, require_owner, value
from .scenario import build_workloads, capture, digest, store
from .scenario_cases import validate_candidate
from .scenario_run import Journal, compare, run_side, schedules, summarize_side
from .twins import build_index, prepare, verify_index_delta


CLIENTS = 4
LONG_CALLS = 1200
CONTROL_CALLS = 60
SEED = 202612105
READ_PROTOCOL = "s5a-read-mixed-paired-light-v1"
BASELINE, CANDIDATE = CONFIRM_TWINS


def repeated_plan(calls, seed):
    if calls <= 0 or calls % 20:
        raise ValueError("Yoğun okuma planının çağrı sayısı 20'nin pozitif katı olmalı.")
    order = [[] for _ in range(CLIENTS)]
    for offset in range(0, calls, 20):
        for client, calls_ in enumerate(schedules("okuma", CLIENTS, 20, seed + offset)):
            order[client].extend(calls_)
    return order


def balanced_orders(seed):
    orders = [CONFIRM_TWINS, CONFIRM_TWINS[::-1]] * 3
    Random(seed).shuffle(orders)
    return orders


def arm(lab, directory, target, owner, tag, recipes, plan, mode):
    def operation(*args):
        return sample(*args, collect_dmv=mode == "dmv")

    with (directory / f"{target.value}-{mode}.jsonl").open("x", encoding="utf-8", newline="\n") as file:
        journal = Journal(file)
        try:
            workers = run_side(lab, target, owner, tag, ("isinma", "olcum"), recipes, plan, journal,
                               operation=operation, fail_fast=True)
        finally:
            file.flush()
            os.fsync(file.fileno())
    summary = summarize_side(journal.records, target, workers)
    summary["errors"] = [row for row in journal.records if row.get("status") not in (None, "geçti")]
    summary["complete"] = (not summary["errors"] and len(workers) == CLIENTS
                           and summary["operations_succeeded"] == sum(map(len, plan)))
    return summary


def verify_pair(lab, source):
    states = [capture(lab, LAB, target) for target in CONFIRM_TWINS]
    if states[0] != source:
        raise SafetyError("Doğrulama Baseline başlangıç verisiyle eşleşmiyor.")
    verify_index_delta(states[1], source, LAB.index, LAB)
    return {target.value: digest(state.export()) for target, state in zip(CONFIRM_TWINS, states, strict=True)}


def paired_result(sides):
    if not all(sides[target.value]["complete"] for target in CONFIRM_TWINS):
        return None
    return compare(sides[BASELINE.value], sides[CANDIDATE.value])


def long_pair(lab, directory, owner, recipes, source, features, policy_order, seed, index_cost):
    directory.mkdir()
    plan = repeated_plan(LONG_CALLS, seed)
    store(directory / "plan.json", {"operation_by_client": plan, "recipes": [[asdict(work) for work in client] for client in recipes]})
    condition = {"protocol": READ_PROTOCOL, "candidate": features["candidate"]["index"],
                 "data_digest": features["data_digest"], "calls_per_client": LONG_CALLS, "clients": CLIENTS}
    record = {"id": directory.name, "protocol_id": READ_PROTOCOL, "condition_id": digest(condition), "status": "başladı",
              "started_utc": utc(), "features_before": features, "sides": {}, "index_cost": index_cost,
              "side_order": [target.value for target in policy_order], "seed": seed, "calls_per_client": LONG_CALLS}
    store(directory / "result.json", record)
    start = perf_counter_ns()
    try:
        record["start_verification"] = verify_pair(lab, source)
        for target in policy_order:
            record["sides"][target.value] = arm(lab, directory, target, owner, directory.name, recipes, plan, "light")
            store(directory / "result.json", record)
        record["end_verification"] = verify_pair(lab, source)
        if record["start_verification"] != record["end_verification"]:
            raise SafetyError("Doğrulama parmak izleri değişti.")
        outcome = paired_result(record["sides"])
        if outcome is None:
            record["errors"] = [error for side in record["sides"].values() for error in side["errors"]]
            record["status"] = "eksik"
        else:
            record.update(status="tamamlandı", outcomes_after=outcome)
    except Exception as error:
        record.update(status="eksik", failure=error_info(error))
    finally:
        record["finished_utc"] = utc()
        record["wall_seconds"] = (perf_counter_ns() - start) / 1e9
        store(directory / "result.json", record)
    return record


def diagnostic_order():
    a, b = CONFIRM_TWINS
    return (
        ((a, "light"), (b, "light"), (a, "dmv"), (b, "dmv")),
        ((b, "dmv"), (a, "dmv"), (b, "light"), (a, "light")),
        ((b, "light"), (a, "light"), (a, "dmv"), (b, "dmv")),
        ((b, "dmv"), (a, "dmv"), (a, "light"), (b, "light")),
    )


def diagnostic_block(lab, directory, owner, recipes, source, number, order):
    directory.mkdir()
    plan = repeated_plan(CONTROL_CALLS, SEED + 10000 + number * 100)
    store(directory / "plan.json", {"operation_by_client": plan})
    record = {"order": [(target.value, mode) for target, mode in order], "sides": {"light": {}, "dmv": {}}}
    record["start_verification"] = verify_pair(lab, source)
    for target, mode in order:
        record["sides"][mode][target.value] = arm(lab, directory, target, owner, uuid4().hex, recipes, plan, mode)
        store(directory / "diagnostic.json", record)
    record["end_verification"] = verify_pair(lab, source)
    if record["start_verification"] != record["end_verification"]:
        raise SafetyError("Tanı bloğunda ikiz verisi değişti.")
    record["comparisons"] = {mode: paired_result(sides) for mode, sides in record["sides"].items()}
    if all(record["comparisons"].values()):
        record["overhead_wall_pct"] = {
            target.value: (record["sides"]["dmv"][target.value]["elapsed_s"] /
                           record["sides"]["light"][target.value]["elapsed_s"] - 1) * 100 for target in CONFIRM_TWINS
        }
    store(directory / "diagnostic.json", record)
    return record


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3] / ".dbpilot-stage5a"
    directory = root / f"confirmation-{uuid4().hex}"
    directory.mkdir(parents=True)
    report = {"label": args.label, "started_utc": utc(), "status": "başladı", "protocol": READ_PROTOCOL,
              "experiments": [], "diagnostics": [], "seed": SEED, "setup": {}}
    store(directory / "confirmation.json", report)
    owner = atomic_owner(root / "confirmation-owner-id.txt")
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    try:
        with lab.exclusive() as master:
            report["dbpilot_sessions_before"] = monitor_sessions(master)
            report["sql_version"] = value(master, "SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ProductVersion'))")
            if report["dbpilot_sessions_before"]:
                raise SafetyError("Doğrulama başlamadan önce panel toplayıcıları durdurulmalı.")
            original = prepare(lab, master, owner, uuid4().hex, report["setup"], confirmation=True)
            with lab.session(BASELINE) as connection:
                items = list(build_workloads(connection, LAB, CLIENTS))
            recipes = [[workload for worker, workload, _ in items if worker == client] for client in range(CLIENTS)]
            if recipes[0][0].expected != LAB.workloads[0].expected:
                raise SafetyError("Referans müşteri okuması beklenen veriyi döndürmedi.")
            features = {"database": LAB.source.value, "volume": "base", "scenario": "okuma", "clients": CLIENTS,
                        "data_digest": digest(original.export()), "table_counts": {k: v["count"] for k, v in original.rows.items()},
                        "transaction_mode": "rollback", "ratio_unit": "sorgu_çağrısı",
                        "operation_ratios_pct": {"okuma": 90, "ekleme": 5, "guncelleme": 5},
                        "candidate": {"index": asdict(LAB.index), "origin": "önceki_sql_server_dmv", "estimated_impact_pct": None}}
            with lab.session(CANDIDATE) as connection:
                require_owner(connection, CANDIDATE, owner)
                duplicate = validate_candidate(connection, LAB, LAB.index)
                if duplicate:
                    raise SafetyError(duplicate)
                index_cost = build_index(connection, CANDIDATE, owner, LAB.index)
            report["index_cost"] = index_cost
            print(f"Doğrulama çıktı dizini: {directory}", flush=True)
            results = []
            for number, order in enumerate(balanced_orders(SEED), start=1):
                folder = directory / uuid4().hex
                result = long_pair(lab, folder, owner, recipes, original, features, order, SEED + number * 1000, index_cost)
                results.append(result)
                report["experiments"].append(folder.name)
                store(directory / "confirmation.json", report)
                print(f"Uzun okuma bloğu {number}/6 · {result['status']}", flush=True)
                if result["status"] != "tamamlandı":
                    raise SafetyError("Uzun okuma bloğu eksik. Ham kayıtlar saklandı.")
            for number, order in enumerate(diagnostic_order(), start=1):
                folder = directory / f"diagnostic-{number}"
                record = diagnostic_block(lab, folder, owner, recipes, original, number, order)
                report["diagnostics"].append(folder.name)
                store(directory / "confirmation.json", report)
                print(f"Ek yük bloğu {number}/4", flush=True)
                if not all(record["comparisons"].values()):
                    raise SafetyError("Ek yük bloğu eksik. Ham kayıtlar saklandı.")
            report["source_unchanged"] = capture(lab, LAB, LAB.source) == original
            report["dbpilot_sessions_after"] = monitor_sessions(master)
            if not report["source_unchanged"] or report["dbpilot_sessions_after"]:
                raise SafetyError("Doğrulamanın kaynak veya toplayıcı denetimi geçmedi.")
            deltas = [result["outcomes_after"]["throughput_change_pct"] for result in results]
            report.update(status="tamamlandı", paired_throughput_change_pct=distribution(deltas),
                          median_paired_throughput_change_pct=median(deltas))
    except Exception as error:
        report.update(status="eksik", failure=error_info(error))
        print(str(error), flush=True)
    finally:
        report["finished_utc"] = utc()
        store(directory / "confirmation.json", report)
        print(f"Doğrulama: {directory / 'confirmation.json'}", flush=True)
    return int(report["status"] != "tamamlandı")


if __name__ == "__main__":
    raise SystemExit(main())
