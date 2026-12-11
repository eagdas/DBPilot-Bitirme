"""Yeni, tek kullanımlık ikizde AUTO_CLOSE ve istemci sayaçlarını araştırır."""

from argparse import ArgumentParser
from contextlib import closing, contextmanager
import csv
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import ntpath
import os
from pathlib import Path
import shutil
import subprocess
from time import perf_counter, perf_counter_ns, sleep
from types import SimpleNamespace
from uuid import uuid4


spec = spec_from_file_location("sqlstress_previous", Path(__file__).with_name("Invoke-DBPilotSqlStressDiagnostic.py"))
previous = module_from_spec(spec)
spec.loader.exec_module(previous)

import pyodbc
from dbpilot_twin.__main__ import monitor_sessions
from dbpilot_twin.benchmark import workload_batch
from dbpilot_twin.profiles.lab import LAB_TABLES
from dbpilot_twin.profiles.model import identifier
from dbpilot_twin.safety import DRIVER, OWNER_PROPERTY, SERVER, Lab, SafetyError, execute, lab_file, literal, rows, validate_identity
from dbpilot_twin.scenario import json_text, store
from dbpilot_twin.scientific.journal import PackedJournal, read_records
from dbpilot_twin.scientific.runner import GUARD, latency, measured_call
from dbpilot_twin.scientific.study import publish_hashes
from dbpilot_twin.session_guard import SessionGuard
from dbpilot_twin.twins import encode, named_rows


ROOT = previous.ROOT
INPUTS = previous.inputs
WORK = INPUTS.LAB.workloads[0]
DATABASE = "DBPilot_5B_AutoClose_Lab"
SETTINGS = INPUTS.SESSION_SETTINGS + "SET TRANSACTION ISOLATION LEVEL READ COMMITTED;"
CALLS = INPUTS.CALLS
WARMUPS = INPUTS.WARMUPS
TAG = "autoclose-study"
LIMIT_S = 1800


def inventory(master):
    return [list(row) for row in rows(master, """
        SELECT name,is_auto_close_on,state_desc FROM sys.databases
        WHERE name IN (N'DBPilot_Lab',N'AdventureWorks2022') OR name LIKE N'DBPilot[_]%'
        ORDER BY name
    """)]


def active_sessions(master):
    return [list(row) for row in rows(master, """
        SELECT s.session_id,s.program_name,s.host_process_id,c.connect_time,s.open_transaction_count
        FROM sys.dm_exec_sessions s LEFT JOIN sys.dm_exec_connections c ON c.session_id=s.session_id
        WHERE s.database_id=DB_ID(?) AND s.is_user_process=1
    """, DATABASE)]


def assert_idle(master):
    SessionGuard(master, DATABASE).idle("research-twin-idle")


def wait_for_own_disconnect(master, pids):
    deadline = perf_counter() + 3
    while True:
        sessions = active_sessions(master)
        if not sessions:
            assert_idle(master)
            return
        if (perf_counter() >= deadline or monitor_sessions(master) or any(
            row[1] not in ("DBPilot-AutoClose-Python", "DBPilot-SqlStress-Diagnostic")
            or row[2] not in pids or row[4] != 0 for row in sessions
        )):
            raise SafetyError(f"Araştırma ikizi oturumları normal kapanmadı: {sessions}")
        sleep(0.05)


def owner_value(owner):
    return f"DBPilotAutoClose/v1/DBPILOTLAB/{owner}/{DATABASE}"


@contextmanager
def isolated_connection(owner):
    connection_string = (f"DRIVER={{{DRIVER}}};SERVER={SERVER};DATABASE={DATABASE};"
                         "Trusted_Connection=yes;Encrypt=no;TrustServerCertificate=yes;APP=DBPilot-AutoClose-Python")
    with closing(pyodbc.connect(connection_string, autocommit=True, timeout=8)) as conn:
        conn.timeout = 20
        identity = rows(conn, """
            SELECT CONVERT(nvarchar(128),SERVERPROPERTY('MachineName')),
                CONVERT(nvarchar(128),SERVERPROPERTY('InstanceName')), DB_NAME(),
                CONVERT(nvarchar(32),CONNECTIONPROPERTY('net_transport')),
                CONVERT(int,SERVERPROPERTY('ProductMajorVersion'))
        """)[0]
        validate_identity(identity, SimpleNamespace(value=DATABASE))
        execute(conn, SETTINGS)
        if owner is not None:
            properties = rows(conn, "SELECT CONVERT(nvarchar(256),value) FROM sys.extended_properties WHERE class=0 AND name=?", OWNER_PROPERTY)
            if [tuple(row) for row in properties] != [(owner_value(owner),)]:
                raise SafetyError("Araştırma ikizinin sahiplik işareti eşleşmedi.")
        yield conn


