"""Run one read-only worker at a shared monotonic start barrier."""

from contextlib import closing
from datetime import UTC, date, datetime, timedelta
import json
import os
from pathlib import Path
import re
import sys
from time import perf_counter_ns, sleep
from uuid import UUID

import python_worker as base


APP = "DBPilot-FourRead-Python"


def run(path):
    request = json.loads(path.read_bytes())
    token, label, calls, warmups = (request[k] for k in ("token", "label", "calls", "warmup"))
    deadline = datetime.fromisoformat(request["deadlineUtc"])
    now = datetime.now(UTC)
    if (not re.fullmatch(r"[0-9a-f]{32}",token) or not re.fullmatch(r"[A-Za-z0-9]{1,32}",label)
            or not 1 <= calls <= 1200 or warmups != 48 or deadline.utcoffset() != timedelta(0)
            or not now < deadline < now+timedelta(minutes=2)):
        raise ValueError("Invalid four-read request.")
    owner = f"DBPilotAutoClose/v1/DBPILOTLAB/{UUID(request['owner'])}/{base.DATABASE}"
    statement = " ".join(base.resource("siparis_okuma.sql").split())
    statement = f"SELECT /* DBPilotXE {token} {label} */ " + statement.removeprefix("SELECT ")
    params = {"pTarget":base.DATABASE,"pDeadline":deadline.replace(tzinfo=None),"pOwner":owner,"pStmt":statement,
              "pCustomer":1372,"pFrom":date(2024,1,1),"pTo":date(2025,1,1),"pRegion":"NL"}
    template = base.resource("measure.sql")
    pattern = r"@(p[A-Z][A-Za-z]+)\b"
    sql = re.sub(pattern,"?",template)
    values = tuple(params[name] for name in re.findall(pattern,template))
    base.pyodbc.pooling = False
    connection_string = base.CONNECTION.replace("APP=DBPilot-Paired-Python",f"APP={APP}")
    result = {"failure":None,"completed":0,"label":label,"expectedResult":[14,21],
              "startNs":None,"endNs":None,"gateNs":None,"closeMs":None,"samples":[]}
    samples = [None]*calls
    connection = None
    try:
        started = perf_counter_ns()
        connection = base.pyodbc.connect(connection_string,timeout=8,autocommit=True)
        result["openMs"] = (perf_counter_ns()-started)/1e6
        started = perf_counter_ns()
        connection.timeout = 20
        with closing(connection.cursor()) as cursor:
            cursor.execute(base.resource("session.sql"))
            while cursor.nextset():
                pass
            result["identity"] = base.validate(cursor,owner)
            result["setupMs"] = (perf_counter_ns()-started)/1e6
            started = perf_counter_ns()
            for _ in range(warmups):
                base.call(cursor,sql,values,deadline,False)
            result["warmupMs"] = (perf_counter_ns()-started)/1e6
            base.emit("ready",{"processId":os.getpid(),"identity":result["identity"],"warmups":warmups})
            command = re.fullmatch(r"GO ([0-9]+)",sys.stdin.readline().strip())
            if not command:
                raise RuntimeError("No coordinated start.")
            result["gateNs"] = int(command[1])
            wait = (result["gateNs"]-perf_counter_ns())/1e9
            if wait > 1:
                raise ValueError("Invalid monotonic start timestamp.")
            if wait > 0:
                sleep(wait)
            result["startNs"] = perf_counter_ns()
            for i in range(calls):
                samples[i] = base.call(cursor,sql,values,deadline,False)["clientMs"]
                result["completed"] += 1
            result["endNs"] = perf_counter_ns()
            base.emit("measured",{key:result[key] for key in ("startNs","endNs","gateNs","completed")})
            if sys.stdin.readline().strip() != "FINALIZE":
                raise RuntimeError("Measurement ended without the collective finish signal.")
    except Exception as error:
        result["failure"] = str(error)
        if result["startNs"] is not None and result["endNs"] is None:
            result["endNs"] = perf_counter_ns()
    finally:
        if connection is not None:
            started = perf_counter_ns()
            connection.close()
            result["closeMs"] = (perf_counter_ns()-started)/1e6
    result["samples"] = samples[:result["completed"]]
    started = perf_counter_ns()
    with (path.parent/"worker-result.json").open("x",encoding="utf-8") as stream:
        json.dump(result,stream)
    base.emit("done",{"failure":result["failure"],"completed":result["completed"],
                      "fileWriteMs":(perf_counter_ns()-started)/1e6})
    return int(result["failure"] is not None)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-check"]:
        base.emit("self-check",{"python":sys.version.split()[0],"pyodbc":base.pyodbc.version,"app":APP})
    else:
        raise SystemExit(run(Path(sys.argv[1]).resolve()))
