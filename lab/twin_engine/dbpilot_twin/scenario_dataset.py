"""Aynı koşulun tekrarlarını tek bir aday kaydında birleştirir."""

from argparse import ArgumentParser
import json
from pathlib import Path
import re
from statistics import median
from uuid import uuid4

from .profiles import PROFILES
from .results import json_text
from .scenario_run import KINDS, label_gain


def aggregate(experiments):
    conditions = {}
    seen = set()
    for result in experiments:
        if result["id"] in seen:
            raise ValueError("Aynı deney kimliği birden fazla kez girildi.")
        seen.add(result["id"])
        condition = conditions.setdefault(result["condition_id"], {
            "condition_id": result["condition_id"], "features_before": result["features_before"],
            "attempts": [],
        })
        attempt = {key: result.get(key) for key in ("id", "status", "seed", "calls_per_client", "side_order", "wall_seconds",
                                                      "index_cost", "group_setup_seconds", "failure", "verification_failure")}
        attempt["errors_by_status"] = {
            status: sum(row["status"] == status for row in result.get("errors", []))
            for status in sorted({row["status"] for row in result.get("errors", [])})
        }
        if result["status"] == "tamamlandı":
            attempt["outcomes_after"] = result["outcomes_after"]
            attempt["sides"] = result["sides"]
        condition["attempts"].append(attempt)

    for condition in conditions.values():
        completed = [attempt["outcomes_after"] for attempt in condition["attempts"] if "outcomes_after" in attempt]
        gains = {}
        for kind in ("tum", *KINDS):
            values = [run["improvement_pct"].get(kind, {}).get("client_elapsed_us", {}).get("median") for run in completed]
            valid = [value for value in values if value is not None]
            gains[kind] = median(valid) if valid else None
        throughput = [run.get("throughput_change_pct") for run in completed if run.get("throughput_change_pct") is not None]
        throughput_gain = median(throughput) if throughput else None
        labels = {kind: label_gain(gain) for kind, gain in gains.items()}
        throughput_label = label_gain(throughput_gain)
        condition["outcome_after"] = {
            "completed_attempts": len(completed), "total_attempts": len(condition["attempts"]),
            "median_latency_gain_pct": gains["tum"], "label": labels["tum"],
            "latency_by_kind_gain_pct": gains, "latency_by_kind_label": labels,
            "throughput_change_pct": throughput_gain, "throughput_label": throughput_label,
            "has_performance_loss": ("performans_kaybı" in (*labels.values(), throughput_label) if completed else None),
        }
    return list(conditions.values())


def attach_observed_estimate(result, discovery):
    features = result["features_before"]
    candidate = features["candidate"]
    if candidate.get("estimated_impact_pct") is not None:
        return result
    profile = next((profile for profile in PROFILES.values() if profile.source.value == features["database"]), None)
    if profile is None:
        return result
    index = candidate["index"]
    for keys, included, _, impact in discovery.get(profile.name, {}).get("suggestions", []):
        if keys == index["keys"] and set(included) == set(index["include"]):
            return {**result, "features_before": {**features, "candidate": {**candidate, "estimated_impact_pct": impact}}}
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("runs", metavar="KOŞU_KİMLİĞİ", nargs="+")
    args = parser.parse_args()
    if len(set(args.runs)) != len(args.runs) or not all(re.fullmatch(r"[0-9a-f]{32}", run) for run in args.runs):
        parser.error("Her koşu için ayrı ve 32 haneli bir kimlik belirtin.")
    root = Path(__file__).resolve().parents[3] / ".dbpilot-stage4b"
    records = []
    for run in args.runs:
        folder = root / run
        matrix = json.loads((folder / "matrix.json").read_text(encoding="utf-8"))
        for entry in matrix["experiments"]:
            file = (folder / entry / "result.json").resolve()
            if not file.is_relative_to(folder):
                raise ValueError("Deney dosyası izinli koşu dizininin dışında.")
            records.append(attach_observed_estimate(json.loads(file.read_text(encoding="utf-8")), matrix["discovery"]))
    output = root / f"conditions-{uuid4().hex}.jsonl"
    conditions = aggregate(records)
    with output.open("x", encoding="utf-8", newline="\n") as file:
        for record in conditions:
            file.write(json_text(record) + "\n")
    print(f"{len(records)} deney denemesi, {len(conditions)} koşul · {output}")


if __name__ == "__main__":
    main()
