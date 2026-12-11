"""Check archive integrity and derive summaries directly from recorded samples."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from math import exp, isclose, log
from pathlib import Path
from random import Random
from re import match
from statistics import mean, median, quantiles, stdev
import sys
from xml.etree import ElementTree


KINDS = ("okuma", "ekleme", "guncelleme")
SQL_KINDS = dict(zip(("SELECT", "INSERT", "UPDATE"), KINDS, strict=True))


def read(path):
    return json.loads(path.read_bytes())


def require(condition, field):
    if not condition:
        raise ValueError(f"Archive mismatch: {field}")


def verify_manifest(folder):
    manifest = read(folder / "sha256.json")
    for path, checksum in manifest.items():
        require(sha256((folder / path).read_bytes()).hexdigest() == checksum, path)
    return len(manifest)


def distribution(samples):
    average = mean(samples)
    return {"n": len(samples), "mean": average, "median": median(samples),
            "p95": quantiles(samples, n=100, method="inclusive")[94] if len(samples) > 1 else samples[0],
            "min": min(samples), "max": max(samples),
            "cv_pct": 100 * stdev(samples) / average if len(samples) > 1 and average else None}


def inspect_events(folder, channels, dbid, token):
    raw = read(folder / "xe-raw.json")
    records = read(folder / "decoded.json")
    loss = read(folder / "xe-counters.json")["losses"]
    require(not any(loss.values()) and len(raw) == len(records), folder.name)
    decoded = {event["sequence"]: event for event in records}
    require(len(decoded) == len(records), folder.name)
    seen = set()
    kinds = defaultdict(list)
    for event, file, offset, timestamp, xml in raw:
        root = ElementTree.fromstring(xml)
        actions = {item.attrib["name"]: item.findtext("value") for item in root.findall("action")}
        data = {item.attrib["name"]: item.findtext("value") for item in root.findall("data")}
        sequence = int(actions["event_sequence"])
        record = decoded[sequence]
        marker = match(rf"\s*(SELECT|INSERT|UPDATE) /\* DBPilotXE {token} (p\d{{2}}c[1-4]) \*/ ", data["statement"])
        require(marker is not None and sequence not in seen and event == record["event"] == "sp_statement_completed"
                and actions["client_app_name"] == "DBPilot-Mixed-Python" and int(actions["database_id"]) == dbid
                and int(actions["session_id"]) == record["session_id"] and marker[2] == record["label"]
                and SQL_KINDS[marker[1]] == record["kind"]
                and file == record["file"] and offset == record["offset"] and timestamp == record["utc"]
                and sha256(xml.encode("utf-8")).hexdigest() == record["xml_sha256"]
                and all(record[key] == int(data[key]) for key in
                        ("duration", "cpu_time", "logical_reads", "physical_reads", "writes", "row_count")), folder.name)
        seen.add(sequence)
        kinds[record["label"], record["session_id"]].append((sequence, record["kind"]))
    require({key: [kind for _, kind in sorted(entries)] for key, entries in kinds.items()} == channels, folder.name)
    return records


def inspect_arm(folder, expected, plan, session, calls):
    for when in ("before", "after"):
        require(read(folder / f"state-{when}.json")["fingerprint"] == plan["baseline"], folder.name)
    raws = [read(folder / f"client-{i}/worker-result.json") for i in range(1, 5)]
    signals, ready = (read(folder / f"{name}.json") for name in ("measured", "ready"))
    require(len(signals) == len(ready) == len(raws) == 4, folder.name)
    channels = {}
    samples = []
    for i, (raw, signal, context) in enumerate(zip(raws, signals, ready, strict=True), 1):
        scheduled = plan["rotated_patterns"][str(i)] * (calls // 4)
        require(raw["completed"] == calls and raw["failure"] is None and raw["identity"] == context["identity"]
                and context["identity"]["OpenTransactions"] == 0 and context["warmups"] == plan["warmups_per_client"]
                and all(raw[key] == signal[key] for key in ("gateNs", "startNs", "endNs", "completed"))
                and [kind for kind, _ in raw["samples"]] == scheduled
                and all(ms > 0 for _, ms in raw["samples"]), (folder.name, i))
        channels[raw["label"], raw["identity"]["SessionId"]] = scheduled
        samples.extend(raw["samples"])
    gate, = {raw["gateNs"] for raw in raws}
    start = max(raw["startNs"] for raw in raws)
    earliest_end = min(raw["endNs"] for raw in raws)
    wall = (max(raw["endNs"] for raw in raws) - gate) / 1e9
    require(0 <= start - gate <= plan["max_start_lag_ms"] * 1e6 and earliest_end > start
            and isclose(wall, expected["wall_s"]) and isclose(len(samples) / wall, expected["throughput"]), folder.name)
    for kind, count in Counter(kind for kind, _ in samples).items():
        summary = expected["kinds"][kind]
        require(count == summary["calls"] and isclose(count / wall, summary["throughput"]), (folder.name, kind))
    if expected["xe_on"]:
        events = inspect_events(folder, channels, session["dbid"], plan["token"])
    else:
        require(not (folder / "xe-raw.json").exists() and not (folder / "decoded.json").exists(), folder.name)
        events = []
    return samples, events, wall


def interval(ratios, seed):
    logs = [log(ratio) for ratio in ratios]
    random = Random(seed)
    estimates = sorted(100 * (exp(mean(random.choices(logs, k=len(logs)))) - 1) for _ in range(10_000))
    return {"ci": [estimates[250], estimates[9749]], "effect": 100 * (exp(mean(logs)) - 1),
            "blocks": [100 * (ratio - 1) for ratio in ratios]}


def summarize(folder):
    archive = verify_manifest(folder)
    session = read(folder / "session.json")
    plan = read(folder / "preregistration.json")
    if plan["preflight_amendment"]:
        previous = folder.parent / plan["preflight_amendment"]["archive"]
        verify_manifest(previous)
        require(sha256((previous / "sha256.json").read_bytes()).hexdigest() == plan["preflight_amendment"]["sha256"],
                "initial preflight archive")
    pilot = inspect_arm(folder / "pilot", session["pilot"], plan, session, plan["pilot_calls_per_client"])
    result = {"archive_files": archive, "pilot_calls": len(pilot[0]), "pilot_events": len(pilot[1]),
              "main_calls": 0, "main_xe": 0, "roles": [], "cpu_values": {}, "metrics": {},
              "runtime_s": session["elapsed_s"], "budget_elapsed_s": session["budget_elapsed_s"]}
    modes = {"XE aktif": defaultdict(list), "XE kapali": defaultdict(list)}
    types_by_mode = {mode: {k: defaultdict(list) for k in KINDS} for mode in modes}
    ratios_aa, ratios_overhead = [], []
    cpu_origin = defaultdict(Counter)
    xe_affected = defaultdict(Counter)
    for i, block in enumerate(session["blocks"], 1):
        observed = []
        require([arm["role"] for arm in block] == plan["roles"][i - 1][:len(block)], i)
        for arm in block:
            samples, events, wall = inspect_arm(folder / f"b{i:02d}-{arm['role']}", arm, plan, session, plan["calls_per_client"])
            mode = "XE aktif" if events else "XE kapali"
            result["main_calls"] += len(samples)
            result["main_xe"] += len(events)
            modes[mode]["throughput"].append(len(samples) / wall)
            modes[mode]["overlap_pct"].append(arm["common_overlap_pct"])
            modes[mode]["start_lag_ms"].append(arm["max_start_lag_ms"])
            for kind, ms in samples:
                types_by_mode[mode][kind]["client_ms"].append(ms)
            for kind in KINDS:
                types_by_mode[mode][kind]["throughput"].append(arm["kinds"][kind]["throughput"])
            for e in events:
                metrics = types_by_mode[mode][e["kind"]]
                for key, value in (("engine_ms", e["duration"] / 1000), ("cpu_ms", e["cpu_time"] / 1000),
                                   ("logical_reads", e["logical_reads"]), ("physical_reads", e["physical_reads"]),
                                   ("writes", e["writes"])):
                    metrics[key].append(value)
                cpu_origin[e["kind"]][e["cpu_time"]] += 1
                xe_affected[e["kind"]][e["row_count"]] += 1
            observed.append({"role": arm["role"], "throughput": len(samples) / wall, "wall_s": wall,
                             "overlap_pct": arm["common_overlap_pct"]})
        result["roles"].append(observed)
        if len(observed) == 3:
            sides = {o["role"]: o for o in observed}
            ratios_aa.append(sides["on2"]["throughput"] / sides["on1"]["throughput"])
            ratios_overhead.append((sides["on2"]["wall_s"] * sides["on1"]["wall_s"]) ** .5 / sides["off"]["wall_s"])
    result["cpu_values"], result["xe_affected_rows"] = cpu_origin, xe_affected
    for mode, values in types_by_mode.items():
        result["metrics"][mode] = {"total": {k: distribution(v) for k, v in modes[mode].items()},
                                   **{kind: {k: distribution(v) for k,v in series.items()} for kind,series in values.items()}}
    if ratios_aa:
        result["aa"], result["overhead"] = (interval(ratios, plan["bootstrap_seed"]) for ratios in (ratios_aa, ratios_overhead))
        for key in ("aa", "overhead"):
            gate = session["gates"][key]
            require(isclose(result[key]["effect"], gate["effect_pct"])
                    and all(isclose(a, b) for a, b in zip(result[key]["ci"], gate["ci95_pct"], strict=True)), key)
            result[key]["accepted"] = gate["accepted"]
    return result


if __name__ == "__main__":
    print(json.dumps(summarize(Path(sys.argv[1]).resolve()), indent=2))
