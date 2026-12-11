"""Yalnız sahipliği doğrulanmış DBPilot ikizinde geçici XE doğrulaması."""

from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import exp, log
import ntpath
import os
from pathlib import Path
from random import Random
import shutil
from statistics import mean, median
from threading import Timer
from time import perf_counter, sleep
from types import SimpleNamespace
from uuid import uuid4
from xml.etree import ElementTree


spec = spec_from_file_location("autoclose_study", Path(__file__).with_name("Invoke-DBPilotAutoCloseStudy.py"))
study = module_from_spec(spec)
spec.loader.exec_module(study)

from dbpilot_twin import safety


ROOT = study.ROOT
DATABASE = study.DATABASE
APPS = {"A": "DBPilot-AutoClose-Python", "B": "DBPilot-SqlStress-Diagnostic"}
EVENTS = ("sql_statement_completed", "sp_statement_completed")
FIELDS = ("duration", "cpu_time", "logical_reads", "physical_reads", "writes", "row_count")
LOSS_FIELDS = ("dropped_event_count", "dropped_buffer_count", "largest_event_dropped_size", "blocked_event_fire_time")
WORK = study.WORK
NORMAL_SQL = " ".join(line.strip() for line in WORK.sql.splitlines() if line.strip())
PREVIOUS_RUN = ROOT / ".dbpilot-validation/sqlstress-autoclose/run-77aa59881e2444e3ae556e410cb0f309"
LIMIT = 1800
WARMUP = 48
CALLS = 1200
PAIRS = 6


def as_work(token, label):
    return replace(WORK, sql=NORMAL_SQL.replace("SELECT ", f"SELECT /* DBPilotXE {token} {label} */ ", 1))


def prepared_statement(work):
    return (work, study.GUARD + study.workload_batch(work), "")


def stress_statement(work, owner, cutoff, context):
    internal_tag = "xeguard"
    marker = study.compile_read(internal_tag)[2]
    original = study.literal(marker + " " + NORMAL_SQL)
    protected = study.stress_sql(owner, internal_tag, cutoff, context)
    if protected.count(original) != 1:
        raise study.SafetyError("SQLQueryStress iç ifade sözleşmesi değişti.")
    return protected.replace(original, study.literal(work.sql), 1)


def verify_catalog(master):
    row, = study.rows(master, """
        SELECT database_id,is_auto_close_on,state_desc,
            CONVERT(nvarchar(256),SERVERPROPERTY('ErrorLogFileName')),
            CONVERT(nvarchar(64),SERVERPROPERTY('Edition'))
        FROM sys.databases WHERE name=?
    """, DATABASE)
    if row[1] or row[2] != "ONLINE" or not row[4].startswith("Express Edition"):
        raise study.SafetyError("Hedef ikiz veya AUTO_CLOSE durumu eşleşmedi.")
    return row[0], ntpath.dirname(row[3])


def cleanup(master, name):
    identifier = study.identifier(name)
    stopped = []
    if study.rows(master, "SELECT 1 FROM sys.dm_xe_sessions WHERE name=?", name):
        study.execute(master, f"ALTER EVENT SESSION {identifier} ON SERVER STATE=STOP")
        stopped.append("stopped")
    if study.rows(master, "SELECT 1 FROM sys.server_event_sessions WHERE name=?", name):
        study.execute(master, f"DROP EVENT SESSION {identifier} ON SERVER")
        stopped.append("dropped")
    if (study.rows(master, "SELECT 1 FROM sys.dm_xe_sessions WHERE name=?", name)
            or study.rows(master, "SELECT 1 FROM sys.server_event_sessions WHERE name=?", name)):
        raise study.SafetyError("Koşuya ait XE oturumu hâlâ mevcut.")
    return {"removed": True, "actions": stopped}


def existing_sessions(master):
    return [list(row) for row in study.rows(master, """SELECT name,startup_state
        FROM sys.server_event_sessions ORDER BY name""")]


