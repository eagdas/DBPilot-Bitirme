"""DBPILOTLAB üzerinde eşzamanlı ve yeniden üretilebilir Aşama 4B deneyleri."""

from argparse import ArgumentParser
from dataclasses import asdict, replace
from hashlib import sha256
import csv
import os
from pathlib import Path
import shutil
from time import perf_counter_ns
from uuid import uuid4

import pyodbc

from .__main__ import monitor_sessions, utc
from .profiles import PROFILES
from .results import error_info, json_text
from .safety import Lab, SCENARIO_TWINS, SafetyError, atomic_owner, require_owner, rows, value
from .scenario_cases import bound_statement, discover, grow, validate_candidate, workloads
from .scenario_run import Journal, KINDS, RATIOS, SEED, compare, run_side, schedules, summarize_side
from .twins import build_index, prepare, snapshot, verify_index_delta


PILOT = (("lab", "dmv", "base", (("normal", 1),)),)
MATRIX = (
    ("lab", "dmv", "base", (("normal", 1), ("normal", 4), ("normal", 8), ("okuma", 4), ("karma", 4), ("yazma", 4))),
    ("lab", "dmv", "expanded", (("karma", 4),)),
    ("lab", "manual", "base", (("karma", 4),)),
    ("adventureworks", "dmv", "base", (("karma", 4), ("okuma", 8))),
    ("adventureworks", "dmv", "expanded", (("karma", 4),)),
    ("adventureworks", "manual", "base", (("karma", 4),)),
)


