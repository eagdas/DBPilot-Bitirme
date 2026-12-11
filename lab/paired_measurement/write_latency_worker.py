"""Measure guarded pure writes with an optional in-batch SQL phase clock."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import re
import sys
from time import perf_counter_ns, sleep
from uuid import UUID

import mixed_protocol as mixed
import python_worker as base


KINDS = ("ekleme", "guncelleme")
MODES = ("reference", "xe", "timed", "detailed", "log-sample")
XE_MODES = ("xe", "detailed")
TIMED_MODES = ("timed", "detailed", "log-sample")
WARMUPS = 48
PILOT_CALLS = 32
CALLS = 256
LOG_SAMPLES = 8
FIELDS = ("client", "execute", "drain", "begin", "dml_batch", "rollback", "pending_log_bytes")


def command(kind, mode, token, label, client, deadline, owner):
    if kind not in KINDS or mode not in MODES:
        raise ValueError("Invalid diagnostic write.")
    sql, args, expected = mixed.prepared(kind, token, label, client, base.DATABASE,
                                        deadline.replace(tzinfo=None), owner)
    if mode not in TIMED_MODES:
        return sql, args, expected

    log_probe = mode == "log-sample"
    markers = {
        "DECLARE @affected int;": (
            "DECLARE @affected int, @begin datetime2(7), @afterBegin datetime2(7), "
            "@beforeDml datetime2(7), @afterDml datetime2(7), "
            "@beforeRollback datetime2(7), @afterRollback datetime2(7), @logBytes bigint;"
        ),
        "\n        BEGIN TRANSACTION;": (
            "\n        SET @begin=SYSUTCDATETIME();\n        BEGIN TRANSACTION;"
            "\n        SET @afterBegin=SYSUTCDATETIME();\n        SET @beforeDml=SYSUTCDATETIME();"
        ),
        "\n        ROLLBACK TRANSACTION;": (
            "\n        SET @afterDml=SYSUTCDATETIME();" +
            ("\n        SELECT @logBytes=database_transaction_log_bytes_used "
             "FROM sys.dm_tran_database_transactions WHERE database_id=DB_ID() "
             "AND transaction_id=CURRENT_TRANSACTION_ID();" if log_probe else "") +
            "\n        SET @beforeRollback=SYSUTCDATETIME();\n        ROLLBACK TRANSACTION;"
            "\n        SET @afterRollback=SYSUTCDATETIME();"
        ),
        "SELECT @affected, @@TRANCOUNT;": (
            "SELECT @affected, @@TRANCOUNT, "
            "DATEDIFF_BIG(nanosecond,@begin,@afterBegin), "
            "DATEDIFF_BIG(nanosecond,@beforeDml,@afterDml), "
            "DATEDIFF_BIG(nanosecond,@beforeRollback,@afterRollback)" +
            (", @logBytes" if log_probe else "") + ";"
        ),
    }
    for old, new in markers.items():
        if sql.count(old) != 1:
            raise ValueError("The guarded write template changed.")
        sql = sql.replace(old, new, 1)
    return sql, args, expected


def call(cursor, prepared, mode, deadline):
    if datetime.now(UTC) >= deadline:
        raise TimeoutError("The write arm deadline expired.")
    sql, args, expected = prepared
    start = perf_counter_ns()
    cursor.execute(sql, *args)
    executed = perf_counter_ns()
    rows = []
    while True:
        if cursor.description is not None:
            rows.extend(tuple(row) for row in cursor.fetchall())
        if not cursor.nextset():
            break
    finished = perf_counter_ns()
    columns = 6 if mode == "log-sample" else (5 if mode in TIMED_MODES else 2)
    if len(rows) != 1 or len(rows[0]) != columns or rows[0][:2] != expected:
        raise ValueError(f"Unexpected write result or rollback state: {rows!r}")
    measured = rows[0][2:]
    if any(type(value) is not int for value in measured):
        raise ValueError("Missing SQL timing or log-byte reading.")
    return (finished - start, executed - start, finished - executed, *measured,
            *(None,) * (len(FIELDS) - 3 - len(measured)))


def run(path):
    request = json.loads(path.read_bytes())
    token, label, kind, mode, calls = (request[key] for key in ("token", "label", "kind", "mode", "calls"))
    deadline = datetime.fromisoformat(request["deadlineUtc"])
    now = datetime.now(UTC)
    if (not re.fullmatch(r"[0-9a-f]{32}", token) or not re.fullmatch(r"p[0-9]{2}c[1-4]", label)
            or kind not in KINDS or mode not in MODES
            or calls not in ((LOG_SAMPLES,) if mode == "log-sample" else (PILOT_CALLS, CALLS))
            or deadline.utcoffset() != timedelta(0) or not now < deadline < now + timedelta(minutes=2)):
        raise ValueError("Invalid write request.")
    owner = f"DBPilotAutoClose/v1/DBPILOTLAB/{UUID(request['owner'])}/{base.DATABASE}"
    client = int(label[-1])
    prepared = command(kind, mode, token, label, client, deadline, owner)
    warm_mode = "reference" if mode == "log-sample" else mode
    warm = command(kind, warm_mode, token, label, client, deadline, owner)
    base.pyodbc.pooling = False
    connection_string = base.CONNECTION.replace("APP=DBPilot-Paired-Python", f"APP={mixed.APP}")
    result = {"label": label, "kind": kind, "mode": mode, "completed": 0, "failure": None}
    samples = [None] * calls
    connection = None
    try:
        opening = perf_counter_ns()
        connection = base.pyodbc.connect(connection_string, timeout=8, autocommit=True)
        result["openNs"] = perf_counter_ns() - opening
        connection.timeout = 12
        with closing(connection.cursor()) as cursor:
            cursor.execute(base.resource("session.sql"))
            while cursor.nextset():
                pass
            result["identity"] = base.validate(cursor, owner)
            warming = perf_counter_ns()
            for _ in range(WARMUPS):
                call(cursor, warm, warm_mode, deadline)
            result["warmupNs"] = perf_counter_ns() - warming
            base.emit("ready", {"processId": os.getpid(), "identity": result["identity"], "warmups": WARMUPS})
            signal = re.fullmatch(r"GO ([0-9]+)", sys.stdin.readline().strip())
            if not signal:
                raise RuntimeError("No coordinated start.")
            gate = result["gateNs"] = int(signal[1])
            wait = (gate - perf_counter_ns()) / 1e9
            if wait > 1:
                raise ValueError("Invalid monotonic start timestamp.")
            if wait > 0:
                sleep(wait)
            result["startNs"] = perf_counter_ns()
            for i in range(calls):
                samples[i] = call(cursor, prepared, mode, deadline)
                result["completed"] += 1
            result["endNs"] = perf_counter_ns()
            base.emit("measured", {key: result[key] for key in ("gateNs", "startNs", "endNs", "completed")})
            if sys.stdin.readline().strip() != "FINALIZE":
                raise RuntimeError("Measurement ended without the collective finish signal.")
    except Exception as error:
        result["failure"] = f"{type(error).__name__}: {error}"
    finally:
        if connection is not None:
            closing_ns = perf_counter_ns()
            connection.close()
            result["closeNs"] = perf_counter_ns() - closing_ns
    result["samples"] = samples[:result["completed"]]
    with (path.parent / "worker-result.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream)
    base.emit("done", {"failure": result["failure"], "completed": result["completed"]})
    return int(result["failure"] is not None)


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1]).resolve()))
