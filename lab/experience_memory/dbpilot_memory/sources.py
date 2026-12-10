"""Geçmiş protokollerin ham kayıtlarını arşivin ilişkisel modeline çevirir."""

import csv
from hashlib import sha256
import json
from pathlib import Path
import re

from .model import Attempt, Candidate, Evidence, FINAL, METRIC_UNITS, Metric, STATUSES, canonical, digest


LEGACY_LAB = "s3b-sequential-dmv-v1"
LEGACY_AW = "s4a-sequential-dmv-v1"
MIXED = "s4b-mixed-dmv-v1"
CONFIRMATION = "s5a-read-mixed-paired-light-v1"
KINDS = {"okuma", "ekleme", "guncelleme"}


def location(root, path):
    file = path.resolve()
    if not file.is_relative_to(root):
        raise ValueError(f"Kanıt çalışma alanının dışında: {path.name}")
    return file


def read(root, path):
    file = location(root, path)
    body = file.read_bytes()
    return json.loads(body.decode("utf-8-sig")), Evidence(file.relative_to(root).as_posix(), sha256(body).hexdigest())


def evidence_for(root, path):
    file = location(root, path)
    with file.open("rb") as stream:
        checksum = sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return Evidence(file.relative_to(root).as_posix(), checksum.hexdigest())


def attempt_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("Deney kimliği beklenen biçimde değil.")
    return value


def candidate_from(database, index):
    if "schema" in index:
        schema, table = index["schema"], index["table"]
    else:
        schema, table = index["table"].split(".", 1)
    keys = tuple(index.get("keys", index.get("key_columns", ())))
    include = tuple(index.get("include", index.get("include_columns", ())))
    if not keys or not all(isinstance(item, str) and item.strip() for item in (database, schema, table, *keys, *include)):
        raise ValueError("İndeks imzası için tablo ve anahtar sütunları gerekli.")
    if len(set(item.casefold() for item in (*keys, *include))) != len(keys) + len(include):
        raise ValueError("İndeks imzasında yinelenen sütun var.")
    return Candidate(database, schema, table, keys, include)


def distribution_metrics(scope, name, baseline, candidate):
    if name not in METRIC_UNITS:
        raise ValueError(f"Tanınmayan ölçüm: {name}")
    if not baseline or not candidate:
        return
    for key in ("mean", "median", "p95", "p99"):
        if key in baseline and key in candidate:
            yield Metric(scope, name, key, baseline[key], candidate[key], baseline["n"], candidate["n"])


def archive_failure(record, recovered=None):
    entries = [item for item in (record.get("failure"), record.get("verification_failure")) if item]
    entries += record.get("errors", [])
    entries += [sample for sample in record.get("samples", []) if sample.get("status") not in (None, "geçti")]
    if recovered:
        entries.append({"status": "ölçüm_hatası", "error": recovered["observed"], "recovered_annotation": True})
    unique = {canonical(entry): entry for entry in entries}
    return tuple(unique.values())


def legacy(record, evidence, recovered=None):
    protocol = LEGACY_AW if record["source"] == "AdventureWorks2022" else LEGACY_LAB
    index = record["index"]
    candidate = candidate_from(record["source"], index)
    original = record.get("source_before")
    condition = {"volume": "base", "workload": "sequential", "clients": 1, "transaction_mode": "rollback",
                 "data_digest": digest(original) if original else None, "ratio_unit": None, "operation_ratios_pct": None,
                 "table_counts": {table: value["count"] for table, value in original["rows"].items()} if original else None,
                 "calls_or_repetitions": record["repetitions"], "warmups": record["warmups"],
                 "workload_sha256": digest(record["workloads"])}
    status = "ölçüm_hatası" if recovered else record["status"] if record["status"] in STATUSES else "eksik"
    if status == FINAL and not all(record.get(key) for key in ("equivalent_before_index", "source_unchanged", "twins_consistent_after_rollback")):
        raise ValueError("Tamamlanmış eski koşunun bütünlük kanıtı eksik.")
    metrics = []
    for query, results in record.get("summary", {}).items():
        kind = record["workloads"][query]["kind"]
        for name, stats in results.items():
            for metric in distribution_metrics(f"sorgu/{query}", name, stats.get("baseline"), stats.get("candidate")):
                metrics.append(metric)
                if sum(workload["kind"] == kind for workload in record["workloads"].values()) == 1:
                    metrics.append(Metric(kind, metric.name, metric.statistic, metric.baseline, metric.candidate,
                                          metric.baseline_n, metric.candidate_n))
    if status == FINAL and not metrics:
        raise ValueError("Tamamlanmış koşu için gerçek ölçüm bulunamadı.")
    return Attempt(attempt_id(record["experiment_id"]), protocol, digest([protocol, candidate.id, condition]), candidate,
                   condition, {"candidate_name": index["name"], "candidate_origin": None, "estimated_impact_pct": None,
                               "workloads": record["workloads"], "baseline_read_probes": None, "index_table_before": None,
                               "database_data_file_bytes": None}, record["status"], status,
                   {key: record.get(key) for key in ("started_utc", "finished_utc", "environment", "label", "stage")},
                   {key: index[key] for key in ("create_client_ms", "used_bytes", "reserved_bytes") if key in index},
                   tuple(metrics), archive_failure(record, recovered), tuple(evidence))


