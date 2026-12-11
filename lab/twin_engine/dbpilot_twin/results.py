import csv
import json
from statistics import mean, median, quantiles

from .safety import MeasurementError, RestoreBlocked, SafetyError, TWINS
from .twins import encode


METRICS = ("engine_elapsed_us", "client_elapsed_us", "cpu_us", "logical_reads", "logical_writes", "physical_reads")


def error_info(error):
    sqlstate = None
    if error.args and isinstance(error.args[0], str) and len(error.args[0]) == 5:
        sqlstate = error.args[0]
    timeout = sqlstate in {"HYT00", "HYT01", "S1T00"} or bool(sqlstate and "(1222)" in str(error))
    if timeout or (sqlstate and (sqlstate.startswith("08") or sqlstate in {"40001", "HY010"})):
        status = "altyapı_hatası"
    elif isinstance(error, SafetyError):
        status = "güvenlik_engeli"
    elif isinstance(error, MeasurementError):
        status = "ölçüm_hatası"
    elif sqlstate:
        status = "sql_hatası"
    else:
        status = "altyapı_hatası"
    details = {
        "status": status, "error": str(error), "error_type": type(error).__name__,
        "sqlstate": sqlstate, "timeout": timeout,
    }
    if isinstance(error, MeasurementError) and error.observation is not None:
        details["partial_observation"] = error.observation
    if isinstance(error, RestoreBlocked):
        details["restore_sessions"] = error.sessions
    return details


def distribution(values):
    if not values:
        return None
    return {
        "n": len(values), "mean": mean(values), "median": median(values),
        "p95": quantiles(values, n=100, method="inclusive")[94] if len(values) > 1 else values[0],
    }


def change_pct(baseline, candidate):
    return None if baseline == 0 else (baseline - candidate) / baseline * 100


def summarize(samples, twins=TWINS):
    baseline_target, candidate_target = twins
    groups = {}
    for row in samples:
        if row["measured"] and row["status"] == "geçti":
            groups.setdefault(row["workload"], {}).setdefault(row["pair"], {})[row["target"]] = row
    output = {}
    for name, pairs in groups.items():
        matched = [
            (pair[baseline_target], pair[candidate_target])
            for pair in pairs.values()
            if baseline_target in pair and candidate_target in pair
        ]
        if not matched:
            continue
        output[name] = {}
        for metric in METRICS:
            control = distribution([a[metric] for a, _ in matched])
            candidate = distribution([b[metric] for _, b in matched])
            output[name][metric] = {
                "baseline": control, "candidate": candidate,
                "improvement_pct": {stat: change_pct(control[stat], candidate[stat]) for stat in ("mean", "median", "p95")},
            }
    return output


def json_text(data, *, pretty=False):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, default=encode, indent=2 if pretty else None)


def save(directory, result):
    targets = result.get("targets")
    twins = (targets["baseline"], targets["candidate"]) if targets else TWINS
    result["summary"] = summarize(result["samples"], twins)
    scratch = directory / "results.json.tmp"
    scratch.write_text(json_text(result, pretty=True) + "\n", encoding="utf-8")
    scratch.replace(directory / "results.json")
    source = result.get("source_before", {})
    index = result["index"]
    failure = result.get("failure", {})
    manifest = {
        **{key: result.get(key) for key in ("experiment_id", "profile", "source", "command", "status", "started_utc", "finished_utc",
                                            "repetitions", "warmups", "equivalent_before_index", "source_unchanged")},
        "index_name": index["name"], "index_key_columns": json_text(index.get("key_columns", [])),
        "initial_row_counts": json_text({table: entry["count"] for table, entry in source.get("rows", {}).items()}),
        "index_used_bytes": index.get("used_bytes"), "index_reserved_bytes": index.get("reserved_bytes"),
        "index_create_client_ms": index.get("create_client_ms"),
        **{key: failure.get(key) for key in ("error", "error_type", "sqlstate", "timeout")},
    }
    with (directory / "experiment.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=manifest.keys())
        writer.writeheader()
        writer.writerow({key: json_text(entry) if isinstance(entry, bool) else entry for key, entry in manifest.items()})
    fields = [
        "experiment_id", "index_name", "workload", "kind", "parameters", "target", "pair", "position",
        "measured", "status", "result", *METRICS, "plan_execution_count", "error", "error_type", "sqlstate", "timeout",
        "partial_observation",
    ]
    with (directory / "samples.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for row in result["samples"]:
            entry = dict(row)
            entry.update(
                experiment_id=result["experiment_id"], index_name=result["index"]["name"],
                parameters=json_text(result["workloads"][row["workload"]]["parameters"]),
            )
            for key in ("result", "measured", "timeout", "partial_observation"):
                if key in entry:
                    entry[key] = json_text(entry[key])
            writer.writerow(entry)
    with (directory / "comparison.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("experiment_id", "workload", "metric", "statistic", "matched_pairs",
                         "baseline", "candidate", "improvement_pct"))
        for name, metrics in result["summary"].items():
            for metric, summary in metrics.items():
                for stat, improvement in summary["improvement_pct"].items():
                    writer.writerow((result["experiment_id"], name, metric, stat,
                                     summary["baseline"]["n"], summary["baseline"][stat],
                                     summary["candidate"][stat], improvement))
