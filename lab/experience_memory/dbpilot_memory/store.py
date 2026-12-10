from contextlib import closing, contextmanager
from dataclasses import asdict
import json
from math import isfinite
from pathlib import Path
import re
import sqlite3

from .model import (DEFAULT_POLICY, FINAL, LABEL_ALGORITHM, METRIC_UNITS, PROTOCOLS, SCIENTIFIC_ALGORITHM,
                    SCIENTIFIC_POLICY, SCIENTIFIC_ROLLBACK, canonical, digest, label)


APPLICATION_ID = 0x4442504D
SCHEMA_VERSION = 1


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        if db.in_transaction:
            db.rollback()
        raise


def assert_identity(db):
    if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
        raise ValueError("Dosya DBPilot deneyim hafızası değil.")
    if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        raise ValueError("Deneyim hafızasının şema sürümü desteklenmiyor.")


def initialize(db):
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    # executescript kendi işlem sınırlarını kullanır. Şema ve kimlik birlikte kaydedilir.
    db.executescript(f"BEGIN IMMEDIATE;\n{schema}\nPRAGMA application_id={APPLICATION_ID};\n"
                     f"PRAGMA user_version={SCHEMA_VERSION};\nCOMMIT;")


@contextmanager
def open_memory(path, *, write=False):
    path = path.resolve()
    new = False
    if write and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb"):
                pass
            new = True
        except FileExistsError:
            pass
    if not new:
        # Bir DBPilot metadata dosyası verilse bile ona yazma modu açılmaz.
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as probe:
            assert_identity(probe)
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True, isolation_level=None, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if new:
            initialize(db)
        assert_identity(db)
        yield db


def register_policy(db, policy_id, threshold, note, *, algorithm=LABEL_ALGORITHM):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", policy_id) or not isfinite(threshold) or not 0 < threshold <= 100:
        raise ValueError("Politika kimliği veya yüzdesi geçersiz.")
    old = db.execute("SELECT algorithm, threshold_pct, note FROM label_policies WHERE policy_id=?", (policy_id,)).fetchone()
    values = algorithm, threshold, note
    if old is not None and tuple(old) != values:
        raise ValueError("Politika değişmez. Farklı eşik veya açıklama için yeni sürüm kullanın.")
    db.execute("INSERT INTO label_policies VALUES (?, ?, ?, ?) ON CONFLICT(policy_id) DO NOTHING", (policy_id, *values))


def materialize_labels(db):
    for policy, threshold in db.execute("SELECT policy_id, threshold_pct FROM label_policies WHERE algorithm=?", (LABEL_ALGORITHM,)):
        records = db.execute("""
            SELECT r.experiment_id, r.scope, r.metric, r.statistic, r.gain_pct
            FROM results_after r JOIN experiments e USING (experiment_id)
            WHERE e.status=? AND r.gain_pct IS NOT NULL
            AND COALESCE(json_extract(e.bookkeeping_json,'$.training_eligible'),1)=1
        """, (FINAL,))
        db.executemany("INSERT INTO labels VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                       ((policy, experiment, scope, metric, statistic, label(gain, threshold))
                        for experiment, scope, metric, statistic, gain in records))


def add_policy(db, policy_id, threshold, note):
    with transaction(db):
        register_policy(db, policy_id, threshold, note)
        materialize_labels(db)


