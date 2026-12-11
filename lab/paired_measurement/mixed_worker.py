"""Run one persistent Python connection in a coordinated mixed workload."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import re
import sys
from time import perf_counter_ns, sleep
from uuid import UUID

import mixed_protocol as protocol
import python_worker as base


def call(cursor, command, deadline):
    if datetime.now(UTC) >= deadline:
        raise TimeoutError("The mixed arm deadline expired.")
    sql, arguments, expected = command
    started = perf_counter_ns()
    cursor.execute(sql, *arguments)
    result = []
    while True:
        if cursor.description is not None:
            if len(cursor.description) != 2:
                raise ValueError("The mixed statement returned an unexpected shape.")
            while (row := cursor.fetchone()) is not None:
                result.append(tuple(row))
        if not cursor.nextset():
            break
    finished = perf_counter_ns()
    if result != [expected]:
        raise ValueError(f"Unexpected result or rollback state: {result!r}")
    return (finished - started) / 1e6


def run(path):
    request = json.loads(path.read_bytes())
    token, label, warmups, calls = (request[k] for k in ("token", "label", "warmup", "calls"))
    deadline = datetime.fromisoformat(request["deadlineUtc"])
    now = datetime.now(UTC)
    if (not re.fullmatch(r"[0-9a-f]{32}", token) or not re.fullmatch(r"p[0-9]{2}c[1-4]", label)
            or warmups != protocol.WARMUPS or calls not in (protocol.PILOT_CALLS, protocol.CALLS)
            or deadline.utcoffset() != timedelta(0) or not now < deadline < now + timedelta(minutes=2)):
        raise ValueError("Invalid mixed request.")
    client = int(label[-1])
    owner = f"DBPilotAutoClose/v1/DBPILOTLAB/{UUID(request['owner'])}/{base.DATABASE}"
    commands = {kind: protocol.prepared(kind, token, label, client, base.DATABASE,
                                       deadline.replace(tzinfo=None), owner) for kind in protocol.KINDS}
    warm_schedule = protocol.schedule(client, warmups)
    measured_schedule = protocol.schedule(client, calls)
    samples = [None] * calls
    base.pyodbc.pooling = False
    connection_string = base.CONNECTION.replace("APP=DBPilot-Paired-Python", f"APP={protocol.APP}")
    result = {"failure": None, "completed": 0, "label": label, "startNs": None, "endNs": None,
              "gateNs": None, "closeMs": None}
    connection = None
    try:
        started = perf_counter_ns()
        connection = base.pyodbc.connect(connection_string, timeout=8, autocommit=True)
        result["openMs"] = (perf_counter_ns() - started) / 1e6
        started = perf_counter_ns()
        connection.timeout = 20
        with closing(connection.cursor()) as cursor:
            cursor.execute(base.resource("session.sql"))
            while cursor.nextset():
                pass
            result["identity"] = base.validate(cursor, owner)
            result["setupMs"] = (perf_counter_ns() - started) / 1e6
            started = perf_counter_ns()
            for kind in warm_schedule:
                call(cursor, commands[kind], deadline)
            result["warmupMs"] = (perf_counter_ns() - started) / 1e6
            base.emit("ready", {"processId": os.getpid(), "identity": result["identity"], "warmups": warmups})
            command = re.fullmatch(r"GO ([0-9]+)", sys.stdin.readline().strip())
            if command is None:
                raise RuntimeError("No coordinated start.")
            result["gateNs"] = int(command[1])
            wait = (result["gateNs"] - perf_counter_ns()) / 1e9
            if wait > 1:
                raise ValueError("Invalid monotonic start timestamp.")
            if wait > 0:
                sleep(wait)
            result["startNs"] = perf_counter_ns()
            for i, kind in enumerate(measured_schedule):
                samples[i] = call(cursor, commands[kind], deadline)
                result["completed"] += 1
            result["endNs"] = perf_counter_ns()
            base.emit("measured", {key: result[key] for key in ("startNs", "endNs", "gateNs", "completed")})
            if sys.stdin.readline().strip() != "FINALIZE":
                raise RuntimeError("Measurement ended without the collective finish signal.")
    except Exception as error:
        result["failure"] = f"{type(error).__name__}: {error}"
        if result["startNs"] is not None and result["endNs"] is None:
            result["endNs"] = perf_counter_ns()
    finally:
        if connection is not None:
            started = perf_counter_ns()
            connection.close()
            result["closeMs"] = (perf_counter_ns() - started) / 1e6
    result["samples"] = list(zip(measured_schedule[:result["completed"]],
                                 samples[:result["completed"]], strict=True))
    started = perf_counter_ns()
    with (path.parent / "worker-result.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream)
    base.emit("done", {"failure": result["failure"], "completed": result["completed"],
                       "fileWriteMs": (perf_counter_ns() - started) / 1e6})
    return int(result["failure"] is not None)


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1]).resolve()))
