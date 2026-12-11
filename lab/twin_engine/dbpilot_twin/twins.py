from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time
from decimal import Decimal
from hashlib import sha256
import json
import ntpath
from time import perf_counter_ns

from .profiles import ADVENTUREWORKS, require_profile
from .profiles.lab import LAB, LAB_TABLES
from .profiles.model import identifier
from .safety import (
    CONFIRM_TWINS, CROSSOVER_TWINS, DATASET_PROPERTY, EXPRESS_PILOT_TWINS, FIXED_WINDOW_TWINS, OWNER_PROPERTY,
    RELIABILITY_TWINS, SCENARIO_TWINS, SCIENCE_TWINS,
    STABILITY_TWINS, RestoreBlocked, SafetyError, Target, execute, lab_file,
    literal, owner_marker, require_context, require_owner, require_twin, rows, value,
)


@dataclass(frozen=True)
class Snapshot:
    rows: dict
    schema: tuple
    indexes: tuple
    settings: tuple

    def export(self):
        return asdict(self)


def encode(value_):
    if isinstance(value_, (datetime, date, time)):
        return value_.isoformat()
    if isinstance(value_, Decimal):
        return format(value_, "f")
    if isinstance(value_, bytes):
        return value_.hex()
    raise TypeError(type(value_).__name__)


def dataset_tables(connection, profile):
    if profile is LAB:
        version = value(connection, """
            SELECT TRY_CONVERT(int, value) FROM sys.extended_properties
            WHERE class=0 AND name=?
            """, DATASET_PROPERTY)
        if version != 1:
            raise SafetyError("Sürüm 1 sentetik laboratuvar işareti bulunamadı.")
        return [("dbo", name, keys) for name, keys in LAB_TABLES.items()]

    if profile is not ADVENTUREWORKS or value(connection, "SELECT OBJECT_ID(N'dbo.AWBuildVersion', N'U')") is None:
        raise SafetyError("AdventureWorks2022 şema işareti bulunamadı.")
    if value(connection, "SELECT [Database Version] FROM dbo.AWBuildVersion") != "15.0.4280.7":
        raise SafetyError("AdventureWorks örnek veri sürümü doğrulanamadı.")
    tables = {}
    for schema, name, key in rows(connection, """
        SELECT s.name,t.name,c.name FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id
        LEFT JOIN sys.indexes i ON i.object_id=t.object_id AND i.is_primary_key=1
        LEFT JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id AND k.key_ordinal>0
        LEFT JOIN sys.columns c ON c.object_id=k.object_id AND c.column_id=k.column_id
        WHERE t.is_ms_shipped=0 ORDER BY s.name,t.name,k.key_ordinal
        """):
        if key is None:
            raise SafetyError(f"{schema}.{name} için kararlı birincil anahtar sırası bulunamadı.")
        tables.setdefault((schema, name), []).append(key)
    if ("Sales", "SalesOrderHeader") not in tables:
        raise SafetyError("AdventureWorks sipariş şeması doğrulanamadı.")
    return [(schema, name, keys) for (schema, name), keys in tables.items()]


