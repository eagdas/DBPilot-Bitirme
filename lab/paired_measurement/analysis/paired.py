"""Summarize completed diagnostic blocks without opening a SQL connection."""

from collections import Counter
from hashlib import sha256
import json
from math import exp, log
from pathlib import Path
from statistics import mean, median, stdev
import sys


def read(path):
    return json.loads(path.read_bytes())


def distribution(values):
    center = mean(values)
    return {"n": len(values), "mean": center, "median": median(values), "min": min(values), "max": max(values),
            "cv_pct": 100*stdev(values)/center if len(values) > 1 and center else None}


def quantities(arms):
    metrics = {"engine_ms": [x["xe"]["duration_us"]["mean"]/1000 for x in arms],
               "cpu_ms": [x["xe"]["cpu_us"]["mean"]/1000 for x in arms],
               "logical_per_call": [x["xe"]["logical_reads"]/x["calls"] for x in arms],
               "client_ms": [x["client_ms"]["mean"] for x in arms],
               "client_p95_ms": [x["client_ms"]["p95"] for x in arms],
               "engine_p95_ms": [x["xe"]["duration_us"]["p95"]/1000 for x in arms],
               "per_call_other_ms": [x["client_ms"]["mean"]-x["xe"]["duration_us"]["mean"]/1000 for x in arms]}
    for key in ("open_ms", "setup_ms", "warmup_ms", "close_ms", "file_write_ms", "process_ms", "wall_ms"):
        metrics[key] = [x[key] for x in arms]
    return metrics


def summarize(blocks, arm_count):
    valid = [block for block in blocks if len(block) == arm_count]
    by_actor = {actor:[quantities([x for x in block if x["actor"] == actor and x["xe_on"]])
                       for block in valid] for actor in "AB"}
    summary = {"valid_blocks":len(valid), "actors":{}, "B_vs_A_pct":{}}
    if not valid:
        return summary
    for actor, grouped in by_actor.items():
        mean_by_block = {key:[mean(metrics[key]) for metrics in grouped] for key in grouped[0]}
        summary["actors"][actor] = {"by_block":mean_by_block,
            "distribution":{key:distribution(values) for key,values in mean_by_block.items()}}
    for key in ("engine_ms", "cpu_ms", "logical_per_call", "client_ms", "client_p95_ms"):
        a = summary["actors"]["A"]["by_block"][key]
        b = summary["actors"]["B"]["by_block"][key]
        if min(a) > 0 and min(b) > 0:
            summary["B_vs_A_pct"][key] = 100*(exp(mean(log(v/u) for u,v in zip(a,b,strict=True)))-1)
    return summary


def main(folder):
    manifest = read(folder/"sha256.json")
    for name, checksum in manifest.items():
        if sha256((folder/name).read_bytes()).hexdigest() != checksum:
            raise ValueError(f"Manifest mismatch: {name}")
    report = read(folder/"session.json")
    decoded = [read(path) for path in folder.rglob("decoded.json")]
    fields = Counter((row["app"],row["event"]) for group in decoded for row in group)
    counters = [read(path)["losses"] for path in folder.rglob("xe-counters.json")]
    engine = {actor:{"cpu_us":Counter(),"physical_reads":0,"logical_reads":0,"events":0} for actor in "AB"}
    for path in folder.glob("b*/decoded.json"):
        actor = path.parent.name.split("-")[1]
        for row in read(path):
            engine[actor]["events"] += 1
            engine[actor]["cpu_us"][row["cpu_time"]] += 1
            engine[actor]["physical_reads"] += row["physical_reads"]
            engine[actor]["logical_reads"] += row["logical_reads"]
    return {"manifest_files":len(manifest), "status":report["status"], "outcome":report.get("outcome"),
            "elapsed_s":report["elapsed_s"], "gates":report.get("gates"), "cleanup":report["cleanup"],
            "epochs":len(counters), "nonzero_xe_counters":sum(1 for row in counters if not row or any(row.values())),
            "duplicate_event_sequence":sum(len(group)-len({x["sequence"] for x in group}) for group in decoded),
            "engine_event_counts":{f"{app}/{event}":count for (app,event),count in fields.items()},
            "calibration_events":engine, "calibration":summarize(report["blocks"],6),
            "comparison":summarize(report["comparison"],4)}


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]).resolve()), indent=2))
