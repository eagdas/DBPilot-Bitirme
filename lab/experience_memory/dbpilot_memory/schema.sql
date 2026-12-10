CREATE TABLE protocols (
    protocol_id TEXT PRIMARY KEY,
    stage TEXT NOT NULL,
    design TEXT NOT NULL,
    instrumentation TEXT NOT NULL
) STRICT;

CREATE TABLE candidates (
    candidate_id TEXT PRIMARY KEY,
    database_name TEXT NOT NULL,
    schema_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    keys_json TEXT NOT NULL CHECK (json_valid(keys_json)),
    include_json TEXT NOT NULL CHECK (json_valid(include_json)),
    family TEXT NOT NULL
) STRICT;

CREATE TABLE conditions (
    protocol_id TEXT NOT NULL REFERENCES protocols,
    condition_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL REFERENCES candidates,
    volume TEXT,
    workload TEXT NOT NULL,
    clients INTEGER NOT NULL CHECK (clients > 0),
    design_json TEXT NOT NULL CHECK (json_valid(design_json)),
    PRIMARY KEY (protocol_id, condition_id)
) STRICT;

CREATE TABLE experiments (
    experiment_id TEXT PRIMARY KEY,
    protocol_id TEXT NOT NULL,
    condition_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('tamamlandı','altyapı_hatası','ölçüm_hatası','sql_hatası','güvenlik_engeli','eksik')),
    reported_status TEXT NOT NULL,
    semantic_sha256 TEXT NOT NULL,
    bookkeeping_json TEXT NOT NULL CHECK (json_valid(bookkeeping_json)),
    FOREIGN KEY (protocol_id, condition_id) REFERENCES conditions
) STRICT;

CREATE TABLE features_before (
    experiment_id TEXT PRIMARY KEY REFERENCES experiments,
    candidate_name TEXT NOT NULL,
    candidate_origin TEXT,
    estimated_impact_pct REAL CHECK (estimated_impact_pct BETWEEN 0 AND 100),
    body_json TEXT NOT NULL CHECK (json_valid(body_json))
) STRICT;

CREATE TABLE costs_after (
    experiment_id TEXT PRIMARY KEY REFERENCES experiments,
    body_json TEXT NOT NULL CHECK (json_valid(body_json))
) STRICT;

CREATE TABLE results_after (
    experiment_id TEXT NOT NULL REFERENCES experiments,
    scope TEXT NOT NULL,
    metric TEXT NOT NULL,
    statistic TEXT NOT NULL,
    unit TEXT NOT NULL,
    baseline REAL NOT NULL CHECK (baseline >= 0),
    candidate REAL NOT NULL CHECK (candidate >= 0),
    baseline_n INTEGER CHECK (baseline_n > 0),
    candidate_n INTEGER CHECK (candidate_n > 0),
    gain_pct REAL,
    PRIMARY KEY (experiment_id, scope, metric, statistic)
) STRICT;

CREATE TABLE failures (
    experiment_id TEXT NOT NULL REFERENCES experiments,
    serial INTEGER NOT NULL,
    category TEXT NOT NULL,
    sqlstate TEXT,
    timeout INTEGER NOT NULL CHECK (timeout IN (0, 1)),
    detail_json TEXT NOT NULL CHECK (json_valid(detail_json)),
    PRIMARY KEY (experiment_id, serial)
) STRICT;

CREATE TABLE evidence (
    experiment_id TEXT NOT NULL REFERENCES experiments,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    PRIMARY KEY (experiment_id, path, sha256)
) STRICT;

CREATE TABLE non_training_events (
    event_id TEXT PRIMARY KEY,
    protocol_id TEXT REFERENCES protocols,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    body_json TEXT NOT NULL CHECK (json_valid(body_json))
) STRICT;

CREATE TABLE label_policies (
    policy_id TEXT PRIMARY KEY,
    algorithm TEXT NOT NULL,
    threshold_pct REAL NOT NULL CHECK (threshold_pct > 0 AND threshold_pct <= 100),
    note TEXT NOT NULL
) STRICT;

CREATE TABLE labels (
    policy_id TEXT NOT NULL REFERENCES label_policies,
    experiment_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    metric TEXT NOT NULL,
    statistic TEXT NOT NULL,
    label TEXT NOT NULL CHECK (label IN ('kazanım','yakın','performans_kaybı')),
    PRIMARY KEY (policy_id, experiment_id, scope, metric, statistic),
    FOREIGN KEY (experiment_id, scope, metric, statistic) REFERENCES results_after
) STRICT;

CREATE INDEX conditions_filter ON conditions(candidate_id, volume, workload, clients);
CREATE INDEX experiments_condition ON experiments(protocol_id, condition_id, status);
CREATE INDEX candidates_family ON candidates(database_name, table_name, family);