def snapshot(connection, target, profile=LAB, *, clustered_scan=False):
    require_profile(profile)
    allowed = (profile.source, *profile.twins, *SCENARIO_TWINS[profile.source], *SCIENCE_TWINS[profile.source],
               *STABILITY_TWINS[profile.source], *CROSSOVER_TWINS[profile.source])
    if profile is LAB:
        allowed += (*CONFIRM_TWINS, *RELIABILITY_TWINS, *FIXED_WINDOW_TWINS, *EXPRESS_PILOT_TWINS)
    if not isinstance(target, Target) or target not in allowed:
        raise SafetyError("Veritabanı seçilen veri profiline ait değil.")
    if clustered_scan and target not in (*FIXED_WINDOW_TWINS, *EXPRESS_PILOT_TWINS):
        raise SafetyError("Zorlanmış tarama yalnızca sabit pencere ikizlerinde kullanılabilir.")
    require_context(connection, target)
    tables = dataset_tables(connection, profile)

    counts = {}
    schema = []
    indexes = []
    for schema_name, name, keys in tables:
        table = name if profile is LAB else f"{schema_name}.{name}"
        table_name = f"{identifier(schema_name)}.{identifier(name)}"
        columns = rows(connection, """
            SELECT c.column_id, c.name, TYPE_NAME(c.user_type_id), c.max_length,
                   c.precision, c.scale, c.is_nullable, c.collation_name,
                   c.is_identity, c.is_computed, dc.definition, cc.definition
            FROM sys.columns c
            LEFT JOIN sys.default_constraints dc ON c.default_object_id = dc.object_id
            LEFT JOIN sys.computed_columns cc ON cc.object_id = c.object_id AND cc.column_id = c.column_id
            WHERE c.object_id = OBJECT_ID(?) ORDER BY c.column_id
            """, table_name)
        schema.extend((table, *tuple(row)) for row in columns)
        schema.extend((table, "CHECK", *tuple(row)) for row in rows(connection, """
            SELECT name, definition, is_disabled, is_not_trusted FROM sys.check_constraints
            WHERE parent_object_id=OBJECT_ID(?) ORDER BY name
            """, table_name))
        schema.extend((table, "FK", *tuple(row)) for row in rows(connection, """
            SELECT f.name, fc.constraint_column_id, COL_NAME(fc.parent_object_id, fc.parent_column_id),
                   OBJECT_SCHEMA_NAME(f.referenced_object_id), OBJECT_NAME(f.referenced_object_id),
                   COL_NAME(fc.referenced_object_id, fc.referenced_column_id),
                   f.delete_referential_action, f.update_referential_action, f.is_disabled, f.is_not_trusted
            FROM sys.foreign_keys f JOIN sys.foreign_key_columns fc ON f.object_id=fc.constraint_object_id
            WHERE f.parent_object_id=OBJECT_ID(?) ORDER BY f.name, fc.constraint_column_id
            """, table_name))
        indexes.extend((table, *tuple(row)) for row in rows(connection, """
            SELECT i.name, i.type, i.is_unique, i.is_primary_key, i.is_unique_constraint,
                   i.is_disabled, i.filter_definition, ic.key_ordinal, ic.index_column_id,
                   COL_NAME(ic.object_id, ic.column_id), ic.is_included_column, ic.is_descending_key
            FROM sys.indexes i LEFT JOIN sys.index_columns ic
                 ON i.object_id=ic.object_id AND i.index_id=ic.index_id
            WHERE i.object_id=OBJECT_ID(?) ORDER BY i.name, ic.index_column_id
            """, table_name))
        if profile is ADVENTUREWORKS:
            schema.extend((table, "IDENTITY", *tuple(row)) for row in rows(connection, """
                SELECT name,CONVERT(nvarchar(128),seed_value),CONVERT(nvarchar(128),increment_value),
                       CONVERT(nvarchar(128),last_value),is_not_for_replication
                FROM sys.identity_columns WHERE object_id=OBJECT_ID(?) ORDER BY column_id
                """, table_name))
            schema.extend((table, "TRIGGER", *tuple(row)) for row in rows(connection, """
                SELECT name,is_disabled,is_instead_of_trigger,OBJECT_DEFINITION(object_id)
                FROM sys.triggers WHERE parent_id=OBJECT_ID(?) ORDER BY name
                """, table_name))
        digest = sha256()
        count = 0
        projection = ", ".join(
            f"CONVERT(varbinary(max),{identifier(column)})" if datatype in {"geography", "geometry", "hierarchyid"}
            else identifier(column) for _, column, datatype, *_ in columns
        )
        with closing(connection.cursor()) as cursor:
            hint = " WITH (INDEX(1), FORCESCAN)" if clustered_scan else ""
            cursor.execute(f"SELECT {projection} FROM {table_name}{hint} ORDER BY " + ", ".join(map(identifier, keys)))
            while batch := cursor.fetchmany(2048):
                for row in batch:
                    digest.update(json.dumps(tuple(row), ensure_ascii=False, default=encode, separators=(",", ":")).encode("utf-8"))
                    digest.update(b"\n")
                count += len(batch)
        counts[table] = {"count": count, "sha256": digest.hexdigest()}
    settings = tuple(rows(connection, """
        SELECT compatibility_level, collation_name, recovery_model_desc,
               is_auto_create_stats_on, is_auto_update_stats_on, is_read_committed_snapshot_on
        FROM sys.databases WHERE database_id = DB_ID()
        """)[0])
    return Snapshot(counts, tuple(schema), tuple(indexes), settings)