def restore_new(master, owner):
    if rows(master, "SELECT name FROM sys.databases WHERE name=?", DATABASE):
        raise SafetyError("Araştırma ikizi adı mevcut. Üzerine yazılmadı.")
    pilot = json.loads((previous.PILOT / "session-01/session.json").read_bytes())
    path = pilot["setup"]["backup"]["file"]
    directory, data_dir, log_dir = rows(master, """
        SELECT CONVERT(nvarchar(4000),SERVERPROPERTY('InstanceDefaultBackupPath')),
            CONVERT(nvarchar(4000),SERVERPROPERTY('InstanceDefaultDataPath')),
            CONVERT(nvarchar(4000),SERVERPROPERTY('InstanceDefaultLogPath'))
    """)[0]
    trusted_path = lab_file(directory, ntpath.basename(path))
    if ntpath.normcase(path) != ntpath.normcase(trusted_path):
        raise SafetyError("Arşiv yedeği izin verilen laboratuvar klasöründe değil.")
    master.timeout = 45
    try:
        header = named_rows(master, f"RESTORE HEADERONLY FROM DISK={literal(path)}")
        if len(header) != 1 or any(header[0][key] != expected for key, expected in (
            ("databasename", "DBPilot_Lab"), ("backuptype", 1), ("iscopyonly", True), ("hasbackupchecksums", True),
        )):
            raise SafetyError("Yedek başlığı laboratuvar kaynak ve bütünlük koşuluna uymuyor.")
        execute(master, f"RESTORE VERIFYONLY FROM DISK={literal(path)} WITH CHECKSUM")
        files = named_rows(master, f"RESTORE FILELISTONLY FROM DISK={literal(path)}")
        files_by_type = {item["type"]: item for item in files}
        if len(files) != 2 or set(files_by_type) != {"D", "L"}:
            raise SafetyError("Yedek dosya düzeni beklenenden farklı.")
        stem = f"{DATABASE}_{owner[:12]}"
        locations = {"D": lab_file(data_dir, stem + ".mdf"), "L": lab_file(log_dir, stem + "_log.ldf")}
        required = {}
        for kind, file in locations.items():
            if rows(master, "SELECT 1 FROM sys.master_files WHERE physical_name=?", file) or rows(
                master, "SELECT file_exists FROM sys.dm_os_file_exists(?)", file
            )[0][0]:
                raise SafetyError("Geri yükleme hedef dosyası mevcut.")
            disk = ntpath.splitdrive(file)[0] + "\\"
            required[disk] = required.get(disk, 0) + int(files_by_type[kind]["size"])
        if any(shutil.disk_usage(disk).free <= size + 128*1024**2 for disk, size in required.items()):
            raise SafetyError("Yeni ikiz için diskte yeterli yer yok.")
        if int(files_by_type["D"]["size"]) >= 10*1024**3:
            raise SafetyError("Data dosyası Express boyut sınırına erişiyor.")
        assert_idle(master)
        moves = ", ".join(f"MOVE {literal(files_by_type[kind]['logicalname'])} TO {literal(file)}"
                          for kind, file in locations.items())
        execute(master, f"RESTORE DATABASE {identifier(DATABASE)} FROM DISK={literal(path)} WITH {moves}, CHECKSUM, RECOVERY")
    finally:
        master.timeout = 20
    with isolated_connection(None) as conn:
        execute(conn, "EXEC sys.sp_addextendedproperty @name=?, @value=?", OWNER_PROPERTY, owner_value(owner))
    return {"backup": ntpath.basename(path), "verified": True, "required_bytes": sum(required.values()),
            "logical_files": {kind: item["logicalname"] for kind, item in files_by_type.items()}, "owner": owner}