class Capture:
    def __init__(self, master, lab, token, directory, database_id, guard_at, archive):
        self.master = master
        self.lab = lab
        self.token = token
        self.directory = directory
        self.database_id = database_id
        self.name = "DBPilotXE_" + token
        self.identifier = study.identifier(self.name)
        self.guard_at = guard_at
        self.archive = archive
        self.epoch = 0
        self.deadman = None
        self.owned = False

    def create(self, folder):
        if any(self.name == item[0] for item in existing_sessions(self.master)):
            raise study.SafetyError("XE oturumu adı mevcut. Bu oturuma dokunulmadı.")
        predicate = (f"[sqlserver].[database_id]=({self.database_id}) AND "
                     f"([sqlserver].[client_app_name]={study.literal(APPS['A'])} OR "
                     f"[sqlserver].[client_app_name]={study.literal(APPS['B'])}) AND "
                     f"[sqlserver].[like_i_sql_unicode_string]([statement],N'SELECT /* DBPilotXE {self.token} %')")
        definitions = [f"ADD EVENT sqlserver.{event}(SET collect_statement=(1) "
                       "ACTION(package0.event_sequence,sqlserver.session_id,sqlserver.database_id,sqlserver.client_app_name) "
                       f"WHERE ({predicate}))" for event in EVENTS]
        self.prefix = study.lab_file(self.directory, f"{self.name}_001.xel")
        sql = (f"CREATE EVENT SESSION {self.identifier} ON SERVER " + ",\n".join(definitions) + "\n"
               + self.target(self.prefix) + "\nWITH (MAX_MEMORY=4 MB, EVENT_RETENTION_MODE=ALLOW_SINGLE_EVENT_LOSS, "
                 "MAX_DISPATCH_LATENCY=1 SECONDS, TRACK_CAUSALITY=OFF, STARTUP_STATE=OFF)")
        (folder/"session-definition.sql").write_text(sql + "\n", encoding="utf-8")
        self.owned = True
        study.execute(self.master, sql)
        self.deadman = Timer(max(0, self.guard_at-perf_counter()), self.expiry_cleanup)
        self.deadman.daemon = True
        self.deadman.start()

    def expiry_cleanup(self):
        marker = self.archive/"watchdog.json"
        try:
            with self.lab.session(safety.Target.MASTER) as master:
                result = cleanup(master, self.name)
        except Exception as error:
            result = {"removed": False, "error": str(error)}
        study.store(marker, result)

    @staticmethod
    def target(prefix):
        return f"ADD TARGET package0.event_file(SET filename={study.literal(prefix)},max_file_size=(16),max_rollover_files=(2))"

    def choose_event(self, event):
        other, = set(EVENTS) - {event}
        study.execute(self.master, f"ALTER EVENT SESSION {self.identifier} ON SERVER DROP EVENT sqlserver.{other}")

    def start(self):
        identity = verify_catalog(self.master)
        if identity != (self.database_id, self.directory) or perf_counter() >= self.guard_at:
            raise study.SafetyError("XE başlatma kapsamı veya süre koşulu değişti.")
        self.epoch += 1
        if self.epoch > 1:
            self.prefix = study.lab_file(self.directory, f"{self.name}_{self.epoch:03d}.xel")
            study.execute(self.master, f"ALTER EVENT SESSION {self.identifier} ON SERVER DROP TARGET package0.event_file")
            study.execute(self.master, f"ALTER EVENT SESSION {self.identifier} ON SERVER {self.target(self.prefix)}")
        study.execute(self.master, f"ALTER EVENT SESSION {self.identifier} ON SERVER STATE=START")

    def finish(self, folder):
        fields = ",".join(LOSS_FIELDS)
        readings = study.rows(self.master, f"SELECT {fields} FROM sys.dm_xe_sessions WHERE name=?", self.name)
        study.execute(self.master, f"ALTER EVENT SESSION {self.identifier} ON SERVER STATE=STOP")
        losses = dict(zip(LOSS_FIELDS, readings[0], strict=True)) if len(readings) == 1 else None
        path = self.prefix.removesuffix(".xel") + "*.xel"
        study.store(folder/"xe-counters.json", {"epoch": self.epoch, "prefix": path, "losses": losses})
        records = study.rows(self.master, """
            SELECT object_name, file_name, file_offset, timestamp_utc, event_data
            FROM sys.fn_xe_file_target_read_file(?,NULL,NULL,NULL)
        """, path)
        raw = [list(row) for row in records]
        study.store(folder/"xe-raw.json", raw)
        if not losses or any(losses.values()):
            raise study.SafetyError("XE kayıp veya tampon sayacı geçerli değil.")
        if len({row[1] for row in records}) != 1:
            raise study.SafetyError("XE dosya sayısı veya dosya döndürme beklenenden farklı.")
        return self.parse(records)

    def parse(self, records):
        seen = set()
        decoded = []
        for event, file, offset, timestamp, xml in records:
            root = ElementTree.fromstring(xml)
            raw_actions = {act.attrib["name"]: act.findtext("value") for act in root.findall("action")}
            values = {item.attrib["name"]: item.findtext("value") for item in root.findall("data")}
            sequence = int(raw_actions["event_sequence"])
            if sequence in seen or int(raw_actions["database_id"]) != self.database_id:
                raise study.SafetyError("Mükerrer XE sırası veya izin dışı veri tabanı olayı.")
            if raw_actions["client_app_name"] not in APPS.values() or event not in EVENTS:
                raise study.SafetyError("İzin dışı istemci veya XE olayı.")
            prefix = f"SELECT /* DBPilotXE {self.token} "
            statement = " ".join(values["statement"].strip().split()).removesuffix(";")
            if not statement.startswith(prefix):
                raise study.SafetyError("Yakalanan ifade koşunun iç SELECT ifadesi değil.")
            label, separator, rest = statement[len(prefix):].partition(" */ ")
            if not separator or statement != as_work(self.token, label).sql.removesuffix(";"):
                raise study.SafetyError("Yakalanan iç sorgu şablonu farklı.")
            seen.add(sequence)
            stats = {key: int(values[key]) for key in FIELDS}
            if any(value < 0 for value in stats.values()):
                raise study.SafetyError("XE alanındaki ölçüm değeri geçersiz.")
            decoded.append({"event": event, "label": label, "app": raw_actions["client_app_name"], "sequence": sequence,
                "session_id": int(raw_actions["session_id"]), "file": file, "offset": offset,
                "utc": timestamp, "xml_sha256": sha256(xml.encode("utf-8")).hexdigest(), **stats})
        return decoded

    def remove(self):
        try:
            return cleanup(self.master, self.name) if self.owned else {"removed": False, "untouched": True}
        finally:
            if self.deadman:
                self.deadman.cancel()


