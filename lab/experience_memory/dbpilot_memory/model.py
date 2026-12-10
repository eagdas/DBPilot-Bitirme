from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite


SCIENTIFIC_ROLLBACK = "s5b-phase-mixed-rollback-v1"
SCIENTIFIC_COMMIT = "s5b-phase-commit-pilot-v1"
SCIENTIFIC_POLICY = "s5b-practical-5pct-v1"
SCIENTIFIC_ALGORITHM = "paired-log-bootstrap95-v1"

PROTOCOLS = {
    "s3b-sequential-dmv-v1": ("3B", "Ayrı sorgu çiftleri", "İfade başına DMV, geri alma"),
    "s4a-sequential-dmv-v1": ("4A", "AdventureWorks üzerinde ayrı sorgu çiftleri", "İfade başına DMV, geri alma"),
    "s4b-mixed-dmv-v1": ("4B", "Eşzamanlı karma iş yükü, dalga bariyeri", "İfade başına DMV, geri alma"),
    "s5a-read-mixed-paired-light-v1": ("5A", "Yoğun okuma, dengeli uzun blok çiftleri", "İfade başına DMV yok, geri alma"),
    SCIENTIFIC_ROLLBACK: ("5B", "AB/BA blokları, ortak işlem planı", "Faz düzeyi sayaçlar, geri alma"),
    SCIENTIFIC_COMMIT: ("5B", "Kalıcı işlem pilotu, geri yüklemeyle sıfırlama", "Faz düzeyi sayaçlar, COMMIT"),
}

FINAL = "tamamlandı"
STATUSES = {FINAL, "altyapı_hatası", "ölçüm_hatası", "sql_hatası", "güvenlik_engeli", "eksik"}
METRIC_UNITS = {
    "engine_elapsed_us": "us", "client_elapsed_us": "us", "cpu_us": "us", "cpu_total_us": "us",
    "logical_reads": "page", "logical_writes": "page", "physical_reads": "page",
    "throughput": "call/s", "elapsed_s": "s", "lock_wait_ms": "ms", "lock_wait_count": "count",
    "timeout_count": "count", "operations_succeeded": "count",
    "begin_us": "us", "commit_us": "us", "rollback_us": "us",
    "phase_cpu_ms": "ms", "phase_logical_reads": "page", "phase_physical_reads": "page",
    # Ham 5B anahtarı sabit. SQL Server writes değeri tamponda kirli sayfa işaretlemelerini sayar.
    "phase_physical_writes": "dirty_page_mark", "phase_wait_ms": "ms", "phase_lock_wait_ms": "ms", "phase_lock_wait_count": "count",
}
HIGHER_IS_BETTER = {"throughput", "operations_succeeded"}
DEFAULT_POLICY = "v1-5pct"
LABEL_ALGORITHM = "directional-threshold-v1"


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def digest(data):
    return sha256(canonical(data).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Candidate:
    database: str
    schema: str
    table: str
    keys: tuple[str, ...]
    include: tuple[str, ...]

    @property
    def id(self):
        return digest([self.database.casefold(), self.schema.casefold(), self.table.casefold(),
                       [value.casefold() for value in self.keys], sorted(value.casefold() for value in self.include)])

    @property
    def family(self):
        return ".".join(value.casefold() for value in (self.database, self.schema, self.table, self.keys[0]))


@dataclass(frozen=True)
class Metric:
    scope: str
    name: str
    statistic: str
    baseline: float
    candidate: float
    baseline_n: int | None = None
    candidate_n: int | None = None

    def __post_init__(self):
        if self.name not in METRIC_UNITS or any(
            not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value) or value < 0
            for value in (self.baseline, self.candidate)
        ):
            raise ValueError(f"Geçersiz ölçüm: {self.scope}/{self.name}/{self.statistic}")

    @property
    def gain_pct(self):
        if self.baseline == 0:
            return None
        direction = 1 if self.name in HIGHER_IS_BETTER else -1
        return direction * (self.candidate - self.baseline) * 100 / self.baseline


@dataclass(frozen=True)
class Evidence:
    path: str
    sha256: str


@dataclass(frozen=True)
class Attempt:
    id: str
    protocol: str
    condition_id: str
    candidate: Candidate
    condition: dict
    before: dict
    reported_status: str
    status: str
    run: dict
    costs: dict
    metrics: tuple[Metric, ...]
    failures: tuple[dict, ...]
    evidence: tuple[Evidence, ...]


def label(gain, threshold):
    if gain is None:
        return None
    if gain >= threshold:
        return "kazanım"
    if gain <= -threshold:
        return "performans_kaybı"
    return "yakın"