def fingerprint(owner):
    with isolated_connection(owner) as conn:
        metadata = rows(conn, """SELECT OBJECT_NAME(c.object_id), c.name, c.column_id, TYPE_NAME(c.user_type_id), c.max_length,
            c.precision, c.scale, c.is_nullable, c.is_identity
            FROM sys.columns c JOIN sys.tables t ON t.object_id=c.object_id ORDER BY t.name,c.column_id""")
        indexes = rows(conn, """SELECT t.name,i.name,i.type_desc,i.is_unique,i.filter_definition,ic.key_ordinal,ic.is_descending_key,c.name
            FROM sys.tables t JOIN sys.indexes i ON i.object_id=t.object_id
            LEFT JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id
            LEFT JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
            ORDER BY t.name,i.index_id,ic.index_column_id""")
        tables = {}
        for table, keys in LAB_TABLES.items():
            value = sha256()
            count = 0
            with closing(conn.cursor()) as cursor:
                cursor.execute(f"SELECT * FROM dbo.{identifier(table)} ORDER BY " + ",".join(map(identifier, keys)))
                while batch := cursor.fetchmany(2048):
                    for row in batch:
                        value.update(json.dumps(tuple(row), ensure_ascii=False, default=encode, separators=(",", ":")).encode("utf-8"))
                        value.update(b"\n")
                        count += 1
            tables[table] = [count, value.hexdigest()]
    summary = {"data": tables, "columns": [list(row) for row in metadata], "indexes": [list(row) for row in indexes]}
    return {"sha256": sha256(json_text(summary).encode("utf-8")).hexdigest(), "tables": tables}


def plans(master, tag):
    start = perf_counter()
    entries = rows(master, """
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
    """, DATABASE, f"/* DBPilot5B {tag} 0 {WORK.name} */")
    return {"plans": [tuple(row[:11]) for row in entries], "rows_and_options": [(*row[:5], row[11], row[12]) for row in entries],
            "probe_ms": (perf_counter() - start)*1000}


def compile_read(tag):
    marker = f"/* DBPilot5B {tag} 0 {WORK.name} */"
    return (WORK, GUARD + workload_batch(WORK, marker), marker)


def python_call(conn, compiled, owner, mode):
    return measured_call(conn, compiled, (DATABASE, OWNER_PROPERTY, owner_value(owner)), mode, "rollback", {})[1]


def ensure_warm(state, expected, context):
    found = state["rows_and_options"]
    if len(found) != 1 or found[0][5] != expected or tuple(found[0][index] for index in (3, 4, 6)) != context:
        raise SafetyError("Ölçüm başlamadan önce ısınma planı, parametre bağlamı veya sayaç doğrulanamadı.")


def session_context(conn):
    row = rows(conn, """SELECT @@OPTIONS, @@LOCK_TIMEOUT, @@LANGUAGE, s.transaction_isolation_level,
        CONVERT(nvarchar(32),CONNECTIONPROPERTY('net_transport')),
        CONVERT(nvarchar(32),CONNECTIONPROPERTY('auth_scheme')), @@TRANCOUNT
        FROM sys.dm_exec_sessions s WHERE s.session_id=@@SPID""")[0]
    if (tuple(row[1:5]) != (5000, "us_english", 2, "Shared memory") or row[6] != 0
            or row[5] not in ("NTLM", "KERBEROS", "NEGOTIATE")):
        raise SafetyError("Python oturum koşulları eşleşmedi.")
    return list(row)


def close_probe(master, owner, tag):
    compiled = compile_read(tag)
    with isolated_connection(owner) as conn:
        row = session_context(conn)
        python_call(conn, compiled, owner, "reference")
        before = plans(master, tag)
    sleep(2)
    after = plans(master, tag)
    return {"python_context": row, "before_close": before, "after_close": after,
            "sessions": active_sessions(master)}