def save_attempt(db, attempt):
    structured = asdict(attempt)
    structured.pop("evidence")
    fingerprint = digest(structured)
    saved = db.execute("SELECT semantic_sha256 FROM experiments WHERE experiment_id=?", (attempt.id,)).fetchone()
    if saved is not None and saved[0] != fingerprint:
        raise ValueError(f"Aynı deney kimliğinin içeriği farklı: {attempt.id}")
    candidate = attempt.candidate
    if saved is None:
        db.execute("INSERT INTO candidates VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(candidate_id) DO NOTHING",
                   (candidate.id, candidate.database, candidate.schema, candidate.table, canonical(candidate.keys),
                    canonical(sorted(candidate.include)), candidate.family))
        design = canonical(attempt.condition)
        same = db.execute("SELECT candidate_id, design_json FROM conditions WHERE protocol_id=? AND condition_id=?",
                          (attempt.protocol, attempt.condition_id)).fetchone()
        if same is not None and tuple(same) != (candidate.id, design):
            raise ValueError(f"Koşul kimliği farklı başlangıç özellikleriyle yeniden kullanıldı: {attempt.condition_id}")
        db.execute("INSERT INTO conditions VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                   (attempt.protocol, attempt.condition_id, candidate.id, attempt.condition["volume"],
                    attempt.condition["workload"], attempt.condition["clients"], design))
        db.execute("INSERT INTO experiments VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (attempt.id, attempt.protocol, attempt.condition_id, attempt.status, attempt.reported_status,
                    fingerprint, canonical(attempt.run)))
        db.execute("INSERT INTO features_before VALUES (?, ?, ?, ?, ?)",
                   (attempt.id, attempt.before["candidate_name"], attempt.before["candidate_origin"],
                    attempt.before["estimated_impact_pct"], canonical(attempt.before)))
        if attempt.costs:
            db.execute("INSERT INTO costs_after VALUES (?, ?)", (attempt.id, canonical(attempt.costs)))
        db.executemany("INSERT INTO results_after VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       ((attempt.id, item.scope, item.name, item.statistic, METRIC_UNITS[item.name], item.baseline,
                         item.candidate, item.baseline_n, item.candidate_n, item.gain_pct) for item in attempt.metrics))
        db.executemany("INSERT INTO failures VALUES (?, ?, ?, ?, ?, ?)",
                       ((attempt.id, number, issue.get("status") or attempt.status, issue.get("sqlstate"),
                         int(bool(issue.get("timeout"))), canonical(issue)) for number, issue in enumerate(attempt.failures, 1)))
    db.executemany("INSERT INTO evidence VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                   ((attempt.id, source.path, source.sha256) for source in attempt.evidence))
    return saved is None


def import_records(db, attempts, events):
    with transaction(db):
        db.executemany("INSERT INTO protocols VALUES (?, ?, ?, ?) ON CONFLICT(protocol_id) DO NOTHING",
                       ((key, *details) for key, details in PROTOCOLS.items()))
        register_policy(db, DEFAULT_POLICY, 5.0, "Aşama 4B ile uyumlu, her metrik için yönlü yüzde eşiği.")
        if any(protocol == SCIENTIFIC_ROLLBACK for protocol, *_ in events):
            register_policy(db, SCIENTIFIC_POLICY, 5.0,
                            "Sekiz veya daha çok blok, eşleştirilmiş %95 aralık, ±%5 pratik eşik. Yalnız araştırma kanıtı.",
                            algorithm=SCIENTIFIC_ALGORITHM)
        inserted = sum(save_attempt(db, attempt) for attempt in attempts)
        db.executemany("INSERT INTO non_training_events VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(event_id) DO NOTHING",
                       ((digest([protocol, kind, source.path, source.sha256, body]), protocol, kind,
                         source.path, source.sha256, canonical(body)) for protocol, kind, source, body in events))
        materialize_labels(db)
    return {"inserted_experiments": inserted, "replayed_experiments": len(attempts) - inserted,
            "event_inputs": len(events)}


def search(db, *, protocol=None, database=None, table=None, key_columns=None, include_columns=None, volume=None,
           workload=None, clients=None, status=None, with_details=False):
    filters = {"c.protocol_id": protocol, "i.database_name": database, "i.table_name": table,
               "c.volume": volume, "c.workload": workload, "c.clients": clients, "e.status": status}
    clauses = [f"{column}=?" for column, value in filters.items() if value is not None]
    arguments = [value for value in filters.values() if value is not None]
    if key_columns is not None:
        clauses.append("i.keys_json=? COLLATE NOCASE")
        arguments.append(canonical(key_columns))
    if include_columns is not None:
        clauses.append("i.include_json=? COLLATE NOCASE")
        arguments.append(canonical(sorted(include_columns)))
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    rows = db.execute(f"""
        SELECT e.experiment_id,e.protocol_id,e.condition_id,e.status,e.reported_status,
               i.database_name,i.schema_name,i.table_name,i.family,i.keys_json,i.include_json,
               c.volume,c.workload,c.clients,f.candidate_name,f.estimated_impact_pct
        FROM experiments e JOIN conditions c USING(protocol_id,condition_id)
        JOIN candidates i USING(candidate_id) JOIN features_before f USING(experiment_id)
        {where} ORDER BY e.protocol_id,e.condition_id,e.experiment_id
    """, arguments)
    matches = [dict(row) for row in rows]
    if with_details:
        for row in matches:
            bookkeeping = db.execute("SELECT bookkeeping_json FROM experiments WHERE experiment_id=?",
                                     (row["experiment_id"],)).fetchone()[0]
            row["bookkeeping"] = json.loads(bookkeeping)
            for name, query in (
                ("results_after", "SELECT * FROM results_after WHERE experiment_id=? ORDER BY scope,metric,statistic"),
                ("failures", "SELECT * FROM failures WHERE experiment_id=? ORDER BY serial"),
                ("labels", "SELECT * FROM labels WHERE experiment_id=? ORDER BY policy_id,scope,metric,statistic"),
            ):
                row[name] = [dict(item) for item in db.execute(query, (row["experiment_id"],))]
    return matches
