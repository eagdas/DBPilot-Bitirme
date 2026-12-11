"""Independent one-session worker for the paired Python/SqlClient diagnostic."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import re
import socket
import sys
from time import perf_counter_ns
from uuid import UUID

import pyodbc


SOURCE = Path(__file__).resolve().parent
DATABASE = "DBPilot_5B_AutoClose_Lab"
SERVER = r"lpc:.\DBPILOTLAB"
CONNECTION = (
    f"DRIVER={{ODBC Driver 17 for SQL Server}};SERVER={SERVER};DATABASE={DATABASE};"
    "Trusted_Connection=yes;Encrypt=no;TrustServerCertificate=yes;ConnectRetryCount=0;"
    "PacketSize=4096;MARS_Connection=No;APP=DBPilot-Paired-Python"
)


def emit(phase, data):
    print(json.dumps({"phase": phase, "data": data}, ensure_ascii=False), flush=True)


def resource(name):
    return (SOURCE / name).read_text(encoding="utf-8")


def validate(cursor, marker):
    cursor.execute(resource("identity.sql"))
    fields = tuple(column[0] for column in cursor.description)
    row = cursor.fetchone()
    if row is None or cursor.fetchone() is not None:
        raise ValueError("Diagnostic ownership was not uniquely found.")
    identity = dict(zip(fields, row, strict=True))
    if (identity["Machine"].casefold() != socket.gethostname().casefold()
            or identity["Instance"] != "DBPILOTLAB" or identity["MajorVersion"] != 16
            or not identity["Edition"].startswith("Express Edition") or identity["Target"] != DATABASE
            or identity["Transport"] != "Shared memory" or identity["AutoClose"]
            or identity["OwnerMarker"] != marker or identity["IsolationLevel"] != 2
            or identity["LockTimeoutMs"] != 5000 or identity["OpenTransactions"] or identity["PacketSize"] != 4096):
        raise ValueError("The connection does not match the owned diagnostic twin.")
    identity.pop("OwnerMarker")
    return identity


def call(cursor, sql, parameters, deadline, detailed):
    if datetime.now(UTC) >= deadline:
        raise TimeoutError("The diagnostic arm deadline expired.")
    started = perf_counter_ns()
    cursor.execute(sql, *parameters)
    executed = perf_counter_ns() if detailed else None
    result = []
    while True:
        if cursor.description is not None:
            if len(cursor.description) != 2:
                raise ValueError("The diagnostic statement returned an unexpected shape.")
            while (row := cursor.fetchone()) is not None:
                result.append(tuple(row))
        if not cursor.nextset():
            break
    finished = perf_counter_ns()
    if result != [(14, 21)]:
        raise ValueError("The diagnostic statement returned an unexpected result.")
    return {"clientMs": (finished-started)/1e6, "executeMs": (executed-started)/1e6 if detailed else None,
            "fetchMs": (finished-executed)/1e6 if detailed else None}


def main(path):
    request = json.loads(path.read_bytes())
    owner = str(UUID(request["owner"]))
    token, label, warmups, calls = (request[name] for name in ("token", "label", "warmup", "calls"))
    detailed = request["detailed"]
    deadline = datetime.fromisoformat(request["deadlineUtc"])
    now = datetime.now(UTC)
    if (not re.fullmatch(r"[0-9a-f]{32}", token) or not re.fullmatch(r"[A-Za-z0-9]{1,32}", label)
            or not 0 <= warmups <= 48 or not 1 <= calls <= 1200 or not isinstance(detailed, bool)
            or deadline.utcoffset() != timedelta(0) or not now < deadline <= now+timedelta(minutes=2)):
        raise ValueError("Invalid diagnostic request.")
    marker = f"DBPilotAutoClose/v1/DBPILOTLAB/{owner}/{DATABASE}"
    statement = " ".join(resource("siparis_okuma.sql").split())
    statement = f"SELECT /* DBPilotXE {token} {label} */ " + statement.removeprefix("SELECT ")
    params = {"pTarget": DATABASE, "pDeadline": deadline.replace(tzinfo=None), "pOwner": marker, "pStmt": statement,
              "pCustomer": 1372, "pFrom": datetime(2024, 1, 1).date(), "pTo": datetime(2025, 1, 1).date(),
              "pRegion": "NL"}
    pattern = r"@(p[A-Z][A-Za-z]+)\b"
    template = resource("measure.sql")
    ordered = tuple(params[name] for name in re.findall(pattern, template))
    sql = re.sub(pattern, "?", template)
    pyodbc.pooling = False
    process = {"openMs": 0, "setupMs": 0, "warmupMs": 0, "waitMs": 0, "measurementMs": 0, "closeMs": 0,
               "measurementStart": 0, "measurementEnd": 0, "identity": None, "failure": None}
    samples = [None]*calls
    completed = 0
    connection = None
    try:
        start = perf_counter_ns()
        connection = pyodbc.connect(CONNECTION, timeout=8, autocommit=True)
        process["openMs"] = (perf_counter_ns()-start)/1e6
        start = perf_counter_ns()
        connection.timeout = 20
        with closing(connection.cursor()) as cursor:
            cursor.execute(resource("session.sql"))
            while cursor.nextset():
                pass
            process["identity"] = validate(cursor, marker)
            process["setupMs"] = (perf_counter_ns()-start)/1e6
            start = perf_counter_ns()
            for _ in range(warmups):
                call(cursor, sql, ordered, deadline, False)
            process["warmupMs"] = (perf_counter_ns()-start)/1e6
            start = perf_counter_ns()
            emit("ready", {"processId": os.getpid(), **{key: process[key] for key in
                                                       ("openMs", "setupMs", "warmupMs", "identity")}})
            if sys.stdin.readline().strip() != "GO":
                raise RuntimeError("Measurement was not started by the supervisor.")
            process["waitMs"] = (perf_counter_ns()-start)/1e6
            process["measurementStart"] = perf_counter_ns()
            for i in range(calls):
                samples[i] = call(cursor, sql, ordered, deadline, detailed)
                completed += 1
            process["measurementEnd"] = perf_counter_ns()
            process["measurementMs"] = (process["measurementEnd"]-process["measurementStart"])/1e6
            emit("measured", {"completed": completed, "measurementMs": process["measurementMs"]})
    except Exception as error:
        process["failure"] = str(error)
        if process["measurementStart"] and not process["measurementEnd"]:
            process["measurementEnd"] = perf_counter_ns()
            process["measurementMs"] = (process["measurementEnd"]-process["measurementStart"])/1e6
    finally:
        if connection is not None:
            start = perf_counter_ns()
            connection.close()
            process["closeMs"] = (perf_counter_ns()-start)/1e6
    start = perf_counter_ns()
    with (path.parent/"worker-result.json").open("x", encoding="utf-8") as output:
        json.dump({**process, "completed": completed, "samples": samples[:completed]}, output)
    emit("done", {"completed": completed, "failure": process["failure"], "closeMs": process["closeMs"],
                  "fileWriteMs": (perf_counter_ns()-start)/1e6})
    return int(process["failure"] is not None)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-check"]:
        emit("self-check", {"pid": os.getpid(), "pyodbc": pyodbc.version})
    else:
        raise SystemExit(main(Path(sys.argv[1]).resolve()))