def stress_sql(owner, tag, cutoff, context):
    expiry = datetime.now(UTC) + timedelta(seconds=cutoff - perf_counter())
    marker = compile_read(tag)[2]
    text = " ".join(line.strip() for line in WORK.sql.splitlines() if line.strip())
    return f"""
IF SYSUTCDATETIME() >= CONVERT(datetime2(0), '{expiry:%Y-%m-%dT%H:%M:%S}', 126)
    THROW 51053, 'Diagnostic deadline expired.', 1;
IF DB_NAME() <> {literal(DATABASE)} OR ISNULL(CONVERT(nvarchar(128), SERVERPROPERTY('InstanceName')),N'') <> N'DBPILOTLAB'
    OR CONVERT(int, SERVERPROPERTY('ProductMajorVersion')) <> 16
    OR ISNULL(CONVERT(nvarchar(32),CONNECTIONPROPERTY('net_transport')),N'') <> N'Shared memory'
    OR NOT EXISTS (SELECT 1 FROM sys.extended_properties WHERE class=0 AND name={literal(OWNER_PROPERTY)}
        AND CONVERT(nvarchar(256),value)={literal(owner_value(owner))})
    THROW 51051, 'Research twin mismatch.', 1;
{SETTINGS}
IF @@OPTIONS <> {context[0]} OR @@LOCK_TIMEOUT <> 5000 OR @@LANGUAGE <> N'us_english' OR @@TRANCOUNT <> 0
    OR ISNULL(CONVERT(nvarchar(32), CONNECTIONPROPERTY('auth_scheme')),N'') <> {literal(context[5])}
    THROW 51054, 'Research session mismatch.', 1;
DECLARE @pFrom date='20240101', @pTo date='20250101';
EXEC sys.sp_executesql {literal(marker + ' ' + text)}, {literal(WORK.definitions)},
    @customer=1372, @fromDate=@pFrom, @toDate=@pTo, @region=N'NL';
"""


def stress_run(folder, runtime, sql, calls, label, hard_end):
    cfg, result = folder / f"{label}.json", folder / f"{label}.csv"
    settings = INPUTS.settings(sql, calls)
    settings["MainDbConnectionInfo"]["Database"] = DATABASE
    store(cfg, settings)
    start = perf_counter()
    with (folder / f"{label}.log").open("xb") as log:
        process = subprocess.Popen([str(previous.DOTNET), str(runtime / "sqlstresscmd.dll"), "-s", str(cfg),
                                    "-t", "1", "-r", str(result)], cwd=runtime, stdout=log, stderr=log)
        try:
            rc = process.wait(timeout=max(0.1, hard_end - perf_counter()))
        except subprocess.TimeoutExpired as error:
            raise TimeoutError(f"SQLQueryStress PID {process.pid} normal kapatma süresini aştı.") from error
    if rc or not result.is_file():
        raise SafetyError("SQLQueryStress çıktı üretmedi.")
    with result.open(encoding="utf-8-sig", newline="") as stream:
        record, = csv.DictReader(stream)
    if int(record["CompletedIterations"]) != calls or int(record["Threads"]) != 1:
        raise SafetyError("SQLQueryStress çağrı veya istemci sayısı eşleşmedi.")
    return {"client_mean_ms": float(record["AvgClientSeconds"])*1000, "process_wall_s": perf_counter()-start,
            "cli_elapsed": record["ElapsedTime"], "calls": calls, "pid": process.pid}


