"""Onaylı, tek oturumluk SQLQueryStress karşılaştırmasını çalıştırır."""

from argparse import ArgumentParser
import csv
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import shutil
from subprocess import Popen, TimeoutExpired
from time import perf_counter, perf_counter_ns, sleep
from uuid import uuid4


spec = spec_from_file_location("sqlstress_input", Path(__file__).with_name("Prepare-DBPilotSqlStressDiagnostic.py"))
inputs = module_from_spec(spec)
spec.loader.exec_module(inputs)

import pyodbc
from dbpilot_twin.__main__ import monitor_sessions
from dbpilot_twin.safety import Lab, SafetyError, Target, require_owner, rows
from dbpilot_twin.scenario import digest, store
from dbpilot_twin.scientific.reliability_probe import engine_delta, lab_resources
from dbpilot_twin.scientific.runner import run_arm
from dbpilot_twin.scientific.study import publish_hashes
from dbpilot_twin.twins import restore_sessions, snapshot


ROOT = inputs.ROOT
TARGET = inputs.TARGET
WORK = inputs.LAB.workloads[0]
PILOT = ROOT / ".dbpilot-stage5b5"
TOOLS = ROOT / ".dbpilot-validation/tools"
PACKAGE = TOOLS / "sqlstresscmd-0.9.23/.store/sqlstresscmd/0.9.23/sqlstresscmd/0.9.23"
DOTNET = TOOLS / "dotnet-10.0.404/dotnet.exe"


def utc():
    return datetime.now(UTC).isoformat()


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def prior_evidence():
    session = PILOT / "session-01"
    manifest = json.loads((session / "sha256.json").read_bytes())
    registration = PILOT / "preregistration.json"
    frozen = json.loads(registration.read_bytes())
    paths = {session / name: checksum for name, checksum in manifest.items()}
    paths.update({ROOT / name: checksum for name, checksum in frozen["source_sha256"].items()})
    report = json.loads((session / "session.json").read_bytes())
    paths[registration] = report["preregistration_sha256"]
    paths[ROOT / ".dbpilot-stage5a/memory/experience.sqlite3"] = report["memory_sha256_after"]
    for path, expected in paths.items():
        if file_hash(path) != expected:
            raise SafetyError(f"Önceki kayıt veya kaynak özeti farklı: {path.name}")
    return {"records": len(manifest), "sources": len(frozen["source_sha256"]),
            "source_data_sha256": report["integrity"]["DBPilot_Lab"],
            "preregistration_sha256": paths[registration], "memory_sha256": report["memory_sha256_after"]}


def inspect_plans(lab, tag, *, resources=False):
    start = perf_counter_ns()
    with lab.session(Target.MASTER) as connection:
        result = rows(connection, """
            SELECT CONVERT(varchar(130),q.plan_handle,1),q.statement_start_offset,q.plan_generation_num,
                CONVERT(varchar(18),q.query_hash,1),CONVERT(varchar(18),q.query_plan_hash,1),
                q.execution_count,q.total_elapsed_time,q.total_worker_time,q.total_logical_reads,
                q.total_physical_reads,q.total_logical_writes,q.total_rows,p.set_options
            FROM sys.dm_exec_query_stats q CROSS APPLY sys.dm_exec_sql_text(q.sql_handle) s
            OUTER APPLY (SELECT MAX(CASE WHEN a.attribute=N'dbid' THEN TRY_CONVERT(int,a.value) END) dbid,
                MAX(CASE WHEN a.attribute=N'set_options' THEN TRY_CONVERT(int,a.value) END) set_options
                FROM sys.dm_exec_plan_attributes(q.plan_handle) a) p
            WHERE COALESCE(s.dbid,p.dbid)=DB_ID(?) AND CHARINDEX(?,s.text)>0
                AND CHARINDEX(N'EXEC sys.sp_executesql',s.text)=0
            ORDER BY q.plan_handle,q.statement_start_offset,q.plan_generation_num
        """, TARGET.value, f"/* DBPilot5B {tag} ")
        observation = {"plans": [tuple(row[:11]) for row in result],
                       "rows_and_options": [(*row[:5], row[11], row[12]) for row in result]}
        if resources:
            observation["resources"] = lab_resources(connection)
    observation["probe_ms"] = (perf_counter_ns() - start) / 1e6
    return observation