def owner_files(master, target, owner):
    require_twin(target)
    require_context(master, Target.MASTER)
    data, log = rows(master, """
        SELECT CONVERT(nvarchar(4000), SERVERPROPERTY('InstanceDefaultDataPath')),
               CONVERT(nvarchar(4000), SERVERPROPERTY('InstanceDefaultLogPath'))
        """)[0]
    stem = f"{target.value}_{owner[:12]}"
    return {0: lab_file(data, stem + ".mdf"), 1: lab_file(log, stem + "_log.ldf")}


def preflight(lab, master, target, owner):
    destinations = owner_files(master, target, owner)
    status = rows(master, "SELECT state_desc FROM sys.databases WHERE name = ?", target.value)
    if status:
        if status[0][0] != "ONLINE":
            raise SafetyError(f"{target.value} çevrimiçi değil. Geri yükleme yapılmadı.")
        with lab.session(target) as connection:
            require_owner(connection, target, owner)
        files = rows(master, """
            SELECT type, physical_name FROM sys.master_files WHERE database_id=DB_ID(?)
            """, target.value)
        actual = {kind: ntpath.normcase(ntpath.normpath(path)) for kind, path in files}
        expected = {kind: ntpath.normcase(ntpath.normpath(file)) for kind, file in destinations.items()}
        if len(files) != len(destinations) or actual != expected:
            raise SafetyError(f"{target.value} fiziksel dosyaları deney sahipliğiyle eşleşmiyor.")
    for filename in destinations.values():
        if rows(master, """
            SELECT 1 FROM sys.master_files WHERE physical_name = ? AND DB_NAME(database_id) <> ?
            """, filename, target.value):
            raise SafetyError("Geri yükleme dosyası başka bir veritabanına ait.")
        if not status and value(master, "SELECT file_exists FROM sys.dm_os_file_exists(?)", filename):
            raise SafetyError("Yeni ikiz için ayrılan dosya yolu zaten mevcut.")
    return destinations, bool(status)


