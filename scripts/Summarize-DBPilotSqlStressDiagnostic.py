"""Bir SQLQueryStress karşılaştırmasını doğrular ve blok düzeyinde özetler."""

from argparse import ArgumentParser
from datetime import datetime
from hashlib import sha256
import json
from math import exp, log
from pathlib import Path
from random import Random
from statistics import correlation, geometric_mean, mean, median, stdev


def metric(arm, name):
    if name == "client_mean_ms":
        return arm[name]
    data = arm["engine"]["counts"]
    if name == "engine_mean_ms":
        return data["elapsed_us"] / data["executions"] / 1000
    return data["cpu_us"] / data["executions"] / 1000


def distribution(values):
    return {"n": len(values), "min": min(values), "median": median(values), "max": max(values),
            "mean": mean(values), "cv_pct": 100*stdev(values)/mean(values) if len(values) > 1 else None}


def ratio_summary(log_ratios):
    rng = Random(54976)
    draws = sorted(exp(mean(rng.choices(log_ratios, k=len(log_ratios)))) - 1 for _ in range(10_000))
    return {"ratio_effect_pct": 100*(exp(mean(log_ratios))-1),
            "conditional_95_pct": [100*draws[250], 100*draws[9749]],
            "block_effect_pct": [100*(exp(value)-1) for value in log_ratios]}


def summarize(report):
    blocks = [block for block in report["blocks"] if len(block["arms"]) == 4 and block.get("finished_utc")]
    total_wall = (datetime.fromisoformat(report["finished_utc"]) -
                  datetime.fromisoformat(report["budget_started_utc"])).total_seconds()
    if not blocks:
        return {"blocks": 0, "started_blocks": len(report["blocks"]), "metrics": None,
                "failure": report.get("failure"), "total_wall_s": total_wall}
    summary = {"blocks": len(blocks), "metrics": {}, "tools": {}, "block_details": []}
    arms = {actor: [arm for block in blocks for arm in block["arms"] if arm["actor"] == actor] for actor in "AB"}
    for name in ("client_mean_ms", "engine_mean_ms", "engine_cpu_mean_ms"):
        series = {actor: [[metric(arm, name) for arm in block["arms"] if arm["actor"] == actor]
                          for block in blocks] for actor in "AB"}
        result = summary["metrics"][name] = {actor: distribution([item for pair in series[actor] for item in pair])
                                             for actor in "AB"}
        for actor in "AB":
            repeats = [100*abs(log(pair[1]/pair[0])) for pair in series[actor]]
            result[actor]["within_block_abs_log_pct"] = repeats
            result[actor]["within_block_median_abs_log_pct"] = median(repeats)
            result[actor]["outer_pair_median_abs_log_pct"] = median(value for value, block in zip(repeats, blocks, strict=True)
                                                                   if block["order"][0] == actor) if any(
                block["order"][0] == actor for block in blocks) else None
            result[actor]["inner_pair_median_abs_log_pct"] = median(value for value, block in zip(repeats, blocks, strict=True)
                                                                   if block["order"][0] != actor) if any(
                block["order"][0] != actor for block in blocks) else None
        result["between_tools"] = ratio_summary([log(geometric_mean(b)/geometric_mean(a))
                                                  for a, b in zip(series["A"], series["B"], strict=True)])
    for actor, records in arms.items():
        elapsed = [metric(arm, "engine_mean_ms") for arm in records]
        client = [arm["client_mean_ms"] for arm in records]
        waits = [arm.get("waits_ms") or {} for arm in records]
        summary["tools"][actor] = {
            "engine_client_pearson": correlation(elapsed, client) if stdev(elapsed) and stdev(client) else None,
            "median_client_minus_engine_ms": median(a-b for a, b in zip(client, elapsed, strict=True)),
            "calls": sum(arm["engine"]["counts"]["executions"] for arm in records),
            "logical_reads_per_call": [arm["engine"]["counts"]["logical_reads"] / arm["engine"]["counts"]["executions"]
                                       for arm in records],
            "physical_reads_total": sum(arm["engine"]["counts"]["physical_reads"] for arm in records),
            "logical_writes_total": sum(arm["engine"]["counts"]["logical_writes"] for arm in records),
            "boundary_probe_ms": distribution([value for arm in records for value in arm["boundary_probe_ms"]]),
            "waits_ms": {name: sum(item.get(name, 0) for item in waits) for name in sorted(set().union(*waits))},
        }
        for name in ("client_p95_ms", "measurement_wall_s", "process_wall_s"):
            values = [arm[name] for arm in records if name in arm]
            if values:
                summary["tools"][actor][name] = distribution(values)
    for block in blocks:
        summary["block_details"].append({"n": block["n"], "order": block["order"], "started_utc": block["started_utc"],
                                         "calls": [arm["engine"]["counts"]["executions"] for arm in block["arms"]],
                                         "engine_ms": [metric(arm, "engine_mean_ms") for arm in block["arms"]],
                                         "client_ms": [arm["client_mean_ms"] for arm in block["arms"]]})
    summary["total_wall_s"] = total_wall
    return summary


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    folder = args.run
    manifest = json.loads((folder / "sha256.json").read_bytes())
    for name, checksum in manifest.items():
        if sha256((folder / name).read_bytes()).hexdigest() != checksum:
            raise ValueError(f"SHA-256 uyuşmazlığı: {name}")
    report = json.loads((folder / "session.json").read_bytes())
    result = {"status": report["status"], "verified_files": len(manifest), **summarize(report)}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