def store(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json_text(data, pretty=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def digest(data):
    return sha256(json_text(data).encode("utf-8")).hexdigest()


def capture(lab, profile, target):
    with lab.session(target) as connection:
        return snapshot(connection, target, profile)


def verify_pair(lab, profile, original, index):
    baseline, candidate = SCENARIO_TWINS[profile.source]
    control = capture(lab, profile, baseline)
    optimized = capture(lab, profile, candidate)
    if control != original:
        raise SafetyError("Baseline verisi veya şeması başlangıçtan farklı.")
    verify_index_delta(optimized, original, index, profile)
    return {target.value: digest(state.export()) for target, state in ((baseline, control), (candidate, optimized))}


def build_workloads(connection, profile, clients):
    for client in range(clients):
        for workload in workloads(profile, client):
            if workload.kind == "okuma":
                start = perf_counter_ns()
                answer = tuple(rows(connection, bound_statement(workload), *workload.parameters.values())[0])
                yield client, replace(workload, expected=answer), (perf_counter_ns() - start) / 1000
            else:
                yield client, workload, None


def group_setup(directory, lab, master, owner, profile, candidate, volume, group):
    start = perf_counter_ns()
    original = prepare(lab, master, owner, uuid4().hex, group, profile, scenario=True)
    baseline, optimized = SCENARIO_TWINS[profile.source]
    # Başarısız büyütme veya indeks oluşturmada da kaynak kanıtı dosyada kalır.
    store(directory / "group.json", group)
    added = {}
    if volume == "expanded":
        for target in (baseline, optimized):
            with lab.session(target) as connection:
                added = grow(connection, target, owner, profile)
    expanded = capture(lab, profile, baseline)
    if expanded != capture(lab, profile, optimized):
        raise SafetyError("İkizler büyütme sonrasında eşdeğer değil.")
    expected = {name: entry["count"] + added.get(name, 0) for name, entry in original.rows.items()}
    if expected != {name: entry["count"] for name, entry in expanded.rows.items()}:
        raise SafetyError("Büyütme hedef satır adetlerini tutturmadı.")
    index = candidate.index
    with lab.session(baseline) as connection:
        require_owner(connection, baseline, owner)
        table_features = tuple(rows(connection, """
            SELECT SUM(CASE WHEN p.index_id IN(0,1) THEN p.row_count ELSE 0 END),
                   SUM(p.used_page_count)*8192, SUM(p.reserved_page_count)*8192,
                   (SELECT COUNT(*) FROM sys.indexes WHERE object_id=OBJECT_ID(?) AND index_id>0)
            FROM sys.dm_db_partition_stats p WHERE p.object_id=OBJECT_ID(?)
        """, index.qualified_table, index.qualified_table)[0])
        if not table_features[0]:
            raise SafetyError("Aday tablosu veya satır sayısı doğrulanamadı.")
        database_bytes = value(connection, "SELECT SUM(CONVERT(bigint,size))*8192 FROM sys.database_files WHERE type=0")
        known = list(build_workloads(connection, profile, 8))
    client_workloads = [[workload for worker, workload, _ in known if worker == client] for client in range(8)]
    condition_features = {
        "database": profile.source.value, "volume": volume, "volume_growth": added,
        "table_counts": expected, "database_data_file_bytes": database_bytes,
        "index_table_before": dict(zip(("row_count", "used_bytes", "reserved_bytes", "index_count"), table_features)),
        "table_schema": [row for row in expanded.schema if row[0] == (index.table if profile.name == "lab" else f"{index.schema}.{index.table}")],
        "baseline_read_probes": [{"client": worker + 1, "workload": workload.name,
                                  "parameters": workload.parameters, "client_elapsed_us": latency}
                                 for worker, workload, latency in known if latency is not None],
        "candidate": asdict(candidate), "data_digest": digest(expanded.export()),
    }
    with lab.session(optimized) as connection:
        require_owner(connection, optimized, owner)
        reason = validate_candidate(connection, profile, index)
        if reason:
            raise SafetyError(reason)
        built = build_index(connection, optimized, owner, index)
    group.update({"features_before": condition_features, "index_cost": built,
                  "setup_seconds": (perf_counter_ns() - start) / 1e9})
    return expanded, client_workloads


def run_experiment(directory, lab, master, owner, profile, index, initial, operations, group, scenario, clients, calls, ordinal):
    experiment_id = directory.name
    directory.mkdir()
    start = perf_counter_ns()
    baseline, candidate = SCENARIO_TWINS[profile.source]
    features = {**group["features_before"], "scenario": scenario, "clients": clients,
                "operation_ratios_pct": dict(zip(KINDS, RATIOS[scenario])), "ratio_unit": "sorgu_çağrısı",
                "transaction_mode": "rollback"}
    condition = {key: features[key] for key in ("database", "volume", "data_digest", "scenario", "clients", "transaction_mode")}
    condition["index"] = (index.schema, index.table, index.keys, sorted(index.include))
    schedule = schedules(scenario, clients, calls, SEED)
    order = (baseline, candidate) if ordinal % 2 else (candidate, baseline)
    result = {"id": experiment_id, "condition_id": digest(condition), "started_utc": utc(),
              "status": "başladı", "features_before": features, "seed": SEED, "calls_per_client": calls,
              "side_order": [target.value for target in order], "plan_digest": digest(schedule),
              "index_cost": group["index_cost"], "group_setup_seconds": group["setup_seconds"], "sides": {}}
    store(directory / "plan.json", {"operations_by_client": schedule,
                                    "workloads_by_client": [[asdict(workload) for workload in workloads_] for workloads_ in operations[:clients]]})
    store(directory / "result.json", result)
    comparison = None
    try:
        result["start_verification"] = verify_pair(lab, profile, initial, index)
        result["dbpilot_sessions_before"] = monitor_sessions(master)
        with (directory / "samples.jsonl").open("x", encoding="utf-8", newline="\n") as file:
            journal = Journal(file)
            try:
                for target in order:
                    stats = run_side(lab, target, owner, experiment_id, ("isinma", "olcum"), operations, schedule, journal)
                    result["sides"][target.value] = summarize_side(journal.records, target, stats)
            finally:
                file.flush()
                os.fsync(file.fileno())
            result["errors"] = [row for row in journal.records if row.get("status") not in (None, "geçti")]
        result["dbpilot_sessions_after"] = monitor_sessions(master)
        if result["errors"] or any(side["operations_succeeded"] != calls * clients for side in result["sides"].values()):
            statuses = {row["status"] for row in result["errors"]}
            result["status"] = next((status for status in ("güvenlik_engeli", "altyapı_hatası", "sql_hatası", "ölçüm_hatası")
                                     if status in statuses), "ölçüm_hatası")
        else:
            comparison = compare(result["sides"][baseline.value], result["sides"][candidate.value])
            result["status"] = "tamamlandı"
    except Exception as error:
        result["failure"] = error_info(error)
        result["status"] = result["failure"]["status"]
    finally:
        try:
            result["end_verification"] = verify_pair(lab, profile, initial, index)
            if result.get("start_verification") and result["end_verification"] != result["start_verification"]:
                raise SafetyError("İkizlerin başlangıç ve bitiş parmak izleri farklı.")
        except Exception as error:
            result["verification_failure"] = error_info(error)
            result["status"] = "güvenlik_engeli"
        if result["status"] == "tamamlandı":
            result["outcomes_after"] = comparison
        result["finished_utc"] = utc()
        result["wall_seconds"] = (perf_counter_ns() - start) / 1e9
        store(directory / "result.json", result)
    return result


def matrix_csv(path, results):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("experiment_id", "condition_id", "database", "candidate", "volume", "scenario", "clients", "status",
                         "outcome", "median_latency_gain_pct", "throughput_change_pct", "wall_seconds"))
        for result in results:
            before = result["features_before"]
            after = result.get("outcomes_after", {}) if result["status"] == "tamamlandı" else {}
            latency = after.get("improvement_pct", {}).get("tum", {}).get("client_elapsed_us", {}).get("median")
            writer.writerow((result["id"], result["condition_id"], before["database"], before["candidate"]["index"]["name"],
                             before["volume"], before["scenario"], before["clients"], result["status"], after.get("outcome"),
                             latency, after.get("throughput_change_pct"), result["wall_seconds"]))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", choices=("pilot", "standard"), default="pilot")
    parser.add_argument("--calls", type=int, choices=(20, 40, 60, 80, 100), default=20, help="İstemci başına çağrı")
    parser.add_argument("--profile", choices=("all", *PROFILES), default="all")
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    spec = [(profile, candidate, volume, cases) for profile, candidate, volume, cases in
            (PILOT if args.matrix == "pilot" else MATRIX) if args.profile in ("all", profile)]
    if not spec:
        parser.error("Seçilen profilde bu deney matrisi yok.")
    root = Path(__file__).resolve().parents[3] / ".dbpilot-stage4b"
    session_id = uuid4().hex
    folder = root / session_id
    folder.mkdir(parents=True)
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    owner = atomic_owner(root / "owner-id.txt")
    started = perf_counter_ns()
    report = {"id": session_id, "label": args.label, "mode": args.matrix, "started_utc": utc(),
              "groups": [], "experiments": [], "discovery": {}, "seed": SEED}
    results = []
    ordinal = 0
    try:
        with lab.exclusive() as master:
            base_path = value(master, "SELECT CONVERT(nvarchar(4000),SERVERPROPERTY('InstanceDefaultDataPath'))")
            backup_path = value(master, "SELECT CONVERT(nvarchar(4000),SERVERPROPERTY('InstanceDefaultBackupPath'))")
            report["disk_free_bytes"] = {path: shutil.disk_usage(path).free for path in {Path(base_path).anchor, Path(backup_path).anchor}}
            if min(report["disk_free_bytes"].values()) < 4 * 1024**3:
                raise SafetyError("Senaryo matrisi için laboratuvar disk bütçesi yetersiz.")
            catalog = {}
            for name in dict.fromkeys(entry[0] for entry in spec):
                profile = PROFILES[name]
                with lab.session(profile.source) as connection:
                    catalog[name], suggestions, rejected = discover(connection, profile)
                report["discovery"][name] = {"suggestions": suggestions, "rejected": rejected,
                                               "accepted": {key: asdict(item) for key, item in catalog[name].items()}}
            for name, key, volume, cases in spec:
                profile = PROFILES[name]
                group_path = folder / f"{name}-{key}-{volume}"
                group_path.mkdir()
                group = {"profile": name, "candidate_type": key, "volume": volume, "status": "başladı"}
                report["groups"].append(group)
                try:
                    if key not in catalog[name]:
                        raise SafetyError(f"{name}: doğrulanmış {key} adayı bulunamadı.")
                    candidate = catalog[name][key]
                    print(f"{session_id} · {group_path.name} hazırlanıyor", flush=True)
                    original, operations = group_setup(group_path, lab, master, owner, profile, candidate, volume, group)
                    for scenario, clients in cases:
                        ordinal += 1
                        case_directory = group_path / uuid4().hex
                        result = run_experiment(case_directory, lab, master, owner, profile, candidate.index, original,
                                                operations, group, scenario, clients, args.calls, ordinal)
                        results.append(result)
                        report["experiments"].append(str(case_directory.relative_to(folder)))
                        print(f"{name} · {volume} · {scenario}/{clients} · {result['status']}", flush=True)
                        if result["status"] == "güvenlik_engeli":
                            raise SafetyError("Deney güvenlik engeliyle durdu.")
                    group["status"] = "tamamlandı"
                except Exception as error:
                    group["failure"] = error_info(error)
                    group["status"] = group["failure"]["status"]
                    print(f"{group_path.name}: {error}", flush=True)
                finally:
                    try:
                        if "source_before" in group:
                            group["source_unchanged"] = capture(lab, profile, profile.source).export() == group["source_before"]
                            if not group["source_unchanged"]:
                                raise SafetyError("Kaynak doğrulaması değişiklik saptadı.")
                    finally:
                        store(group_path / "group.json", group)
                        store(folder / "matrix.json", report)
    except Exception as error:
        report["failure"] = error_info(error)
        print(f"Senaryo motoru durdu: {error}", flush=True)
    finally:
        report["finished_utc"] = utc()
        report["wall_seconds"] = (perf_counter_ns() - started) / 1e9
        store(folder / "matrix.json", report)
        matrix_csv(folder / "matrix.csv", results)
        print(f"Sonuç dizini: {folder}", flush=True)
    return int("failure" in report or any(group["status"] != "tamamlandı" for group in report["groups"])
               or any(result["status"] != "tamamlandı" for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