def arm(master, runtime, folder, owner, actor, calls, tag, context, plan_context, cutoff, hard_end):
    folder.mkdir()
    data = {"actor": actor, "tag": tag, "started_utc": previous.utc(), "warmup_calls": WARMUPS}
    try:
        assert_idle(master)
        compiled = compile_read(tag)
        if actor == "A":
            with isolated_connection(owner) as conn:
                if session_context(conn) != context:
                    raise SafetyError("Python ölçüm oturumu ön denetimle eşleşmedi.")
                python_call(conn, compiled, owner, "reference")
                data["first_warm"] = plans(master, tag)
                ensure_warm(data["first_warm"], 1, plan_context)
                for _ in range(WARMUPS-1):
                    python_call(conn, compiled, owner, "reference")
                data["before"] = plans(master, tag)
                ensure_warm(data["before"], WARMUPS, plan_context)
                if data["before"]["plans"][0][:5] != data["first_warm"]["plans"][0][:5]:
                    raise SafetyError("Python ısınmasında plan kimliği değişti.")
                values = []
                with (folder / "client-0.bin").open("xb", buffering=0) as stream:
                    journal = PackedJournal(stream, calls)
                    try:
                        started = perf_counter()
                        for number in range(calls):
                            if perf_counter() >= cutoff:
                                raise TimeoutError("Python kolunun süre sınırı doldu.")
                            timing = python_call(conn, compiled, owner, "packed")
                            values.append(timing["client_us"])
                            journal.append(number, 0, timing)
                        measured_s = perf_counter() - started
                        data["after"] = plans(master, tag)
                    finally:
                        data["completed_client_calls"] = len(values)
                        journal.flush()
                summary = {f"client_{key}_ms": value/1000 for key, value in latency(values).items()
                           if key in ("mean", "median", "p95")}
                summary["measurement_wall_s"] = measured_s
        else:
            sql = stress_sql(owner, tag, cutoff, context)
            data["warmup"] = stress_run(folder, runtime, sql, WARMUPS, "warmup", hard_end)
            data["before"] = plans(master, tag)
            ensure_warm(data["before"], WARMUPS, plan_context)
            summary = stress_run(folder, runtime, sql, calls, "measure", hard_end)
            data["after"] = plans(master, tag)
        summary["engine"] = previous.validate_counts(data["before"], data["after"], calls)
        if summary["engine"]["active_contexts"] != [plan_context]:
            raise SafetyError("Ölçüm planı ve oturum seçenekleri ısınmayla eşleşmedi.")
        summary["boundary_probe_ms"] = [data["before"]["probe_ms"], data["after"]["probe_ms"]]
        data["verified_summary"] = {"actor": actor, **summary}
        wait_for_own_disconnect(master, {os.getpid()} if actor == "A" else {summary["pid"], data["warmup"]["pid"]})
        return data["verified_summary"]
    finally:
        data["finished_utc"] = previous.utc()
        store(folder / "boundaries.json", data)


def provision(master, report, owner, tag):
    report["inventory_before"] = inventory(master)
    report["restore"] = restore_new(master, owner)
    report["target_before"] = fingerprint(owner)
    archive = json.loads((previous.PILOT / "session-01/session.json").read_bytes())["setup"]["source_before"]["rows"]
    if report["target_before"]["tables"] != {table: [item["count"], item["sha256"]] for table, item in archive.items()}:
        raise SafetyError("Araştırma ikizi arşivdeki sentetik veri özetine uymuyor.")
    report["inherited_auto_close"] = next(row[1] for row in inventory(master) if row[0] == DATABASE)
    if report["inherited_auto_close"]:
        report["close_probe_on"] = close_probe(master, owner, tag+"-on")
    assert_idle(master)
    with isolated_connection(owner) as conn:
        execute(conn, f"ALTER DATABASE {identifier(DATABASE)} SET AUTO_CLOSE OFF")
    report["auto_close_off"] = not next(row[1] for row in inventory(master) if row[0] == DATABASE)
    if not report["auto_close_off"]:
        raise SafetyError("Yeni ikizde AUTO_CLOSE OFF doğrulanamadı.")