def validate_counts(before, after, calls, *, preflight=False):
    comparison = engine_delta(before, after, calls)
    old = {tuple(row[:5]): row[5] for row in before["rows_and_options"]}
    current = {tuple(row[:5]): row[5] for row in after["rows_and_options"]}
    executed = {tuple(row[:5]): row[5] for row in before["plans"]}
    active = {tuple(row[:5]) for row in after["plans"] if row[5] > executed.get(tuple(row[:5]), 0)}
    comparison["rows"] = sum(total - old.get(key, 0) for key, total in current.items())
    comparison["active_contexts"] = sorted({(row[3], row[4], row[6]) for row in after["rows_and_options"]
                                            if tuple(row[:5]) in active})
    if comparison["rows"] != calls or comparison["observed_executions"] != calls:
        raise SafetyError("DMV yürütme veya döndürülen satır sayısı eşleşmedi.")
    if not preflight and (not comparison["usable"] or comparison["new_plan_keys"] or len(comparison["active_contexts"]) != 1):
        raise SafetyError("Ölçüm sırasında plan veya sayaç kapsamı değişti.")
    return comparison


def require_idle(master, allowed=None):
    sessions = {session["session_id"] for session in restore_sessions(master, TARGET)}
    expected = {allowed} if allowed is not None else set()
    if monitor_sessions(master) or sessions != expected:
        raise SafetyError("DBPilot toplayıcısı veya hedef ikizde başka oturum etkin.")


def verified_snapshot(lab, owner, expected):
    with lab.session(TARGET) as connection:
        require_owner(connection, TARGET, owner)
        actual = digest(snapshot(connection, TARGET, inputs.LAB).export())
    if actual != expected:
        raise SafetyError("İkizin veri, tablo veya indeks özeti arşivlenmiş sentetik başlangıçla eşleşmiyor.")
    return actual


def cli_run(runtime, folder, sql, calls, hard_end, label):
    config = folder / f"{label}.json"
    output = folder / f"{label}.csv"
    store(config, inputs.settings(sql, calls))
    if hard_end - perf_counter() < 12:
        raise TimeoutError("CLI başlangıcı için yeterli süre kalmadı.")
    start = perf_counter()
    with (folder / f"{label}.log").open("xb") as log:
        process = Popen([str(DOTNET), str(runtime / "sqlstresscmd.dll"), "-s", str(config),
                         "-t", "1", "-r", str(output)], cwd=runtime, stdout=log, stderr=log)
        try:
            code = process.wait(timeout=max(0, hard_end - perf_counter()))
        except TimeoutExpired as error:
            raise TimeoutError(f"CLI süresi doldu. Oturum zorla kapatılmadı. PID {process.pid}.") from error
    if code or not output.is_file():
        raise SafetyError(f"CLI çıktı üretemedi veya hata döndürdü: {label}.")
    with output.open(encoding="utf-8-sig", newline="") as stream:
        record, = csv.DictReader(stream)
    if int(record["CompletedIterations"]) != calls or int(record["Threads"]) != 1:
        raise SafetyError(f"CLI çağrı veya işçi sayısı eşleşmedi: {label}.")
    return {"start_time": record["TestStartTime"], "client_mean_ms": float(record["AvgClientSeconds"]) * 1000,
            "cli_elapsed": record["ElapsedTime"], "process_wall_s": perf_counter() - start, "pid": process.pid}