def negative_app(owner, work):
    settings = (f"DRIVER={{{safety.DRIVER}}};SERVER={safety.SERVER};DATABASE={DATABASE};"
                "Trusted_Connection=yes;Encrypt=no;TrustServerCertificate=yes;APP=DBPilot-XE-Negative")
    with closing(study.pyodbc.connect(settings, autocommit=True, timeout=8)) as conn:
        conn.timeout = 20
        row, = study.rows(conn, """SELECT CONVERT(nvarchar(128),SERVERPROPERTY('MachineName')),
            CONVERT(nvarchar(128),SERVERPROPERTY('InstanceName')), DB_NAME(),
            CONVERT(nvarchar(32),CONNECTIONPROPERTY('net_transport')),
            CONVERT(int,SERVERPROPERTY('ProductMajorVersion'))""")
        safety.validate_identity(row, SimpleNamespace(value=DATABASE))
        study.execute(conn, study.SETTINGS)
        study.python_call(conn, prepared_statement(work), owner, "reference")


def discovery(capture, runtime, folder, owner, context, max_end):
    folder.mkdir()
    expected = {(f"{actor}{index:02d}", APPS[actor]): 1 for actor in "AB" for index in range(1,7)}
    capture.start()
    for (label, app) in expected:
        work = as_work(capture.token, label)
        if app == APPS["A"]:
            with study.isolated_connection(owner) as conn:
                study.python_call(conn, prepared_statement(work), owner, "reference")
            study.wait_for_own_disconnect(capture.master, {os.getpid()})
        else:
            result = study.stress_run(folder, runtime, stress_statement(work, owner, max_end-20, context), 1, label, max_end)
            study.wait_for_own_disconnect(capture.master, {result["pid"]})
    with study.isolated_connection(owner) as conn:
        study.python_call(conn, prepared_statement(WORK), owner, "reference")
    negative_app(owner, as_work(capture.token, "wrongapp"))
    records = capture.finish(folder)
    study.store(folder/"decoded.json", records)
    counts = {event: Counter((record["label"], record["app"]) for record in records if record["event"] == event)
              for event in EVENTS}
    if any(key not in expected for group in counts.values() for key in group):
        raise study.SafetyError("Negatif kontrol XE filtresinden geçti.")
    selected = [event for event, group in counts.items() if group == expected]
    if not selected:
        raise study.SafetyError("İki istemcide de bire bir çalışan ortak XE olayı bulunamadı.")
    result = {"expected": len(expected), "observed": {event: sum(group.values()) for event, group in counts.items()},
              "eligible_events": selected, "selected": selected[0], "negative_controls": 2}
    study.store(folder/"cardinality.json", result)
    capture.choose_event(result["selected"])
    return result


