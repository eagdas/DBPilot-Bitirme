from collections import Counter, defaultdict
from itertools import combinations
import json
from statistics import median

from .model import FINAL, LABEL_ALGORITHM, canonical, label


def agreed(values):
    unique = {canonical(value) for value in values}
    return json.loads(next(iter(unique))) if len(unique) == 1 else None


def policy(db, policy_id):
    record = db.execute("SELECT * FROM label_policies WHERE policy_id=?", (policy_id,)).fetchone()
    if record is None:
        raise ValueError(f"Etiket politikası bulunamadı: {policy_id}")
    return dict(record)


def training_rows(db, protocol, policy_id):
    selected = policy(db, policy_id)
    if selected["algorithm"] != LABEL_ALGORITHM:
        raise ValueError("Blok politikası yalnız araştırma kayıtlarına uygulanır.")
    threshold = selected["threshold_pct"]
    records = db.execute("""
        SELECT c.*,i.database_name,i.schema_name,i.table_name,i.keys_json,i.include_json,i.family
        FROM conditions c JOIN candidates i USING(candidate_id)
        WHERE c.protocol_id=? ORDER BY c.condition_id
    """, (protocol,))
    for row in records:
        condition = row["condition_id"]
        observations = db.execute("""
            SELECT r.scope,r.metric,r.statistic,r.gain_pct,e.experiment_id
            FROM results_after r JOIN experiments e USING(experiment_id)
            WHERE e.protocol_id=? AND e.condition_id=? AND e.status=?
            AND COALESCE(json_extract(e.bookkeeping_json,'$.training_eligible'),1)=1
            ORDER BY r.scope,r.metric,r.statistic,e.experiment_id
        """, (protocol, condition, FINAL)).fetchall()
        if not observations:
            continue
        pre = db.execute("""
            SELECT f.candidate_origin,f.estimated_impact_pct,f.body_json
            FROM features_before f JOIN experiments e USING(experiment_id)
            WHERE e.protocol_id=? AND e.condition_id=? ORDER BY e.experiment_id
        """, (protocol, condition)).fetchall()
        pre_bodies = [json.loads(entry["body_json"]) for entry in pre]
        design = json.loads(row["design_json"])
        table = agreed([entry.get("index_table_before") for entry in pre_bodies]) or {}
        counts = design.get("table_counts") or {}
        target_rows = counts.get(row["schema_name"] + "." + row["table_name"], counts.get(row["table_name"]))
        ratios = design.get("operation_ratios_pct") or {}
        # Yalnız bu beyaz listedeki alanlar girdi dosyasına yazılır.
        features = {
            "database": row["database_name"], "table": row["schema_name"] + "." + row["table_name"],
            "index_keys": json.loads(row["keys_json"]), "index_include": json.loads(row["include_json"]),
            "candidate_origin": agreed([entry["candidate_origin"] for entry in pre]),
            "sql_estimated_impact_pct": agreed([entry["estimated_impact_pct"] for entry in pre]),
            "volume": row["volume"], "index_table_rows": target_rows,
            "index_table_bytes_before": table.get("used_bytes"), "existing_index_count_before": table.get("index_count"),
            "database_data_bytes_before": agreed([entry.get("database_data_file_bytes") for entry in pre_bodies]),
            "workload": row["workload"], "clients": row["clients"], "transaction_mode": design["transaction_mode"],
            "ratio_unit": design.get("ratio_unit"), "read_pct": ratios.get("okuma"),
            "insert_pct": ratios.get("ekleme"), "update_pct": ratios.get("guncelleme"),
        }
        values = defaultdict(list)
        for observed in observations:
            if observed["gain_pct"] is not None:
                key = observed["scope"], observed["metric"], observed["statistic"]
                values[key].append(observed["gain_pct"])
        targets = {}
        for (scope, name, statistic), gains in values.items():
            gain = median(gains)
            targets[f"{scope}/{name}/{statistic}"] = {"gain_pct": gain, "label": label(gain, threshold), "attempt_support": len(gains)}
        material = [targets[key]["label"] for key in ("tum/client_elapsed_us/median", "okuma/client_elapsed_us/median",
                    "ekleme/client_elapsed_us/median", "guncelleme/client_elapsed_us/median", "tum/throughput/total") if key in targets]
        outcome = {"metrics": targets, "has_performance_loss": "performans_kaybı" in material if material else None}
        grouping = {"candidate_family": row["family"], "source_family": row["database_name"].casefold(),
                    "candidate_id": row["candidate_id"], "protocol_id": protocol,
                    "attempt_ids": sorted({metric["experiment_id"] for metric in observations})}
        yield f"{protocol}:{condition}", features, outcome, grouping


