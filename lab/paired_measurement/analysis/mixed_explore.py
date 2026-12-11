"""Compare existing paired client and XE durations by write kind and arm."""

from collections import defaultdict
import json
from pathlib import Path
import runpy
from statistics import StatisticsError, correlation, mean, median, quantiles
import sys


def summarize(values):
    percentiles = quantiles(values, n=100, method="inclusive")
    return {"n": len(values), "mean": mean(values), "median": median(values),
            "p95": percentiles[94], "p99": percentiles[98], "max": max(values)}


def analyze_rows(rows):
    client, engine, difference = map(list, zip(*rows, strict=True))
    result = {"client_ms": summarize(client)}
    if engine[0] is None:
        return result
    client_p95 = result["client_ms"]["p95"]
    high = [(e, d) for c, e, d in rows if c >= client_p95]
    engine_stats = summarize(engine)
    try:
        coefficient = correlation(client, engine)
    except StatisticsError:
        coefficient = None
    result.update(engine_ms=engine_stats, difference_ms=summarize(difference),
                  correlation_client_engine=coefficient, negative_differences=sum(d < 0 for d in difference),
                  high_client={"n": len(high), "with_high_engine": sum(e >= engine_stats["p95"] for e, _ in high),
                               "median_engine_ms": median(e for e, _ in high),
                               "median_difference_ms": median(d for _, d in high)})
    return result


def main(folder):
    trusted = runpy.run_path(str(Path(__file__).with_name("mixed_audit.py")))
    read = trusted["read"]
    plan = read(folder / "preregistration.json")
    report = read(folder / "session.json")
    first = folder.parent / plan["preflight_amendment"]["archive"]
    verified = {folder.name: trusted["verify_manifest"](folder), first.name: trusted["verify_manifest"](first)}
    writes = ("ekleme", "guncelleme")
    arms, pooled, clients = {}, defaultdict(list), {}
    for i, block in enumerate(report["blocks"], 1):
        for arm in block:
            name = f"b{i:02d}-{arm['role']}"
            path = folder / name
            trusted["inspect_arm"](path, arm, plan, report, plan["calls_per_client"])
            events = defaultdict(list)
            if arm["xe_on"]:
                for event in sorted(read(path / "decoded.json"), key=lambda e: e["sequence"]):
                    events[event["label"], event["session_id"]].append(event)
            by_kind, by_client = defaultdict(list), {}
            for client in range(1, 5):
                worker = read(path / f"client-{client}/worker-result.json")
                channel = worker["label"], worker["identity"]["SessionId"]
                matched = events[channel] if arm["xe_on"] else [None] * len(worker["samples"])
                per_client = defaultdict(list)
                for (kind, client_ms), event in zip(worker["samples"], matched, strict=True):
                    if kind not in writes:
                        continue
                    if event is not None and event["kind"] != kind:
                        raise ValueError(f"XE call order mismatch in {name}, client {client}")
                    engine_ms = event["duration"] / 1000 if event is not None else None
                    row = client_ms, engine_ms, client_ms - engine_ms if engine_ms is not None else None
                    by_kind[kind].append(row)
                    per_client[kind].append(row)
                    pooled[("on" if arm["xe_on"] else "off", kind)].append(row)
                by_client[str(client)] = {kind: analyze_rows(values) for kind, values in per_client.items()}
            arms[name] = {kind: analyze_rows(values) for kind, values in by_kind.items()}
            clients[name] = by_client
    return {
        "verified_archive_files": verified, "arms": arms, "clients": clients,
        "pooled": {f"{mode}/{kind}": analyze_rows(rows) for (mode, kind), rows in pooled.items()},
    }


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]).resolve()), indent=2, allow_nan=False))