def do_arm(actor, folder, runtime, lab, owner, tag, cutoff, hard_end, calls=inputs.CALLS):
    folder.mkdir()
    preflight = calls == 1
    if actor == "A":
        boundary = (lambda: inspect_plans(lab, tag, resources=preflight))
        result = run_arm(lab, TARGET, owner, folder / "python", tag, [[WORK]], [[0]*calls], "packed",
                         warmup_plans=[[] if preflight else [0]*inputs.WARMUPS], stability=True,
                         boundary_probe=boundary, deadline_ns=int(cutoff * 1e9))
        store(folder / "python.json", result)
        if not result["complete"]:
            raise SafetyError("Python kolu tamamlanmadı.")
        before = result["boundary_probe"]["start"]
        after = result["boundary_probe"]["end"]
        summary = {f"client_{key}_ms": value / 1000 for key, value in result["summaries"]["tum"]["client_us"].items()
                   if key in ("p50", "p95", "median", "mean")}
        summary["measurement_wall_s"] = result["wall_seconds"]
        summary["waits_ms"] = result["workers"][0].get("wait_types_ms")
    else:
        expiry = datetime.now(UTC) + timedelta(seconds=cutoff - perf_counter())
        sql = inputs.query(WORK, owner, expiry).replace(f"DBPilot5B {inputs.TAG} ", f"DBPilot5B {tag} ")
        if preflight:
            sql = """IF NOT EXISTS (SELECT 1 FROM sys.dm_exec_sessions WHERE session_id=@@SPID
                AND transaction_isolation_level=2 AND program_name=N'DBPilot-SqlStress-Diagnostic'
                AND CONVERT(nvarchar(32),CONNECTIONPROPERTY('auth_scheme')) IN (N'NTLM',N'KERBEROS',N'NEGOTIATE'))
                THROW 51054, 'Isolation or application name mismatch.', 1;
            """ + sql
        warm = None if preflight else cli_run(runtime, folder, sql, inputs.WARMUPS, hard_end, "warmup")
        before = inspect_plans(lab, tag, resources=preflight)
        summary = cli_run(runtime, folder, sql, calls, hard_end, "measure")
        after = inspect_plans(lab, tag, resources=preflight)
        summary["warmup"] = warm
    store(folder / "boundaries.json", {"before": before, "after": after})
    summary["engine"] = validate_counts(before, after, calls, preflight=preflight)
    summary["boundary_probe_ms"] = [before["probe_ms"], after["probe_ms"]]
    store(folder / "summary.json", summary)
    return summary


