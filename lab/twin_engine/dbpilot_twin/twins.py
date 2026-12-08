from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import json
import ntpath
from time import perf_counter_ns

from .safety import (
    DATASET_PROPERTY, OWNER_PROPERTY, TWINS, SafetyError, Target, execute, lab_file,
    literal, owner_marker, require_context, require_owner, require_twin, rows, value,
)


INDEX = "IX_Orders_CustomerId_OrderDate"
INDEX_DDL = f"CREATE INDEX {INDEX} ON dbo.Orders (CustomerId, OrderDate);"
TABLES = {
    "Customers": ("CustomerId",),
    "Products": ("ProductId",),
    "Orders": ("OrderId",),
    "OrderDetails": ("OrderId", "LineNumber"),
}


@dataclass(frozen=True)
class Snapshot:
    rows: dict
    schema: tuple
    indexes: tuple
    settings: tuple

    def export(self):
        return asdict(self)


def encode(value_):
    if isinstance(value_, (datetime, date)):
        return value_.isoformat()
    if isinstance(value_, Decimal):
        return format(value_, "f")
    raise TypeError(type(value_).__name__)


def snapshot(connection, target):
    require_context(connection, target)
    version = value(connection, """
        SELECT TRY_CONVERT(int, value) FROM sys.extended_properties
        WHERE class = 0 AND name = ?
        """, DATASET_PROPERTY)
    if version != 1:
        raise SafetyError("Sürüm 1 sentetik laboratuvar işareti bulunamadı.")

    counts = {}
    schema = []
    indexes = []
    for table, keys in TABLES.items():
        table_name = "dbo." + table
        schema.extend((table, *tuple(row)) for row in rows(connection, """
            SELECT c.column_id, c.name, TYPE_NAME(c.user_type_id), c.max_length,
                   c.precision, c.scale, c.is_nullable, c.collation_name,
                   c.is_identity, c.is_computed, dc.definition, cc.definition
            FROM sys.columns c
            LEFT JOIN sys.default_constraints dc ON c.default_object_id = dc.object_id
            LEFT JOIN sys.computed_columns cc ON cc.object_id = c.object_id AND cc.column_id = c.column_id
            WHERE c.object_id = OBJECT_ID(?) ORDER BY c.column_id
            """, table_name))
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
        digest = sha256()
        count = 0
        with closing(connection.cursor()) as cursor:
            cursor.execute(f"SELECT * FROM dbo.[{table}] ORDER BY " + ", ".join(f"[{key}]" for key in keys))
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
        actual = {row[0]: ntpath.normcase(ntpath.normpath(row[1])) for row in rows(master, """
            SELECT type, physical_name FROM sys.master_files WHERE database_id=DB_ID(?)
            """, target.value)}
        expected = {kind: ntpath.normcase(ntpath.normpath(file)) for kind, file in destinations.items()}
        if actual != expected:
            raise SafetyError(f"{target.value} fiziksel dosyaları deney sahipliğiyle eşleşmiyor.")
    for filename in destinations.values():
        if rows(master, """
            SELECT 1 FROM sys.master_files WHERE physical_name = ? AND DB_NAME(database_id) <> ?
            """, filename, target.value):
            raise SafetyError("Geri yükleme dosyası başka bir veritabanına ait.")
    return destinations, bool(status)


def named_rows(connection, statement):
    with closing(connection.cursor()) as cursor:
        cursor.execute(statement)
        columns = [column[0].lower() for column in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def restore_twin(lab, master, target, owner, backup, logical):
    require_twin(target)
    destinations, existing = preflight(lab, master, target, owner)
    if existing and value(master, """
        SELECT COUNT(*) FROM sys.dm_exec_sessions
        WHERE database_id = DB_ID(?) AND is_user_process = 1
        """, target.value):
        raise SafetyError(f"{target.value} üzerinde etkin oturum var. Geri yükleme yapılmadı.")
    options = ", REPLACE" if existing else ""
    execute(master, (
        f"RESTORE DATABASE [{target.value}] FROM DISK = {literal(backup)} WITH "
        f"MOVE {literal(logical['D'])} TO {literal(destinations[0])}, "
        f"MOVE {literal(logical['L'])} TO {literal(destinations[1])}, CHECKSUM, RECOVERY{options};"
    ))
    with lab.session(target) as connection:
        require_context(connection, target)
        execute(connection, "EXEC sys.sp_addextendedproperty @name=?, @value=?",
                OWNER_PROPERTY, owner_marker(owner, target))
        require_owner(connection, target, owner)
    return "üzerine_geri_yüklendi" if existing else "oluşturuldu"


def prepare(lab, master, owner, run_id, record):
    record["stage"] = "kaynak_doğrulaması"
    with lab.session(Target.SOURCE) as connection:
        source = snapshot(connection, Target.SOURCE)
    if any(row[1] == INDEX for row in source.indexes):
        raise SafetyError("Kaynak veritabanında deney indeksi zaten mevcut.")
    record["source_before"] = source.export()
    for target in TWINS:
        preflight(lab, master, target, owner)

    directory = value(master, "SELECT CONVERT(nvarchar(4000), SERVERPROPERTY('InstanceDefaultBackupPath'))")
    backup = lab_file(directory, f"DBPilotTwin_{run_id}.bak")
    require_context(master, Target.MASTER)
    master.timeout = 120
    record["stage"] = "yedekleme"
    execute(master, f"BACKUP DATABASE [DBPilot_Lab] TO DISK = {literal(backup)} WITH COPY_ONLY, CHECKSUM;")
    record["backup"] = {"file": backup, "copy_only": True, "checksum": True}
    header = named_rows(master, f"RESTORE HEADERONLY FROM DISK = {literal(backup)}")
    if len(header) != 1 or any(
        header[0][field] != expected for field, expected in (
            ("databasename", Target.SOURCE.value), ("backuptype", 1),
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
    for target in TWINS:
        record["stage"] = f"geri_yükleme/{target.value}"
        record["restore"][target.value] = restore_twin(lab, master, target, owner, backup, logical)
        record["stage"] = f"eşdeğerlik/{target.value}"
        with lab.session(target) as connection:
            restored = snapshot(connection, target)
        record["initial"][target.value] = restored.export()
        if source != restored:
            raise SafetyError(f"{target.value} veri, şema, ayar veya indeks açısından kaynakla eşleşmiyor.")
    record["equivalent_before_index"] = True
    master.timeout = lab.timeout
    return source


def create_candidate_index(connection, target, owner):
    if target is not Target.CANDIDATE:
        raise SafetyError("İndeks yalnızca Candidate kopyasında oluşturulabilir.")
    require_owner(connection, target, owner)
    started = perf_counter_ns()
    execute(connection, INDEX_DDL)
    elapsed_ms = (perf_counter_ns() - started) / 1_000_000
    used, reserved = rows(connection, """
        SELECT SUM(p.used_page_count)*8192, SUM(p.reserved_page_count)*8192
        FROM sys.dm_db_partition_stats p
        JOIN sys.indexes i ON p.object_id=i.object_id AND p.index_id=i.index_id
        WHERE p.object_id=OBJECT_ID(N'dbo.Orders') AND i.name=?
        """, INDEX)[0]
    if used is None or reserved is None:
        raise SafetyError("Aday indeksin fiziksel boyutu okunamadı.")
    return {"create_client_ms": elapsed_ms, "used_bytes": used, "reserved_bytes": reserved}