def split_evidence(families):
    """Küçük aday kataloglarında iki sınıfın her iki tarafta bulunabildiğini denetler."""
    active = {group: counts for group, counts in families.items() if counts}
    labels = set().union(*(counts.keys() for counts in active.values()))
    support = {label_: sum(label_ in counts for counts in active.values()) for label_ in sorted(labels)}
    reason = None
    witness = None
    if len(active) < 2 or len(labels) < 2:
        reason = "İki aday ailesi ve iki gözlenen sınıf gerekli."
    elif min(support.values()) < 2:
        reason = "En az bir sınıf tek aday ailesine bağlı."
    elif len(active) > 12:
        reason = "Sınıf desteği var. Bu denetim büyük katalogda bölüm aramıyor."
    else:
        groups = sorted(active)
        for size in range(1, len(groups) // 2 + 1):
            for test in combinations(groups, size):
                train = [group for group in groups if group not in test]
                if all(set().union(*(active[group].keys() for group in side)) == labels for side in (test, train)):
                    witness = {"train_families": train, "test_families": list(test)}
                    break
            if witness is not None:
                break
        if witness is None:
            reason = "Aileleri ayırarak her iki tarafa bütün sınıflar yerleştirilemiyor."
    return {"families_by_class": support, "class_preserving_disjoint_split": witness, "limitation": reason}


def quality(db, policy_id):
    selected = policy(db, policy_id)
    report = {"policy": selected, "unique_candidates": db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0],
              "event_counts": {row[0]: row[1] for row in db.execute("SELECT kind, COUNT(*) FROM non_training_events GROUP BY kind")},
              "protocols": {}}
    for name, in db.execute("SELECT protocol_id FROM protocols ORDER BY protocol_id"):
        rows = list(training_rows(db, name, policy_id))
        classes = {"global_median": Counter(), "throughput": Counter(), "any_loss": Counter()}
        grouped = {key: defaultdict(Counter) for key in classes}
        missing = Counter()
        for _, before, after, groups in rows:
            missing.update(field for field, value in before.items() if value is None)
            labels = {"global_median": after["metrics"].get("tum/client_elapsed_us/median", {}).get("label"),
                      "throughput": after["metrics"].get("tum/throughput/total", {}).get("label"),
                      "any_loss": ("kayıp" if after["has_performance_loss"] else "kayıp_yok") if after["has_performance_loss"] is not None else None}
            for key, text in labels.items():
                classes[key][text or "ölçülmedi"] += 1
                if text is not None:
                    grouped[key][groups["candidate_family"]][text] += 1
        report["protocols"][name] = {
            "condition_count": db.execute("SELECT COUNT(*) FROM conditions WHERE protocol_id=?", (name,)).fetchone()[0],
            "usable_condition_count": len(rows),
            "candidate_families": sorted({row[3]["candidate_family"] for row in rows}),
            "attempt_status_counts": dict(db.execute("SELECT status,COUNT(*) FROM experiments WHERE protocol_id=? GROUP BY status", (name,)).fetchall()),
            "missing_pre_features": dict(missing), "class_counts": {key: dict(counts) for key, counts in classes.items()},
            "group_split": {key: split_evidence(families) for key, families in grouped.items()},
        }
    return report


def export(db, directory, protocol, policy_id):
    selected = policy(db, policy_id)
    protocol_row = db.execute("SELECT * FROM protocols WHERE protocol_id=?", (protocol,)).fetchone()
    if protocol_row is None:
        raise ValueError("Protokol tanınmıyor.")
    rows = list(training_rows(db, protocol, policy_id))
    directory.mkdir(parents=True, exist_ok=False)
    for offset, name in enumerate(("features", "targets", "groups"), start=1):
        with (directory / f"{name}.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
            for row in rows:
                stream.write(canonical({"row_id": row[0], name: row[offset]}) + "\n")
    manifest = {"protocol": dict(protocol_row), "policy": selected, "condition_rows": len(rows),
                "source_attempts": sum(len(row[3]["attempt_ids"]) for row in rows),
                "warning": "Araştırma dışa aktarımı. Protokoller birlikte eğitim örneği olarak kullanılmamalı."}
    (directory / "manifest.json").write_text(canonical(manifest) + "\n", encoding="utf-8")
    return manifest