def run(folder, runtime, report, budget_started):
    start = perf_counter() - (datetime.now(UTC) - budget_started).total_seconds()
    owner = (ROOT / ".dbpilot-stage5b3/owner-id.txt").read_text(encoding="utf-8").strip()
    tag = inputs.TAG + "-" + folder.name[-12:]
    report.update(started_utc=utc(), tag=tag, status="başladı", blocks=[], preflight={})
    report["before"] = prior_evidence()
    expected = report["before"]["source_data_sha256"]
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    with lab.exclusive() as master, ExitStack() as keeper:
        require_idle(master)
        report["server"] = list(rows(master, "SELECT CONVERT(nvarchar(64),SERVERPROPERTY('ProductVersion')), CONVERT(nvarchar(128),SERVERPROPERTY('Edition'))")[0])
        if not report["server"][1].startswith("Express Edition"):
            raise SafetyError("Yalnız SQL Server Express destekleniyor.")
        report["target_before_sha256"] = verified_snapshot(lab, owner, expected)
        report["autoclose_on"] = bool(rows(master, "SELECT is_auto_close_on FROM sys.databases WHERE name=?", TARGET.value)[0][0])
        try:
            connection = keeper.enter_context(lab.session(TARGET))
            require_owner(connection, TARGET, owner)
            context = rows(connection, """SELECT transaction_isolation_level, @@LOCK_TIMEOUT,
                CONVERT(nvarchar(32),CONNECTIONPROPERTY('auth_scheme')), @@SPID
                FROM sys.dm_exec_sessions WHERE session_id=@@SPID""")[0]
            if tuple(context[:2]) != (2, 5000) or context[2] not in ("NTLM", "KERBEROS", "NEGOTIATE"):
                raise SafetyError("Python bağlantı ayarları doğrulanamadı.")
            report["python_connection"] = list(context)
            idle_spid = context[3]
            for actor in "AB":
                require_idle(master, idle_spid)
                now = perf_counter()
                report["preflight"][actor] = do_arm(actor, folder / f"verify-{actor}", runtime, lab, owner,
                                                    tag, min(start + 440, now+35), min(start+449, now+45), calls=1)
                store(folder / "session.json", report)
            contexts = [item["engine"]["active_contexts"] for item in report["preflight"].values()]
            if len(contexts[0]) != 1 or contexts[0] != contexts[1]:
                raise SafetyError("Ön denetimde plan özeti veya SET seçenekleri eşleşmedi.")
            print("Canlı doğrulama geçti. Ön kayıtlı 6 blok sıraya alındı.", flush=True)
            for number, order in enumerate(inputs.ORDERS):
                start_min = (4, 11, 18)[number//2]
                end_min = (10, 17, 24)[number//2]
                sleep(max(0, start + start_min*60 - perf_counter()))
                if start + end_min*60 - perf_counter() < 150:
                    raise TimeoutError("Yeni blok için 150 saniyelik hazırlık payı kalmadı.")
                block = {"n": number+1, "order": order, "started_utc": utc(), "arms": []}
                report["blocks"].append(block)
                for index, actor in enumerate(order, 1):
                    require_idle(master, idle_spid)
                    now = perf_counter()
                    if start + end_min*60 - now < 60:
                        raise TimeoutError("Yeni kol için 60 saniyelik hazırlık payı kalmadı.")
                    cutoff = min(now + 45, start + end_min*60 - 20)
                    summary = do_arm(actor, folder / f"block-{number+1:02d}-{index}-{actor}", runtime, lab,
                                     owner, tag, cutoff, start+end_min*60+15)
                    if summary["engine"]["active_contexts"] != contexts[0]:
                        raise SafetyError("Ölçümün plan ve SET özeti ön denetimden farklı.")
                    block["arms"].append({"actor": actor, **summary})
                    store(folder / "session.json", report)
                block["finished_utc"] = utc()
                print(f"Blok {number+1}/6 tamamlandı.", flush=True)
        finally:
            keeper.close()
            report["remaining_target_sessions"] = restore_sessions(master, TARGET)
            if not report["remaining_target_sessions"] and not monitor_sessions(master):
                report["target_after_sha256"] = verified_snapshot(lab, owner, expected)
            report["active_collectors_at_end"] = monitor_sessions(master)
    report["elapsed_s"] = perf_counter() - start
    if report["remaining_target_sessions"] or report["active_collectors_at_end"] or report["elapsed_s"] >= 1800:
        raise SafetyError("Bitiş oturum denetimi veya süre sınırı sağlanmadı.")


def main():
    args = ArgumentParser(description=__doc__)
    args.add_argument("--execute", action="store_true", required=True)
    args.add_argument("--budget-started-utc", type=datetime.fromisoformat)
    parsed = args.parse_args()
    budget_started = parsed.budget_started_utc or datetime.now(UTC)
    if not timedelta(0) <= datetime.now(UTC) - budget_started < timedelta(minutes=7, seconds=15):
        args.error("Başlangıç UTC zamanıyla ilk blok için yeterli bütçe kalmadı.")
    os.environ["DOTNET_ROOT"] = str(DOTNET.parent)
    os.environ["DOTNET_GENERATE_ASPNET_CERTIFICATE"] = "false"
    os.environ["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
    parent = ROOT / ".dbpilot-validation/sqlstress-diagnostic"
    folder = parent / f"run-{uuid4().hex}"
    runtime = parent / f"runtime-{folder.name[4:]}"
    folder.mkdir(parents=True)
    shutil.copytree(PACKAGE / "tools/net10.0/any", runtime)
    (runtime / "querysettings.sql").write_text(inputs.SESSION_SETTINGS, encoding="utf-8")
    tools = {"package_sha256": file_hash(PACKAGE / "sqlstresscmd.0.9.23.nupkg"),
             "settings_sha256": file_hash(runtime / "querysettings.sql"), "python": os.sys.version,
             "pyodbc": pyodbc.version}
    for source in (Path(__file__), Path(inputs.__file__), ROOT / "STAGE_5B_SQLQUERYSTRESS_DIAGNOSTIC.md"):
        shutil.copy2(source, folder / source.name)
    store(folder / "preregistration.json", {"orders": inputs.ORDERS, "calls": inputs.CALLS, "warmups": inputs.WARMUPS,
                                           "total_budget_s": 1800, "training_eligible": False, "tools": tools})
    report = {"tools": tools, "budget_started_utc": budget_started.isoformat()}
    print(folder, flush=True)
    try:
        run(folder, runtime, report, budget_started)
        report["status"] = "tamamlandı"
    except Exception as error:
        report.update(status="eksik", failure=f"{type(error).__name__}: {error}")
        print(report["failure"], flush=True)
    finally:
        report["finished_utc"] = utc()
        try:
            report["after"] = prior_evidence()
        finally:
            store(folder / "session.json", report)
            publish_hashes(folder)
    return report["status"] != "tamamlandı"


if __name__ == "__main__":
    raise SystemExit(main())