def xe_result(capture, folder, actor, label, calls):
    result = capture.finish(folder)
    study.store(folder/"decoded.json", result)
    if len(result) != calls or any(record["app"] != APPS[actor] or record["label"] != label for record in result):
        raise study.SafetyError(f"XE/istemci sayıları veya ölçüm kolu eşleşmedi. XE {len(result)}, istemci {calls}.")
    return {"count": len(result), "duration_us": study.latency([record["duration"] for record in result]),
            "cpu_us": study.latency([record["cpu_time"] for record in result]),
            **{key: sum(record[key] for record in result) for key in FIELDS[2:]}}


def arm(capture, runtime, folder, owner, actor, enabled, label, calls, context, cutoff):
    folder.mkdir()
    study.assert_idle(capture.master)
    if perf_counter()+12 >= cutoff:
        raise TimeoutError("Yeni kol için süre kalmadı.")
    work = as_work(capture.token, label)
    if actor == "A":
        compiled = prepared_statement(work)
        with study.isolated_connection(owner) as conn:
            if study.session_context(conn) != context:
                raise study.SafetyError("Python oturum koşulları değişti.")
            for _ in range(WARMUP):
                study.python_call(conn, compiled, owner, "reference")
            if enabled:
                capture.start()
            with (folder/"client-0.bin").open("xb", buffering=0) as stream:
                journal = study.PackedJournal(stream, calls)
                values = []
                try:
                    started = perf_counter()
                    for index in range(calls):
                        if perf_counter() >= cutoff:
                            raise TimeoutError("Python kolu süre sınırını aştı.")
                        step = study.python_call(conn, compiled, owner, "packed")
                        values.append(step["client_us"])
                        journal.append(index, 0, step)
                    elapsed = perf_counter() - started
                finally:
                    journal.flush()
        study.wait_for_own_disconnect(capture.master, {os.getpid()})
        summary = {"wall_s": elapsed, "client_ms": mean(values)/1000, "client_p95_ms": study.latency(values)["p95"]/1000}
    else:
        sql = stress_statement(work, owner, cutoff, context)
        warm = study.stress_run(folder, runtime, sql, WARMUP, "warmup", cutoff+15)
        study.wait_for_own_disconnect(capture.master, {warm["pid"]})
        if enabled:
            capture.start()
        result = study.stress_run(folder, runtime, sql, calls, "measure", cutoff+15)
        study.wait_for_own_disconnect(capture.master, {result["pid"]})
        summary = {"wall_s": result["process_wall_s"], "client_ms": result["client_mean_ms"]}
    summary.update(actor=actor, xe_on=enabled, calls=calls, warmup=WARMUP, label=label)
    study.store(folder/"client-summary.json", summary)
    if enabled:
        summary["xe"] = xe_result(capture, folder, actor, label, calls)
    study.store(folder/"result.json", summary)
    return summary


