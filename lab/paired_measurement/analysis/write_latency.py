"""Independently summarize the archived SQL and client phase measurements."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from math import exp, isclose, log
from pathlib import Path
from random import Random
from statistics import mean, median, quantiles
import sys
from xml.etree import ElementTree


FIELDS = ("client", "execute", "drain", "begin", "dml_batch", "rollback", "pending_log_bytes")
IO_FIELDS = ("writes", "bytes", "stall_ms", "size_bytes")


def read(path):
    return json.loads(path.read_bytes())


def check(condition, message):
    if not condition:
        raise ValueError(message)


def stat(values):
    values = list(values)
    p95 = quantiles(values, n=100, method="inclusive")[94] if len(values) > 1 else values[0]
    return {"count": len(values), "mean": mean(values), "median": median(values), "p95": p95,
            "max": max(values), "zero": values.count(0), "min_positive": min((x for x in values if x > 0), default=None)}


def archive_arm(path, result, fingerprint, database_id, token):
    for boundary in ("before", "after"):
        check(read(path / f"state-{boundary}.json")["fingerprint"] == fingerprint, path.name)
    workers = [read(path / f"client-{i}/worker-result.json") for i in range(1, result["clients"] + 1)]
    signals = read(path / "measured.json")
    gate, = {w["gateNs"] for w in workers}
    wall = (max(w["endNs"] for w in workers) - gate) / 1e9
    samples = []
    for worker, signal in zip(workers, signals, strict=True):
        check(worker["completed"] == len(worker["samples"]) and worker["failure"] is None
              and worker["kind"] == result["kind"] and worker["mode"] == result["mode"]
              and all(worker[key] == signal[key] for key in ("gateNs", "startNs", "endNs", "completed"))
              and all(row[0] > 0 and row[0] == row[1] + row[2] for row in worker["samples"]), path.name)
        samples.extend(worker["samples"])
    check(len(samples) == result["calls"] and isclose(wall, result["wall_s"])
          and isclose(len(samples)/wall, result["throughput"]), path.name)
    log = read(path / "counters.json")
    before, after = log["before"], log["after"]
    old = {(spid, wait): vals for spid, wait, *vals in before["wait"]}
    derived = {}
    for spid, wait, *vals in after["wait"]:
        differences = [curr - prev for curr, prev in zip(vals, old.get((spid, wait), (0, 0, 0)), strict=True)]
        if any(differences):
            derived[spid, wait] = tuple(differences)
    check(derived == {(r["session_id"], r["type"]): (r["count"], r["total_ms"], r["signal_ms"])
                      for r in result["waits"]}, path.name)
    check({field: sum(right[i] - left[i] for left, right in zip(before["log"], after["log"], strict=True))
           for i, field in enumerate(IO_FIELDS, 1)} == result["log"], path.name)
    events = []
    if "xe" in result:
        losses = read(path / "xe-counters.json")["losses"]
        check(not any(losses.values()), path.name)
        recorded = read(path / "decoded.json")
        events = read(path / "xe-raw.json")
        check(len(recorded) == len(events) == len(samples) == result["xe"]["count"], path.name)
        expected = {(w["label"], w["identity"]["SessionId"]): w["completed"] for w in workers}
        seen, actual = set(), Counter()
        verb = "INSERT" if result["kind"] == "ekleme" else "UPDATE"
        index = {item["sequence"]: item for item in recorded}
        for name, _, _, _, xml in events:
            root = ElementTree.fromstring(xml)
            actions = {a.attrib["name"]: a.findtext("value") for a in root.findall("action")}
            fields = {a.attrib["name"]: a.findtext("value") for a in root.findall("data")}
            seq = int(actions["event_sequence"])
            item = index[seq]
            label = item["label"]
            check(seq not in seen and int(actions["database_id"]) == database_id
                  and actions["client_app_name"] == "DBPilot-Mixed-Python" and name == "sp_statement_completed"
                  and " ".join(fields["statement"].split()).startswith(f"{verb} /* DBPilotXE {token} {label} */ ")
                  and int(fields["duration"]) == item["duration"] and result["kind"] == item["kind"]
                  and sha256(xml.encode()).hexdigest() == item["xml_sha256"], path.name)
            seen.add(seq)
            actual[label, int(actions["session_id"])] += 1
        check(actual == expected, path.name)
        events = recorded
    else:
        check(not (path / "xe-raw.json").exists(), path.name)
    return samples, events


def interval(ratios):
    logs = [log(x) for x in ratios]
    generator = Random(20261211)
    draws = sorted((exp(mean(generator.choices(logs, k=len(logs)))) - 1) * 100 for _ in range(10000))
    return {"ratios_pct": [(x-1)*100 for x in ratios], "effect_pct": (exp(mean(logs))-1)*100,
            "ci95_pct": [draws[250], draws[9749]]}


def category(wait):
    if wait.startswith("LCK_M_"):
        return "lock"
    if wait.startswith("PAGELATCH_"):
        return "page_latch"
    if wait.startswith("PAGEIOLATCH_"):
        return "page_io_latch"
    if wait == "WRITELOG":
        return "writelog"
    return "other"


def main(folder):
    manifest = read(folder / "sha256.json")
    for item, digest in manifest.items():
        check(sha256((folder / item).read_bytes()).hexdigest() == digest, item)
    report = read(folder / "session.json")
    token = folder.name.removeprefix("run-")
    fingerprint = report["initial_state"]["fingerprint"]
    total_xe = 0
    calls = Counter()
    populations = defaultdict(list)

    def audit(path, entry, stage):
        nonlocal total_xe
        samples, events = archive_arm(folder / path, entry, fingerprint, report["target_dbid"], token)
        total_xe += len(events)
        calls[stage] += len(samples)
        return samples, events

    for entry in report["pilot"]:
        audit(f"pilot-{entry['kind']}", entry, "pilot")
    for i, block in enumerate(report["main"], 1):
        for entry in block:
            checked = audit(f"main-{i}-{entry['kind']}", entry, "main")
            populations[f"{entry['clients']}/{entry['kind']}"].append((entry, *checked))
    cal = []
    for i, block in enumerate(report["calibration"], 1):
        for entry in block:
            audit(f"cal-{i}-{entry['mode']}", entry, "calibration")
        if len(block) == 4:
            cal.append({entry["mode"]: entry["wall_s"] for entry in block})
    for entry in report["log_samples"]:
        audit(f"log-{entry['kind']}", entry, "log_sample")
    overall = {}
    for name, arms in populations.items():
        samples = [row for _, rows, _ in arms for row in rows]
        events = [event for _, _, rows in arms for event in rows]
        fields = {field: stat(x / 1e6 for x in col if x >= 0)
                  for field, col in zip(FIELDS, zip(*samples, strict=True), strict=True)
                  if col[0] is not None and any(x >= 0 for x in col)}
        by_type = defaultdict(Counter)
        for entry, _, _ in arms:
            for row in entry["waits"]:
                by_type[row["type"]].update({key: row[key] for key in ("total_ms", "signal_ms", "count")})
        grouped = defaultdict(Counter)
        for wait, counts in by_type.items():
            grouped[category(wait)].update(counts)
        io = {key: sum(entry["log"][key] for entry, _, _ in arms) for key in IO_FIELDS}
        overall[name] = {"arms": len(arms), "calls": len(samples), "metrics_ms": fields,
                         "engine_ms": stat(e["duration"] / 1000 for e in events), "waits": dict(by_type),
                         "wait_groups": dict(grouped), "io": io,
                         "arm_hz": [entry["throughput"] for entry, _, _ in arms],
                         "overlap_pct": [entry["overlap_pct"] for entry, _, _ in arms]}
        if len(arms) == 2:
            result1, result2 = (entry for entry, _, _ in arms)
            overall[name]["aa_observed_pct"] = (result2["throughput"] / result1["throughput"] - 1) * 100
    ratios = {}
    if cal:
        ratios = {
            "XE_with_light_clock": interval([b["xe"]/b["reference"] for b in cal]),
            "XE_with_phase_clock": interval([b["detailed"]/b["timed"] for b in cal]),
            "phase_clock_without_XE": interval([b["timed"]/b["reference"] for b in cal]),
            "both_vs_reference": interval([b["detailed"]/b["reference"] for b in cal]),
        }
    return {"files": len(manifest), "status": report["status"], "failure": report.get("failure"),
            "elapsed_s": report["elapsed_s"], "calls": calls, "xe_events": total_xe,
            "overall": overall, "calibration": ratios,
            "log_samples": {entry["kind"]: entry["metrics"]["pending_log_bytes"] for entry in report["log_samples"]}}


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]).resolve()), indent=2, allow_nan=False))