def mixed_metrics(record):
    arms = record.get("sides", {})
    baseline = next((entry for name, entry in arms.items() if name.endswith("_Baseline")), None)
    candidate = next((entry for name, entry in arms.items() if name.endswith("_Candidate")), None)
    if not baseline or not candidate:
        return
    for scope, values in baseline["groups"].items():
        other = candidate["groups"].get(scope, {})
        for name, measured in values.items():
            yield from distribution_metrics(scope if scope in {*KINDS, "tum"} else f"sorgu/{scope}",
                                            name, measured, other.get(name))
    for key, metric in (("instrumented_rollback_ops_per_s", "throughput"), ("elapsed_s", "elapsed_s"),
                        ("cpu_total_us", "cpu_total_us"), ("timeout_count", "timeout_count"),
                        ("operations_succeeded", "operations_succeeded")):
        if baseline.get(key) is not None and candidate.get(key) is not None:
            yield Metric("tum", metric, "total", baseline[key], candidate[key])
    for key, metric in (("lock_wait_ms", "lock_wait_ms"), ("lock_wait_counts", "lock_wait_count")):
        if key in baseline and key in candidate:
            yield Metric("tum", metric, "total", sum(baseline[key].values()), sum(candidate[key].values()))


def paired(record, evidence, protocol, archive=None):
    before = record["features_before"]
    index = before["candidate"]["index"]
    candidate = candidate_from(before["database"], index)
    status = record["status"] if record["status"] in STATUSES else "eksik"
    metrics = tuple(mixed_metrics(record))
    if status == FINAL and (not record.get("start_verification") or record["start_verification"] != record.get("end_verification")
                            or not metrics or record.get("errors")):
        raise ValueError("Tamamlanmış karma koşunun kanıt veya ölçümleri eksik.")
    estimate = before["candidate"].get("estimated_impact_pct")
    if estimate is None and archive:
        estimate = archive["features_before"]["candidate"].get("estimated_impact_pct")
    condition = {"volume": before["volume"], "workload": before["scenario"], "clients": before["clients"],
                 "transaction_mode": before["transaction_mode"], "data_digest": before["data_digest"],
                 "ratio_unit": before["ratio_unit"], "operation_ratios_pct": before["operation_ratios_pct"],
                 "table_counts": before.get("table_counts")}
    return Attempt(attempt_id(record["id"]), protocol, record["condition_id"], candidate, condition,
                   {"candidate_name": index["name"], "candidate_origin": before["candidate"]["origin"],
                    "estimated_impact_pct": estimate,
                    **{key: before.get(key) for key in ("baseline_read_probes", "index_table_before", "database_data_file_bytes")}},
                   record["status"], status, {key: record.get(key) for key in ("started_utc", "finished_utc", "seed", "side_order",
                                                                              "plan_digest", "calls_per_client")},
                   {"wall_seconds": record.get("wall_seconds"), "index": record.get("index_cost"),
                    "group_setup_seconds": record.get("group_setup_seconds")}, metrics, archive_failure(record), tuple(evidence))


def event(protocol, kind, evidence, body):
    return protocol, kind, evidence, body


