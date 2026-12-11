"""SQL Server'a bağlanmadan bağımsız tanı için girdi ve ön kayıt üretir."""

from argparse import ArgumentParser
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lab/twin_engine"))

from dbpilot_twin.profiles import LAB
from dbpilot_twin.safety import OWNER_PROPERTY, SERVER, Target, literal, owner_marker


TARGET = Target.RELIABILITY_LAB_B
TAG = "qstress-diag-v1"
CALLS = 1200
WARMUPS = 48
ORDERS = ("ABBA", "BAAB", "BAAB", "ABBA", "ABBA", "BAAB")
# SQL Server @@OPTIONS bits. Required ON: ANSI settings, ARITHABORT and XACT_ABORT.
# Required OFF: IMPLICIT_TRANSACTIONS, NOCOUNT and NUMERIC_ROUNDABORT.
REQUIRED_SET_ON = 20856
REQUIRED_SET_OFF = 8706
SESSION_SETTINGS = """SET LANGUAGE us_english;
SET IMPLICIT_TRANSACTIONS OFF;
SET NOCOUNT OFF;
SET XACT_ABORT ON;
SET LOCK_TIMEOUT 5000;
SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET NUMERIC_ROUNDABORT OFF;
SET STATISTICS IO OFF;
SET STATISTICS TIME OFF;
"""


def query(work, owner, deadline):
    marker = f"/* DBPilot5B {TAG} 0 {work.name} */"
    statement = " ".join(line.strip() for line in work.sql.splitlines() if line.strip())
    parameters = work.parameters
    activation_check = (
        f"IF SYSUTCDATETIME() >= CONVERT(datetime2(0), '{deadline:%Y-%m-%dT%H:%M:%S}', 126)"
        if deadline else "IF 1 = 1"
    )
    return f"""{activation_check}
    THROW 51053, 'Diagnostic deadline expired or disabled.', 1;
IF DB_NAME() <> {literal(TARGET.value)}
    OR ISNULL(CONVERT(nvarchar(128), SERVERPROPERTY('InstanceName')), N'') <> N'DBPILOTLAB'
    OR CONVERT(int, SERVERPROPERTY('ProductMajorVersion')) <> 16
    OR ISNULL(CONVERT(nvarchar(32), CONNECTIONPROPERTY('net_transport')), N'') <> N'Shared memory'
    OR NOT EXISTS (SELECT 1 FROM sys.extended_properties WHERE class = 0
        AND name = {literal(OWNER_PROPERTY)} AND CONVERT(nvarchar(256), value) = {literal(owner_marker(owner, TARGET))})
    THROW 51051, 'Diagnostic scope or ownership does not match.', 1;
{SESSION_SETTINGS}
IF (@@OPTIONS & {REQUIRED_SET_ON}) <> {REQUIRED_SET_ON} OR (@@OPTIONS & {REQUIRED_SET_OFF}) <> 0
    OR @@LOCK_TIMEOUT <> 5000 OR @@LANGUAGE <> N'us_english' OR @@TRANCOUNT <> 0
    THROW 51054, 'Diagnostic session settings do not match.', 1;
DECLARE @pFrom date = '{parameters['fromDate']:%Y%m%d}', @pTo date = '{parameters['toDate']:%Y%m%d}';
EXEC sys.sp_executesql {literal(marker + ' ' + statement)},
    {literal(work.definitions)}, @customer = {parameters['customer']},
    @fromDate = @pFrom, @toDate = @pTo, @region = {literal(parameters['region'])};
"""


def settings(sql, calls):
    return {
        "CollectIoStats": False, "CollectTimeStats": False,
        "CommandTimeout": 20, "ConnectionTimeout": 8, "DelayBetweenQueries": 0,
        "EnableConnectionPooling": True, "ForceDataRetrieval": True, "KillQueriesOnCancel": False,
        "MainDbConnectionInfo": {
            "ApplicationIntent": 0, "ConnectTimeout": 8, "Database": TARGET.value,
            "EnablePooling": True, "IntegratedAuth": True, "MaxPoolSize": 1, "Server": SERVER,
            "EncryptOption": "Optional", "TrustServerCertificate": True,
            "AdditionalParameters": "Application Name=DBPilot-SqlStress-Diagnostic;ConnectRetryCount=0",
        },
        "MainQuery": sql, "NumIterations": calls, "NumThreads": 1,
        "ParamDbConnectionInfo": {}, "ParamMappings": [], "ParamQuery": "", "ShareDbSettings": True,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--deadline-utc", help="Elle başlatılacak tanının UTC bitiş saati. Örnek 2026-12-11T17:25:00Z")
    args = parser.parse_args()
    try:
        deadline = datetime.fromisoformat(args.deadline_utc).replace(microsecond=0) if args.deadline_utc else None
    except ValueError:
        parser.error("Bitiş saati ISO 8601 biçiminde olmalıdır.")
    now = datetime.now(UTC)
    if deadline is not None and (deadline.utcoffset() != timedelta(0) or not now < deadline <= now + timedelta(minutes=30)):
        parser.error("Bitiş saati UTC olmalı ve gelecek 30 dakika içinde kalmalıdır.")

    owner = (ROOT / ".dbpilot-stage5b3/owner-id.txt").read_text(encoding="utf-8").strip()
    work = LAB.workloads[0]
    if (work.name, work.kind, work.expected, dict(work.parameters)) != (
        "siparis_okuma", "okuma", (14, 21),
        {"customer": 1372, "fromDate": date(2024, 1, 1), "toDate": date(2025, 1, 1), "region": "NL"},
    ):
        raise ValueError("5B.5 sorgu ve parametre sözleşmesi eşleşmedi.")

    folder = ROOT / ".dbpilot-validation/sqlstress-diagnostic" / f"prepared-{uuid4().hex}"
    folder.mkdir(parents=True)
    sql = query(work, owner, deadline)
    plan = {
        "protocol": TAG, "generated_utc": now, "deadline_utc": deadline,
        "state": "prepared" if deadline else "offline_only",
        "endpoint": SERVER, "target": TARGET.value, "training_eligible": False,
        "blocks": ORDERS, "actors": {"A": "Python/ODBC 17", "B": "sqlstresscmd 0.9.23/SqlClient 6.1.5"},
        "calls_per_measured_arm": CALLS, "warmup_calls": WARMUPS, "clients": 1,
        "parameters": dict(work.parameters), "expected": work.expected,
        "equivalence_band_pct": 5, "overhead_target_pct": 5, "wall_clock_cap_s": 1800,
    }
    for name, data in (("preregistration.json", plan), ("verify.json", settings(sql, 1)),
                       ("warmup.json", settings(sql, WARMUPS)), ("measure.json", settings(sql, CALLS))):
        (folder / name).write_text(json.dumps(data, default=str, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "querysettings.sql").write_text(SESSION_SETTINGS, encoding="utf-8")
    hashes = {path.name: sha256(path.read_bytes()).hexdigest() for path in sorted(folder.iterdir())}
    (folder / "sha256.json").write_text(json.dumps(hashes, indent=2) + "\n", encoding="utf-8")
    print(folder)


if __name__ == "__main__":
    main()
