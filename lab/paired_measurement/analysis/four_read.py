"""Reconstruct the four-read arm counters and report block-level distributions."""

from collections import Counter
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
from statistics import mean, median, stdev
import sys


def read(path):
    return json.loads(path.read_bytes())


def check(condition, context):
    if not condition:
        raise ValueError(f"Archive invariant failed: {context}")


def distribution(values):
    avg = mean(values)
    return {"n":len(values),"mean":avg,"median":median(values),"min":min(values),"max":max(values),
            "cv_pct":100*stdev(values)/avg if len(values)>1 and avg else None}


def audit(folder, result):
    measured = read(folder/"measured.json")
    raw = [read(folder/f"client-{i}/worker-result.json") for i in range(1,5)]
    check(len(measured) == len(raw) == len(result["clients"]) == 4,folder.name)
    check(all(len(row["samples"]) == row["completed"] and row["failure"] is None
              and row["expectedResult"] == [14, 21] and all(v > 0 for v in row["samples"])
              and all(row[key] == signal[key] for key in ("gateNs","startNs","endNs","completed"))
              for row,signal in zip(raw,measured,strict=True)),folder.name)
    count = sum(row["completed"] for row in raw)
    gate, = set(row["gateNs"] for row in raw)
    elapsed = (max(row["endNs"] for row in raw)-gate)/1e9
    check(count == result["calls"] and isclose(elapsed,result["wall_s"]) and isclose(count/elapsed,result["throughput"]),folder.name)
    if not result["xe_on"]:
        check(not (folder/"decoded.json").exists(),folder.name)
        return []
    rows = read(folder/"decoded.json")
    expected = Counter({(row["label"],row["identity"]["SessionId"]):row["completed"] for row in raw})
    check(Counter((e["label"],e["session_id"]) for e in rows) == expected and len(rows) == count
          and len({e["sequence"] for e in rows}) == count and all(e["event"]=="sp_statement_completed" for e in rows)
          and not any(read(folder/"xe-counters.json")["losses"].values()),folder.name)
    return rows


def summarize(folder):
    manifest = read(folder/"sha256.json")
    for name,checksum in manifest.items():
        check(sha256((folder/name).read_bytes()).hexdigest() == checksum,name)
    report = read(folder/"session.json")
    rows = []
    if "pilot" in report:
        rows += audit(folder/"pilot",report["pilot"])
    complete = [block for block in report["blocks"] if len(block) == 3]
    metrics = {"on_throughput":[],"off_throughput":[],"engine_ms":[],"cpu_ms":[],"logical_per_call":[],"client_ms":[],"client_p95_ms":[]}
    clients = {i:{"client_ms":[],"engine_ms":[],"client_throughput":[],"client_p95_ms":[]} for i in range(1,5)}
    lags, overlap, calls = [], [], 0
    for i,block in enumerate(report["blocks"],1):
        for arm in block:
            rows += audit(folder/f"b{i:02d}-{arm['role']}",arm)
            calls += arm["calls"]
            lags.append(arm["max_start_lag_ms"])
            overlap.append(arm["common_overlap_pct"])
        if len(block) != 3:
            continue
        on = [arm for arm in block if arm["xe_on"]]
        off, = [arm for arm in block if not arm["xe_on"]]
        metrics["on_throughput"].append(mean(arm["throughput"] for arm in on))
        metrics["off_throughput"].append(off["throughput"])
        pair = [client for arm in on for client in arm["clients"]]
        metrics["engine_ms"].append(mean(c["xe"]["engine_ms"]["mean"] for c in pair))
        metrics["cpu_ms"].append(mean(c["xe"]["cpu_ms"]["mean"] for c in pair))
        metrics["logical_per_call"].append(mean(c["xe"]["logical_reads"]/c["calls"] for c in pair))
        metrics["client_ms"].append(mean(c["client_ms"]["mean"] for c in pair))
        metrics["client_p95_ms"].append(mean(c["client_ms"]["p95"] for c in pair))
        for serial in range(1,5):
            a,b = (arm["clients"][serial-1] for arm in on)
            clients[serial]["client_ms"].append(mean((a["client_ms"]["mean"],b["client_ms"]["mean"])))
            clients[serial]["engine_ms"].append(mean((a["xe"]["engine_ms"]["mean"],b["xe"]["engine_ms"]["mean"])))
            clients[serial]["client_throughput"].append(mean((a["client_throughput"],b["client_throughput"])))
            clients[serial]["client_p95_ms"].append(mean((a["client_ms"]["p95"],b["client_ms"]["p95"])))
    return {"manifest_files":len(manifest),"status":report["status"],"elapsed_s":report["elapsed_s"],
            "failure":report.get("failure"),"complete_blocks":len(complete),"gates":report.get("gates"),
            "main_calls":calls,"xe_calls_including_pilot":len(rows),"physical_reads":sum(e["physical_reads"] for e in rows),
            "writes":sum(e["writes"] for e in rows),"cpu_us_frequency":Counter(e["cpu_time"] for e in rows),
            "metrics":{k:distribution(v) for k,v in metrics.items() if v},
            "workers":{k:{m:distribution(v) for m,v in series.items() if v} for k,series in clients.items()},
            "start_lag_ms":distribution(lags) if lags else None, "overlap_pct":distribution(overlap) if overlap else None}


if __name__ == "__main__":
    print(json.dumps(summarize(Path(sys.argv[1]).resolve()),indent=2))