def collect(root):
    root = root.resolve()
    attempts, events = [], []
    failure_file = root / ".dbpilot-stage4a/first-experiment-failure.json"
    annotation, annotation_source = read(root, failure_file) if failure_file.is_file() else (None, None)
    for file in sorted((root / ".dbpilot-experiments").glob("*/results.json")):
        record, source = read(root, file)
        if record["command"] != "run":
            continue
        annotation_for_run = annotation if annotation and annotation["experiment_id"] == record["experiment_id"] else None
        sources = [source] + [evidence_for(root, path) for path in sorted(file.parent.glob("*.csv"))]
        if annotation_for_run:
            sources.append(annotation_source)
        attempts.append(legacy(record, sources, annotation_for_run))

    stage4 = root / ".dbpilot-stage4b"
    archive = {}
    for file in sorted(stage4.glob("conditions-*.jsonl")):
        source = evidence_for(root, file)
        for line in location(root, file).read_text(encoding="utf-8-sig").splitlines():
            entry = json.loads(line)
            for item in entry["attempts"]:
                key = attempt_id(item["id"])
                if key in archive and (archive[key][0]["condition_id"], archive[key][1]["status"]) != (entry["condition_id"], item["status"]):
                    raise ValueError("Tekilleştirilmiş koşul arşivleri birbiriyle uyuşmuyor.")
                archive[key] = entry, item, source
            events.append(event(MIXED, "arşivlenmiş_koşul_etiketi", source,
                                {"condition_id": entry["condition_id"], "policy_id": "v1-5pct", "outcome_after": entry["outcome_after"]}))

    visited = set()
    for file in sorted(stage4.glob("*/matrix.json")):
        matrix, manifest = read(root, file)
        csv_file = file.with_name("matrix.csv")
        with location(root, csv_file).open(encoding="utf-8-sig", newline="") as stream:
            matrix_csv = {row["experiment_id"]: row for row in csv.DictReader(stream)}
        for entry in matrix["experiments"]:
            directory = location(file.parent.resolve(), file.parent / entry)
            record, source = read(root, directory / "result.json")
            key = attempt_id(record["id"])
            visited.add(key)
            sources = [source, manifest, evidence_for(root, csv_file)]
            if key not in matrix_csv or (matrix_csv[key]["condition_id"], matrix_csv[key]["status"]) != (record["condition_id"], record["status"]):
                raise ValueError(f"Matris CSV ve JSON kaydı eşleşmiyor: {key}")
            archived = archive.get(key)
            if archived:
                old, item, document = archived
                if (old["condition_id"], item["status"]) != (record["condition_id"], record["status"]):
                    raise ValueError(f"Koşul arşivi ve ham kayıt eşleşmiyor: {key}")
                sources.append(document)
            for name in ("plan.json", "samples.jsonl"):
                path = directory / name
                if path.is_file():
                    sources.append(evidence_for(root, path))
            attempts.append(paired(record, sources, MIXED, archived[0] if archived else None))
        for group in matrix["groups"]:
            if group.get("failure"):
                events.append(event(MIXED, "grup_hatası", manifest,
                                    {key: group.get(key) for key in ("profile", "volume", "candidate_type", "status", "failure")}))
    if set(archive) - visited:
        raise ValueError("Koşul arşivinde ham matris kaydı bulunamayan denemeler var.")

    for file in sorted(stage4.glob("overhead-*/audit.json")):
        report, source = read(root, file)
        events.append(event(MIXED, "ölçüm_ek_yükü", source,
                            {"status": report["status"], "valid_blocks": sum(case.get("valid_blocks", 0) for case in report["cases"])}))

    for file in sorted((root / ".dbpilot-stage5a").glob("confirmation-*/confirmation.json")):
        report, source = read(root, file)
        if "finished_utc" not in report:
            continue
        for entry in report["experiments"]:
            directory = location(file.parent.resolve(), file.parent / entry)
            record, artifact = read(root, directory / "result.json")
            if record.get("protocol_id") != CONFIRMATION:
                raise ValueError("Uzun doğrulama protokolü tanınmıyor.")
            sources = [source, artifact, evidence_for(root, directory / "plan.json")]
            sources.extend(evidence_for(root, raw) for raw in sorted(directory.glob("*.jsonl")))
            attempts.append(paired(record, sources, CONFIRMATION))
        for entry in report["diagnostics"]:
            directory = location(file.parent.resolve(), file.parent / entry)
            data, artifact = read(root, directory / "diagnostic.json")
            events.append(event(CONFIRMATION, "ölçüm_ek_yükü", artifact,
                                {key: data.get(key) for key in ("order", "comparisons", "overhead_wall_pct")}))
        if report.get("failure"):
            events.append(event(CONFIRMATION, "grup_hatası", source, report["failure"]))
    from .scientific import collect_scientific

    collect_scientific(root, attempts, events)
    return attempts, events