def named_rows(connection, statement):
    with closing(connection.cursor()) as cursor:
        cursor.execute(statement)
        columns = [column[0].lower() for column in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def restore_sessions(master, target):
    require_twin(target)
    fields = ("session_id", "application_name", "client_pid", "connect_time", "login_time", "open_transactions", "status")
    records = rows(master, """
        SELECT s.session_id,s.program_name,s.host_process_id,c.connect_time,s.login_time,s.open_transaction_count,s.status
        FROM sys.dm_exec_sessions s OUTER APPLY (
            SELECT TOP(1) con.connect_time FROM sys.dm_exec_connections con WHERE con.session_id=s.session_id
            ORDER BY con.connect_time
        ) c WHERE s.database_id=DB_ID(?) AND s.is_user_process=1 ORDER BY s.session_id
    """, target.value)
    return [dict(zip(fields, row, strict=True)) for row in records]


def restore_twin(lab, master, target, owner, backup, logical):
    require_twin(target)
    destinations, existing = preflight(lab, master, target, owner)
    if existing and value(master, """
        SELECT COUNT(*) FROM sys.dm_exec_sessions
        WHERE database_id = DB_ID(?) AND is_user_process = 1
        """, target.value):
        try:
            sessions = restore_sessions(master, target)
        except Exception as error:
            sessions = [{"diagnostic_error": str(error)}]
        raise RestoreBlocked(target, sessions)
    options = ", REPLACE" if existing else ""
    try:
        execute(master, (
            f"RESTORE DATABASE [{target.value}] FROM DISK = {literal(backup)} WITH "
            f"MOVE {literal(logical['D'])} TO {literal(destinations[0])}, "
            f"MOVE {literal(logical['L'])} TO {literal(destinations[1])}, CHECKSUM, RECOVERY{options};"
        ))
    except Exception as error:
        if existing and "(3101)" in str(error):
            try:
                sessions = restore_sessions(master, target)
            except Exception as inspection:
                sessions = [{"diagnostic_error": str(inspection)}]
            raise RestoreBlocked(target, sessions) from error
        raise
    with lab.session(target) as connection:
        require_context(connection, target)
        execute(connection, "EXEC sys.sp_addextendedproperty @name=?, @value=?",
                OWNER_PROPERTY, owner_marker(owner, target))
        require_owner(connection, target, owner)
    return "üzerine_geri_yüklendi" if existing else "oluşturuldu"


def prepare(lab, master, owner, run_id, record, profile=LAB, *, scenario=False, confirmation=False, scientific=False,
            stability=False, crossover=False, reliability=False, fixed_window=False, express_pilot=False):
    require_profile(profile)
    if sum((scenario, confirmation, scientific, stability, crossover, reliability, fixed_window, express_pilot)) > 1:
        raise SafetyError("Bir hazırlıkta yalnız bir ikiz çifti seçilebilir.")
    if confirmation and (scenario or profile is not LAB):
        raise SafetyError("Doğrulama ikizleri yalnızca DBPilot_Lab profiline ayrılmıştır.")
    targets = SCENARIO_TWINS[profile.source] if scenario else profile.twins
    if confirmation:
        targets = CONFIRM_TWINS
    if scientific:
        targets = SCIENCE_TWINS[profile.source]
    if stability:
        targets = STABILITY_TWINS[profile.source]
    if crossover:
        targets = CROSSOVER_TWINS[profile.source]
    if reliability:
        if profile is not LAB:
            raise SafetyError("5B.3 yalnız sentetik kaynak profiline izin verir.")
        targets = RELIABILITY_TWINS
    if fixed_window:
        if profile is not LAB:
            raise SafetyError("Sabit pencere deneyi yalnız sentetik kaynak profiline izin verir.")
        targets = FIXED_WINDOW_TWINS
    if express_pilot:
        if profile is not LAB:
            raise SafetyError("Express pilotu yalnız sentetik kaynak profiline izin verir.")
        targets = EXPRESS_PILOT_TWINS
    record["stage"] = "kaynak_doğrulaması"
    with lab.session(profile.source) as connection:
        source = snapshot(connection, profile.source, profile)
    if any(row[1] == profile.index.name for row in source.indexes):
        raise SafetyError("Kaynak veritabanında deney indeksi zaten mevcut.")
    record["source_before"] = source.export()
    for target in targets:
        preflight(lab, master, target, owner)

    directory = value(master, "SELECT CONVERT(nvarchar(4000), SERVERPROPERTY('InstanceDefaultBackupPath'))")
    backup = lab_file(directory, f"DBPilotTwin_{run_id}.bak")
    require_context(master, Target.MASTER)
    master.timeout = 120
    record["stage"] = "yedekleme"
    execute(master, f"BACKUP DATABASE {identifier(profile.source.value)} TO DISK = {literal(backup)} WITH COPY_ONLY, CHECKSUM;")
    record["backup"] = {"file": backup, "copy_only": True, "checksum": True}
    header = named_rows(master, f"RESTORE HEADERONLY FROM DISK = {literal(backup)}")
    if len(header) != 1 or any(
        header[0][field] != expected for field, expected in (
            ("databasename", profile.source.value), ("backuptype", 1),
            ("iscopyonly", True), ("hasbackupchecksums", True),
        )
    ):
        raise SafetyError("Tam yedeğin kaynağı, türü veya sağlama toplamı doğrulanamadı.")
    execute(master, f"RESTORE VERIFYONLY FROM DISK = {literal(backup)} WITH CHECKSUM;")
    record["backup"]["verified"] = True
    files = named_rows(master, f"RESTORE FILELISTONLY FROM DISK = {literal(backup)}")
    logical = {file["type"]: file["logicalname"] for file in files}
    if len(files) != 2 or set(logical) != {"D", "L"}:
        raise SafetyError("Bu prototip yalnızca bir veri dosyası ve bir günlük dosyası destekler.")

    record["restore"] = {}
    record["initial"] = {}
    for target in targets:
        record["stage"] = f"geri_yükleme/{target.value}"
        record["restore"][target.value] = restore_twin(lab, master, target, owner, backup, logical)
        record["stage"] = f"eşdeğerlik/{target.value}"
        with lab.session(target) as connection:
            restored = snapshot(connection, target, profile)
        record["initial"][target.value] = restored.export()
        if source != restored:
            raise SafetyError(f"{target.value} veri, şema, ayar veya indeks açısından kaynakla eşleşmiyor.")
    record["equivalent_before_index"] = True
    master.timeout = lab.timeout
    return source


def create_candidate_index(connection, target, owner, profile=LAB):
    require_profile(profile)
    if target is not profile.twins[1]:
        raise SafetyError("İndeks yalnızca Candidate kopyasında oluşturulabilir.")
    return build_index(connection, target, owner, profile.index)


def build_index(connection, target, owner, index):
    if not isinstance(target, Target) or target not in (LAB.twins[1], ADVENTUREWORKS.twins[1],
        CONFIRM_TWINS[1], SCENARIO_TWINS[LAB.source][1], SCENARIO_TWINS[ADVENTUREWORKS.source][1],
        SCIENCE_TWINS[LAB.source][1], SCIENCE_TWINS[ADVENTUREWORKS.source][1],
        STABILITY_TWINS[LAB.source][1], STABILITY_TWINS[ADVENTUREWORKS.source][1], RELIABILITY_TWINS[1],
        FIXED_WINDOW_TWINS[1]):
        raise SafetyError("İndeks yalnızca izinli Candidate kopyasında oluşturulabilir.")
    require_owner(connection, target, owner)
    started = perf_counter_ns()
    execute(connection, index.sql)
    elapsed_ms = (perf_counter_ns() - started) / 1_000_000
    used, reserved = rows(connection, """
        SELECT SUM(p.used_page_count)*8192, SUM(p.reserved_page_count)*8192
        FROM sys.dm_db_partition_stats p
        JOIN sys.indexes i ON p.object_id=i.object_id AND p.index_id=i.index_id
        WHERE p.object_id=OBJECT_ID(?) AND i.name=?
        """, index.qualified_table, index.name)[0]
    if used is None or reserved is None:
        raise SafetyError("Aday indeksin fiziksel boyutu okunamadı.")
    return {"create_client_ms": elapsed_ms, "used_bytes": used, "reserved_bytes": reserved}


def verify_index_delta(candidate, original, index, profile):
    name = index.table if profile is LAB else f"{index.schema}.{index.table}"
    added = [row for row in candidate.indexes if row[:2] == (name, index.name)]
    keys = tuple(row[10] for row in sorted(added, key=lambda row: row[8]) if row[8] > 0)
    include = tuple(row[10] for row in added if row[11])
    remaining = tuple(row for row in candidate.indexes if row[:2] != (name, index.name))
    if keys != index.keys or set(include) != set(index.include) or replace(candidate, indexes=remaining) != original:
        raise SafetyError("Candidate veri, şema veya beklenen tek indeks farkı doğrulanamadı.")
