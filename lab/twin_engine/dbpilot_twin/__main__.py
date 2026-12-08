import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
import platform
import sys
from uuid import uuid4

import pyodbc

from .benchmark import WORKLOADS, run_workloads
from .results import error_info, save
from .safety import DRIVER, INSTANCE, SERVER, Lab, SafetyError, Target, atomic_owner, rows, value
from .twins import INDEX, INDEX_DDL, create_candidate_index, prepare, snapshot


def utc():
    return datetime.now(timezone.utc).isoformat()


def parser():
    arguments = argparse.ArgumentParser(description="DBPILOTLAB yedek/geri yükleme ve indeks deney motoru")
    arguments.add_argument("command", choices=("prepare", "run"),
                           help="prepare eşdeğer kopyaları hazırlar, run ayrıca indeks deneyini yürütür")
    arguments.add_argument("--repetitions", type=int, default=16, help="Her iş yükü için ölçülen çift sayısı")
    arguments.add_argument("--warmups", type=int, default=4, help="Her iş yükü için ısınma çift sayısı")
    arguments.add_argument("--label", default="", help="Tekrar koşularını ayırt eden açıklama")
    arguments.add_argument("--collector-state", choices=("unknown", "web-only", "panel-stopped"), default="unknown",
                           help="Deney başında gözlenen DBPilot toplayıcı durumu")
    return arguments


def monitor_sessions(master):
    return value(master, """
        SELECT COUNT(*) FROM sys.dm_exec_sessions
        WHERE is_user_process=1 AND program_name=N'DBPilot'
        """)


def check_after(lab, original, result):
    states = {}
    for target in (Target.BASELINE, Target.CANDIDATE):
        with lab.session(target) as connection:
            states[target] = snapshot(connection, target)
    result["after"] = {target.value: state.export() for target, state in states.items()}
    if states[Target.BASELINE] != original:
        raise SafetyError("Baseline deney sonrasında kaynak başlangıcıyla eşleşmiyor.")
    candidate = states[Target.CANDIDATE]
    non_candidate = tuple(row for row in candidate.indexes if row[1] != INDEX)
    if not any(row[0] == "Orders" and row[1] == INDEX for row in candidate.indexes):
        raise SafetyError("Candidate doğrulamasında deney indeksi bulunamadı.")
    if (candidate.rows, candidate.schema, non_candidate, candidate.settings) != (
        original.rows, original.schema, original.indexes, original.settings
    ):
        raise SafetyError("Candidate verisi geri alma sonrasında kaynak başlangıcıyla eşleşmiyor.")
    result["twins_consistent_after_rollback"] = True


def main():
    args = parser().parse_args()
    if args.repetitions < 1 or args.warmups < 0:
        parser().error("Tekrar sayısı en az 1, ısınma sayısı en az 0 olmalıdır.")
    root = Path(__file__).resolve().parents[3] / ".dbpilot-experiments"
    run_id = uuid4().hex
    directory = root / run_id
    directory.mkdir(parents=True)
    pyodbc.pooling = False
    result = {
        "format_version": 1, "experiment_id": run_id, "label": args.label, "command": args.command,
        "started_utc": utc(), "status": "başladı", "repetitions": args.repetitions, "warmups": args.warmups,
        "source": Target.SOURCE.value, "instance": INSTANCE, "server": SERVER,
        "index": {"name": INDEX, "table": "dbo.Orders", "key_columns": ["CustomerId", "OrderDate"],
                  "candidate_sql": INDEX_DDL, "baseline_added_index_bytes": 0, "target": Target.CANDIDATE.value},
        "environment": {
            "driver": DRIVER, "pyodbc": pyodbc.version, "python": platform.python_version(),
            "session_target": "Windows Shared memory", "dbpilot_collectors": args.collector_state,
            "database_isolation": "READ COMMITTED", "command_timeout_seconds": 20, "lock_timeout_ms": 5000,
            "backup_restore_timeout_seconds": 120, "odbc_pooling": False,
        },
        "protocol": {
            "workload_concurrency": 1, "same_instance": True, "shared_cache_and_host": True,
            "server_caches_cleared": False, "order": "AB, BA",
            "write_transaction": "Her yazma tek işlemde ve ölçüm sonrasında geri alınır.",
            "cpu_elapsed_units": "SQL Server DMV mikrosaniye; istemci perf_counter mikrosaniye",
            "p95": "Uçlar dahil doğrusal yüzdelik", "positive_change": "Daha az süre, CPU, G/Ç",
        },
        "workloads": {workload.name: asdict(workload) for workload in WORKLOADS},
        "samples": [],
    }
    save(directory, result)
    try:
        if DRIVER not in pyodbc.drivers():
            raise SafetyError(f"Gerekli ODBC sürücüsü bulunamadı: {DRIVER}.")
        owner = atomic_owner(root / "owner-id.txt")
        lab = Lab(pyodbc.connect)
        with lab.exclusive() as master:
            info = rows(master, """
                SELECT CONVERT(nvarchar(128), SERVERPROPERTY('ProductVersion')),
                       CONVERT(nvarchar(128), SERVERPROPERTY('Edition'))
                """)[0]
            result["environment"]["sql_version"], result["environment"]["sql_edition"] = tuple(info)
            result["environment"]["dbpilot_sessions_before"] = monitor_sessions(master)
            try:
                print(f"Deney {run_id} · yedek ve ikiz doğrulaması", flush=True)
                original = prepare(lab, master, owner, run_id, result)
                if args.command == "run":
                    print("Başlangıçlar eşdeğer. Aday indeks ve okuma/yazma ölçümü başlıyor.", flush=True)
                    result["stage"] = "aday_indeksi"
                    with lab.session(Target.CANDIDATE) as connection:
                        result["index"].update(create_candidate_index(connection, Target.CANDIDATE, owner))
                    result["stage"] = "iş_yükü_ölçümü"
                    run_workloads(lab, owner, run_id, args.repetitions, args.warmups, result["samples"])
                    result["stage"] = "son_durum_doğrulaması"
                    check_after(lab, original, result)
            finally:
                result["environment"]["dbpilot_sessions_after"] = monitor_sessions(master)
                if "source_before" in result:
                    with lab.session(Target.SOURCE) as source_connection:
                        after = snapshot(source_connection, Target.SOURCE).export()
                        result["source_after"] = after
                        result["source_unchanged"] = after == result["source_before"]
                    if not result["source_unchanged"]:
                        raise SafetyError("Kaynak veritabanının başlangıç ve bitiş görüntüleri farklı.")
            result["status"] = "tamamlandı"
    except Exception as error:
        result["failure"] = error_info(error)
        result["status"] = result["failure"]["status"]
        print(f"Deney durdu ({result['status']}). {error}", file=sys.stderr)
    finally:
        result["finished_utc"] = utc()
        save(directory, result)
        print(f"Sonuç dosyası: {directory / 'results.json'}")
    return 0 if result["status"] == "tamamlandı" else 1


if __name__ == "__main__":
    raise SystemExit(main())