def run(master, runtime, folder, report, start, resume):
    assert_idle(master)
    report["server"] = list(rows(master, "SELECT CONVERT(nvarchar(64), SERVERPROPERTY('ProductVersion')), CONVERT(nvarchar(64), SERVERPROPERTY('Edition'))")[0])
    if "Express Edition" not in report["server"][1]:
        raise SafetyError("Bağlantı Express laboratuvarına ait değil.")
    owner = str(uuid4()) if not resume else report["restore"]["owner"]
    tag = f"{TAG}-{folder.name[-8:]}"
    if not resume:
        provision(master, report, owner, tag)
    elif (fingerprint(owner) != report["target_before"] or not any(
        row[0] == DATABASE and not row[1] and row[2] == "ONLINE" for row in inventory(master)
    )):
        raise SafetyError("Sürdürme öncesi sahipli ikiz veya AUTO_CLOSE durumu değişmiş.")
    try:
        if not resume:
            report["close_probe_off"] = close_probe(master, owner, tag+"-off")
        check = report["close_probe_off"]
        context = check["python_context"]
        result = check["before_close"]["rows_and_options"]
        if len(result) != 1 or result[0][5] != 1 or check["before_close"]["plans"] != check["after_close"]["plans"]:
            raise SafetyError("OFF durumunda tek çağrının SQL planı bağlantı kapanışından sonra doğrulanamadı.")
        plan_context = tuple(result[0][i] for i in (3, 4, 6))
        report["plan_context"] = plan_context
        if not resume:
            report["preflight"] = []
        for actor in ("B" if resume else "AB"):
            cutoff = min(start+210, perf_counter()+45)
            result = arm(master, runtime, folder/f"preflight-{actor}", owner, actor, 160,
                         f"{tag}-pre-{actor}", context, plan_context, cutoff, min(start+235, cutoff+20))
            report["preflight"].append(result)
            store(folder/"session.json", report)
        print("AUTO_CLOSE OFF ve iki aracın 48+160 çağrılık sayaç doğrulaması geçti.", flush=True)
        for number, order in enumerate(INPUTS.ORDERS, 1):
            start_min = (4, 11, 18)[(number-1)//2]
            end_min = (10, 17, 24)[(number-1)//2]
            sleep(max(0, start + 60*start_min - perf_counter()))
            if start + 60*end_min - perf_counter() < 150:
                raise TimeoutError("Yeni blok için ayrılan bütçe kalmadı.")
            block = {"n": number, "order": order, "started_utc": previous.utc(), "arms": []}
            report["blocks"].append(block)
            for index, actor in enumerate(order, 1):
                now = perf_counter()
                if start + end_min*60 - now < 60:
                    raise TimeoutError("Yeni kol için ayrılan bütçe kalmadı.")
                cutoff = min(now+48, start+60*end_min-20)
                result = arm(master, runtime, folder/f"block-{number:02d}-{index}-{actor}", owner, actor, CALLS,
                             f"{tag}-{number}-{index}-{actor}", context, plan_context, cutoff, cutoff+20)
                block["arms"].append(result)
                store(folder/"session.json", report)
            block["finished_utc"] = previous.utc()
            store(folder/"session.json", report)
            print(f"AUTO_CLOSE tanısı blok {number}/6 tamamlandı.", flush=True)
    finally:
        report["remaining_target_sessions"] = active_sessions(master)
        report["inventory_after"] = inventory(master)
        if not report["remaining_target_sessions"] and perf_counter() < start+1760:
            report["target_after"] = fingerprint(owner)
    if (report.get("target_after") != report["target_before"] or report["remaining_target_sessions"]
            or report["inventory_before"] != [row for row in report["inventory_after"] if row[0] != DATABASE]
            or perf_counter() >= start+LIMIT_S):
        raise SafetyError("Bitiş bütünlüğü, oturum veya süre denetimi başarısız.")


def validated_resume(folder):
    manifest = json.loads((folder/"sha256.json").read_bytes())
    if any(previous.file_hash(folder/name) != checksum for name, checksum in manifest.items()):
        raise SafetyError("İlk girişim arşivinin manifesti eşleşmedi.")
    old = json.loads((folder/"session.json").read_bytes())
    idle_failure = "SafetyError: İzleyici veya araştırma ikizinde başka bir oturum etkin."
    failure = old.get("failure") or ""
    idle_stopped = failure == idle_failure
    if failure.startswith(idle_failure + " {"):
        try:
            diagnostic = json.loads(failure[len(idle_failure) + 1:])
        except json.JSONDecodeError:
            diagnostic = {}
        idle_stopped = (isinstance(diagnostic, dict) and diagnostic.get("phase") == "research-twin-idle"
                        and diagnostic.get("target") == DATABASE and bool(diagnostic.get("sessions")))
    if (old.get("target") != DATABASE or not old.get("auto_close_off") or old["blocks"] or old["preflight"]
            or not idle_stopped
            or old["remaining_target_sessions"] or (folder/"preflight-B").exists()):
        raise SafetyError("Yalnız veri veya ölçüm tekrarı gerektirmeyen ön denetim sürdürülebilir.")
    evidence = folder/"preflight-A"
    state = json.loads((evidence/"boundaries.json").read_bytes())
    values = [timing["client_us"] for _, _, _, timing in read_records(evidence/"client-0.bin", [WORK])]
    if len(values) != 160:
        raise SafetyError("Isınma ön denetiminin ham Python çağrıları eksik.")
    plan_context = tuple(old["plan_context"])
    ensure_warm(state["first_warm"], 1, plan_context)
    ensure_warm(state["before"], WARMUPS, plan_context)
    validated = previous.validate_counts(state["before"], state["after"], 160)
    if validated["active_contexts"] != [plan_context]:
        raise SafetyError("Korunan ön denetimin plan bağlamı farklı.")
    report = {name: old[name] for name in ("restore", "target_before", "inventory_before", "inherited_auto_close",
                                          "close_probe_on", "close_probe_off", "auto_close_off", "budget_started_utc")}
    report["preflight"] = [{"actor": "A", "engine": validated, "client_mean_ms": latency(values)["mean"]/1000,
                           "recovered_from": folder.name}]
    report["resumed_from"] = folder.name
    report["resumption_reason"] = "Korunan Python ön denetimi doğrulandı. Boşta olmayan oturum kalmadı."
    return report


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", required=True)
    parser.add_argument("--resume-prerequisite", type=Path)
    args = parser.parse_args()
    if dict(WORK.parameters) != {"customer": 1372, "fromDate": date(2024, 1, 1), "toDate": date(2025, 1, 1), "region": "NL"}:
        raise SafetyError("Parametre sözleşmesi beklenenden farklı.")
    os.environ["DOTNET_ROOT"] = str(previous.DOTNET.parent)
    os.environ["DOTNET_GENERATE_ASPNET_CERTIFICATE"] = "false"
    os.environ["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
    parent = ROOT / ".dbpilot-validation/sqlstress-autoclose"
    initial = {}
    if args.resume_prerequisite:
        source = args.resume_prerequisite.resolve()
        if source.parent != parent.resolve() or not source.name.startswith("run-"):
            raise SafetyError("Sürdürme kaynağı bu tanının arşivinde değil.")
        initial = validated_resume(source)
    code = uuid4().hex
    folder = parent / f"run-{code}"
    folder.mkdir(parents=True)
    runtime = parent / f"runtime-{code}"
    shutil.copytree(previous.PACKAGE / "tools/net10.0/any", runtime)
    (runtime/"querysettings.sql").write_text(SETTINGS, encoding="utf-8")
    shutil.copy2(Path(__file__), folder/Path(__file__).name)
    store(folder/"preregistration.json", {"target": DATABASE, "total_budget_s": LIMIT_S, "preflight_calls": 160,
        "warmup_calls": WARMUPS, "measure_calls": CALLS, "orders": INPUTS.ORDERS, "time_bands_min": [[4,10],[11,17],[18,24]],
        "equivalence_bound_pct": 5, "overhead_limit_pct": 5, "training_eligible": False})
    report = {"target": DATABASE, "status": "başladı", "budget_started_utc": previous.utc(), "blocks": [], **initial}
    start = perf_counter() - (datetime.now(UTC)-datetime.fromisoformat(report["budget_started_utc"])).total_seconds()
    if perf_counter() >= start + 210:
        raise SafetyError("İlk zaman dilimi için ayrılan ön denetim bütçesi doldu.")
    print(folder, flush=True)
    pyodbc.pooling = False
    try:
        report["previous_evidence_before"] = previous.prior_evidence()
        with Lab(pyodbc.connect).exclusive() as master:
            run(master, runtime, folder, report, start, bool(initial))
        report["status"] = "tamamlandı"
    except Exception as error:
        report.update(status="eksik", failure=f"{type(error).__name__}: {error}")
        print(report["failure"], flush=True)
    finally:
        try:
            report["previous_evidence_after"] = previous.prior_evidence()
        finally:
            report["finished_utc"] = previous.utc()
            store(folder/"session.json", report)
            publish_hashes(folder)
    return report["status"] != "tamamlandı"


if __name__ == "__main__":
    raise SystemExit(main())