def overhead(blocks):
    report = {}
    for actor in "AB":
        pairs = [{row["xe_on"]: row["wall_s"] for row in block if row["actor"] == actor} for block in blocks]
        logs = [log(pair[True]/pair[False]) for pair in pairs]
        sample = Random(20261211)
        draws = sorted(exp(mean(sample.choices(logs,k=len(logs))))-1 for _ in range(10000))
        low, high = 100*draws[250], 100*draws[9749]
        report[actor] = {"pairs": len(logs), "effects_pct": [100*(exp(value)-1) for value in logs],
                         "effect_pct": 100*(exp(mean(logs))-1), "median_pct": 100*(exp(median(logs))-1),
                         "conditional_ci95_pct": [low,high], "pass": len(logs) == PAIRS and high <= 5}
    return report


def until(start, minute):
    sleep(max(0, start + minute*60 - perf_counter()))


def run(capture, runtime, folder, owner, report, start):
    study.assert_idle(capture.master)
    with study.isolated_connection(owner) as conn:
        context = study.session_context(conn)
        study.python_call(conn, prepared_statement(WORK), owner, "reference")
    study.wait_for_own_disconnect(capture.master, {os.getpid()})
    report["python_session"] = context
    until(start, 4)
    report["discovery"] = discovery(capture, runtime, folder/"discovery", owner, context, start+325)
    for actor in "AB":
        summary = arm(capture, runtime, folder/f"pilot-{actor}", owner, actor, True, f"pilot{actor}", 160,
                      context, min(start+440,perf_counter()+40))
        report["pilot"].append(summary)
        study.store(folder/"session.json", report)
    print("XE filtre denetimi ve iki 160 çağrılık ön koşu geçti.", flush=True)
    for i in range(PAIRS):
        until(start, 8+2*i)
        order = (("A", False), ("A", True), ("B", True), ("B", False)) if i % 2 == 0 else (
            ("B", False), ("B", True), ("A", True), ("A", False))
        if start+1320-perf_counter() < 80:
            raise TimeoutError("Yeni ek yük bloku için bütçe kalmadı.")
        arms = []
        report["calibration"].append(arms)
        for number, (actor, enabled) in enumerate(order, 1):
            result = arm(capture, runtime, folder/f"overhead-{i+1:02d}-{number}-{actor}-{int(enabled)}", owner,
                         actor, enabled, f"overhead{i+1}{actor}", CALLS, context, min(start+1300,perf_counter()+48))
            arms.append(result)
            study.store(folder/"session.json", report)
        print(f"XE ek yük bloku {i+1}/6 tamamlandı.", flush=True)
    report["overhead"] = overhead(report["calibration"])
    if not all(result["pass"] for result in report["overhead"].values()):
        report["outcome"] = "ek_yük_kapısı_geçilmedi"
        return
    until(start,22)
    for i, order in enumerate(("ABBA","BAAB"), 1):
        arms = []
        report["comparison"].append(arms)
        for j, actor in enumerate(order, 1):
            result = arm(capture, runtime, folder/f"comparison-{i}-{j}-{actor}", owner,
                         actor, True, f"comparison{i}{actor}", CALLS, context, min(start+1590,perf_counter()+48))
            arms.append(result)
            study.store(folder/"session.json", report)
        print(f"XE araç kıyas bloku {i}/2 tamamlandı.", flush=True)
    report["outcome"] = "iki_araç_karşılaştırıldı"


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", required=True)
    parser.add_argument("--budget-started-utc", type=datetime.fromisoformat)
    args = parser.parse_args()
    started = args.budget_started_utc or datetime.now(timezone.utc)
    elapsed = (datetime.now(timezone.utc)-started).total_seconds()
    if not 0 <= elapsed < 180:
        parser.error("İlk hazırlık aralığında geçerli UTC başlangıcı gerekli.")
    start = perf_counter()-elapsed
    if not NORMAL_SQL.startswith("SELECT COUNT_BIG(") or WORK.expected != (14, 21):
        raise study.SafetyError("İç okuma ifade sözleşmesi değişti.")
    parent = ROOT/".dbpilot-validation/sqlstress-xe"
    token = uuid4().hex
    folder = parent/f"run-{token}"
    folder.mkdir(parents=True)
    runtime = parent/f"runtime-{token}"
    shutil.copytree(study.previous.PACKAGE/"tools/net10.0/any", runtime)
    (runtime/"querysettings.sql").write_text(study.SETTINGS, encoding="utf-8")
    os.environ["DOTNET_ROOT"] = str(study.previous.DOTNET.parent)
    os.environ["DOTNET_GENERATE_ASPNET_CERTIFICATE"] = "false"
    os.environ["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
    for file in (Path(__file__), Path(study.__file__), ROOT/"STAGE_5B_XE_VALIDATION_PLAN.md"):
        shutil.copy2(file, folder/file.name)
    old = json.loads((PREVIOUS_RUN/"session.json").read_bytes())
    manifest = json.loads((PREVIOUS_RUN/"sha256.json").read_bytes())
    if any(study.previous.file_hash(PREVIOUS_RUN/name) != checksum for name, checksum in manifest.items()):
        raise study.SafetyError("Önceki AUTO_CLOSE arşivi doğrulanmadı.")
    owner = old["restore"]["owner"]
    study.store(folder/"preregistration.json", {"target": DATABASE, "budget_s": LIMIT, "warmup": WARMUP,
        "calls": CALLS, "calibration_blocks": PAIRS, "calibration_start_min": [8,10,12,14,16,18],
        "overhead_pct": 5, "equivalence_pct": 5, "comparison_orders": ["ABBA","BAAB"], "training_eligible": False})
    report = {"started_utc": study.previous.utc(), "budget_started_utc": started.isoformat(),
              "target": DATABASE, "status": "başladı", "pilot": [],
              "calibration": [], "comparison": [], "prior_before": study.previous.prior_evidence()}
    study.pyodbc.pooling = False
    print(folder, flush=True)
    lab = study.Lab(study.pyodbc.connect)
    capture = None
    try:
        with lab.exclusive() as master:
            inventory = study.inventory(master)
            sessions = existing_sessions(master)
            database_id, directory = verify_catalog(master)
            if shutil.disk_usage(ntpath.splitdrive(directory)[0]+"\\").free < 1024**3:
                raise study.SafetyError("XE dosyaları için yeterli alan yok.")
            if study.fingerprint(owner) != old["target_after"]:
                raise study.SafetyError("İkiz bütünlüğü AUTO_CLOSE arşiviyle eşleşmedi.")
            report["before"] = {"existing_sessions": sessions, "database_inventory": inventory, "dbid": database_id}
            capture = Capture(master, lab, token, directory, database_id, start+1650, folder)
            try:
                capture.create(folder)
                study.store(folder/"session.json", report)
                run(capture, runtime, folder, owner, report, start)
                report["status"] = "tamamlandı"
            finally:
                report["cleanup"] = capture.remove()
                report["existing_sessions_unchanged"] = existing_sessions(master) == sessions
                report["inventory_unchanged"] = study.inventory(master) == inventory
                report["remaining_target_sessions"] = study.active_sessions(master)
                if not report["remaining_target_sessions"]:
                    report["twin_unchanged"] = study.fingerprint(owner) == old["target_after"]
    except Exception as error:
        report.update(status="eksik", failure=f"{type(error).__name__}: {error}")
        print(report["failure"], flush=True)
    finally:
        if capture is not None and capture.owned and not report.get("cleanup",{}).get("removed"):
            with lab.session(safety.Target.MASTER) as master:
                report["cleanup"] = cleanup(master, capture.name)
        report["prior_after"] = study.previous.prior_evidence()
        report["elapsed_s"] = perf_counter()-start
        report["finished_utc"] = study.previous.utc()
        if report["elapsed_s"] >= LIMIT:
            report.update(status="eksik", failure="Ön kayıtlı duvar saati sınırı aşıldı.")
        study.store(folder/"session.json", report)
        study.publish_hashes(folder)
    return report["status"] != "tamamlandı"


if __name__ == "__main__":
    raise SystemExit(main())
