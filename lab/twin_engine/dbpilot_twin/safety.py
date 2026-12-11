from contextlib import closing, contextmanager
from enum import StrEnum
import ntpath
import os
import socket
from uuid import UUID


SERVER = r"lpc:.\DBPILOTLAB"
INSTANCE = "DBPILOTLAB"
DRIVER = "ODBC Driver 17 for SQL Server"
OWNER_PROPERTY = "DBPilotTwinOwnership"
DATASET_PROPERTY = "DBPilotLabDatasetVersion"


class Target(StrEnum):
    MASTER = "master"
    SOURCE = "DBPilot_Lab"
    BASELINE = "DBPilot_Twin_Baseline"
    CANDIDATE = "DBPilot_Twin_Candidate"
    ADVENTUREWORKS = "AdventureWorks2022"
    AW_BASELINE = "DBPilot_AW2022_Twin_Baseline"
    AW_CANDIDATE = "DBPilot_AW2022_Twin_Candidate"
    SCENARIO_LAB_BASELINE = "DBPilot_4B_Lab_Baseline"
    SCENARIO_LAB_CANDIDATE = "DBPilot_4B_Lab_Candidate"
    SCENARIO_AW_BASELINE = "DBPilot_4B_AW_Baseline"
    SCENARIO_AW_CANDIDATE = "DBPilot_4B_AW_Candidate"
    CONFIRM_LAB_BASELINE = "DBPilot_5A_Lab_Baseline"
    CONFIRM_LAB_CANDIDATE = "DBPilot_5A_Lab_Candidate"
    SCIENCE_LAB_BASELINE = "DBPilot_5B_Lab_Baseline"
    SCIENCE_LAB_CANDIDATE = "DBPilot_5B_Lab_Candidate"
    SCIENCE_AW_BASELINE = "DBPilot_5B_AW_Baseline"
    SCIENCE_AW_CANDIDATE = "DBPilot_5B_AW_Candidate"
    STABILITY_LAB_A = "DBPilot_5B1_Lab_A"
    STABILITY_LAB_B = "DBPilot_5B1_Lab_B"
    STABILITY_AW_A = "DBPilot_5B1_AW_A"
    STABILITY_AW_B = "DBPilot_5B1_AW_B"
    CROSSOVER_LAB_A = "DBPilot_5B2_Lab_A"
    CROSSOVER_LAB_B = "DBPilot_5B2_Lab_B"
    CROSSOVER_AW_A = "DBPilot_5B2_AW_A"
    CROSSOVER_AW_B = "DBPilot_5B2_AW_B"
    RELIABILITY_LAB_A = "DBPilot_5B3_Lab_A"
    RELIABILITY_LAB_B = "DBPilot_5B3_Lab_B"
    FIXED_WINDOW_LAB_A = "DBPilot_5B4_Lab_A"
    FIXED_WINDOW_LAB_B = "DBPilot_5B4_Lab_B"
    EXPRESS_PILOT_LAB_A = "DBPilot_5B5_Lab_A"
    EXPRESS_PILOT_LAB_B = "DBPilot_5B5_Lab_B"


TWINS = (Target.BASELINE, Target.CANDIDATE)
AW_TWINS = (Target.AW_BASELINE, Target.AW_CANDIDATE)
CONFIRM_TWINS = (Target.CONFIRM_LAB_BASELINE, Target.CONFIRM_LAB_CANDIDATE)
SCIENCE_TWINS = {
    Target.SOURCE: (Target.SCIENCE_LAB_BASELINE, Target.SCIENCE_LAB_CANDIDATE),
    Target.ADVENTUREWORKS: (Target.SCIENCE_AW_BASELINE, Target.SCIENCE_AW_CANDIDATE),
}
STABILITY_TWINS = {
    Target.SOURCE: (Target.STABILITY_LAB_A, Target.STABILITY_LAB_B),
    Target.ADVENTUREWORKS: (Target.STABILITY_AW_A, Target.STABILITY_AW_B),
}
CROSSOVER_TWINS = {
    Target.SOURCE: (Target.CROSSOVER_LAB_A, Target.CROSSOVER_LAB_B),
    Target.ADVENTUREWORKS: (Target.CROSSOVER_AW_A, Target.CROSSOVER_AW_B),
}
RELIABILITY_TWINS = (Target.RELIABILITY_LAB_A, Target.RELIABILITY_LAB_B)
FIXED_WINDOW_TWINS = (Target.FIXED_WINDOW_LAB_A, Target.FIXED_WINDOW_LAB_B)
EXPRESS_PILOT_TWINS = (Target.EXPRESS_PILOT_LAB_A, Target.EXPRESS_PILOT_LAB_B)
SCENARIO_TWINS = {
    Target.SOURCE: (Target.SCENARIO_LAB_BASELINE, Target.SCENARIO_LAB_CANDIDATE),
    Target.ADVENTUREWORKS: (Target.SCENARIO_AW_BASELINE, Target.SCENARIO_AW_CANDIDATE),
}


class SafetyError(RuntimeError):
    """İzinli hedef veya deney bütünlüğü doğrulanamadı."""


class RestoreBlocked(SafetyError):
    def __init__(self, target, sessions):
        super().__init__(f"{target.value} üzerinde etkin oturum var. Geri yükleme yapılmadı.")
        self.sessions = sessions


class MeasurementError(RuntimeError):
    """Ölçüm veya sorgu sonucu beklenen biçimde doğrulanamadı."""

    def __init__(self, message, observation=None):
        super().__init__(message)
        self.observation = observation


def require_twin(target):
    if not isinstance(target, Target) or target not in (*TWINS, *AW_TWINS, *CONFIRM_TWINS, *SCENARIO_TWINS[Target.SOURCE],
                                                        *SCENARIO_TWINS[Target.ADVENTUREWORKS], *SCIENCE_TWINS[Target.SOURCE],
                                                        *SCIENCE_TWINS[Target.ADVENTUREWORKS], *STABILITY_TWINS[Target.SOURCE],
                                                        *STABILITY_TWINS[Target.ADVENTUREWORKS], *CROSSOVER_TWINS[Target.SOURCE],
                                                        *CROSSOVER_TWINS[Target.ADVENTUREWORKS], *RELIABILITY_TWINS,
                                                        *FIXED_WINDOW_TWINS, *EXPRESS_PILOT_TWINS):
        raise SafetyError("Yazma işlemi yalnızca izinli ikiz veritabanlarında yapılabilir.")


def owner_marker(owner, target):
    require_twin(target)
    if str(UUID(owner)) != owner:
        raise SafetyError("Deney sahipliği kimliği geçersiz.")
    return f"DBPilotTwin/v1/{INSTANCE}/{owner}/{target.value}"


def validate_identity(row, target):
    machine, instance, database, transport, major = row
    if (
        machine.upper() != socket.gethostname().upper()
        or instance != INSTANCE
        or database != target.value
        or transport != "Shared memory"
        or major != 16
    ):
        raise SafetyError("Sunucu, örnek, veritabanı veya yerel taşıma doğrulanamadı.")


def lab_file(directory, name):
    if ntpath.basename(name) != name or ntpath.splitdrive(name)[0] or name in ("", ".", ".."):
        raise SafetyError("Deney dosyası adı geçersiz.")
    root = ntpath.normpath(directory)
    if not ntpath.isabs(root) or "MSSQL16.DBPILOTLAB" not in root.upper().split("\\"):
        raise SafetyError("SQL Server dosya dizini DBPILOTLAB örneğine ait değil.")
    return ntpath.join(root, name)


def literal(value):
    if any(c in value for c in "\r\n\0"):
        raise SafetyError("SQL dosya veya mantıksal adında geçersiz karakter var.")
    return "N'" + value.replace("'", "''") + "'"


def rows(connection, sql, *params):
    with closing(connection.cursor()) as cursor:
        cursor.execute(sql, *params)
        while cursor.description is None:
            if not cursor.nextset():
                raise MeasurementError("SQL sorgusu bir sonuç kümesi döndürmedi.")
        return cursor.fetchall()


def value(connection, sql, *params):
    return rows(connection, sql, *params)[0][0]


def execute(connection, sql, *params):
    with closing(connection.cursor()) as cursor:
        cursor.execute(sql, *params)
        while cursor.nextset():
            pass


def require_context(connection, target):
    if value(connection, "SELECT DB_NAME()") != target.value:
        raise SafetyError("SQL oturumunun etkin veritabanı beklenen hedefle eşleşmiyor.")


def require_owner(connection, target, owner):
    marker = owner_marker(owner, target)
    actual = value(
        connection,
        """
        SELECT CASE WHEN DB_NAME() = ? THEN
            (SELECT CONVERT(nvarchar(256), value) FROM sys.extended_properties
             WHERE class = 0 AND name = ?) END
        """,
        target.value, OWNER_PROPERTY,
    )
    if actual != marker:
        raise SafetyError(f"{target.value} sahipliği doğrulanamadı. Yazma yapılmadı.")


class Lab:
    def __init__(self, connector, *, server=SERVER, timeout=20):
        if server != SERVER:
            raise SafetyError("Yalnız yerel DBPILOTLAB bağlantı adresine izin verilir.")
        self.connector = connector
        self.timeout = timeout

    @contextmanager
    def session(self, target):
        if not isinstance(target, Target):
            raise SafetyError("İzin listesinde olmayan veritabanı bağlantısı reddedildi.")
        settings = (
            f"DRIVER={{{DRIVER}}};SERVER={SERVER};DATABASE={target.value};"
            "Trusted_Connection=yes;Encrypt=no;TrustServerCertificate=yes;"
            "APP=DBPilot-Twin-Experiment"
        )
        with closing(self.connector(settings, autocommit=True, timeout=8)) as connection:
            connection.timeout = self.timeout
            identity = rows(connection, """
                SELECT CONVERT(nvarchar(128), SERVERPROPERTY('MachineName')),
                       CONVERT(nvarchar(128), SERVERPROPERTY('InstanceName')),
                       DB_NAME(), CONVERT(nvarchar(32), CONNECTIONPROPERTY('net_transport')),
                       CONVERT(int, SERVERPROPERTY('ProductMajorVersion'))
            """)[0]
            validate_identity(identity, target)
            execute(connection, """
                SET LANGUAGE us_english;
                SET NOCOUNT OFF;
                SET XACT_ABORT ON;
                SET LOCK_TIMEOUT 5000;
                SET ANSI_NULLS ON;
                SET ANSI_PADDING ON;
                SET QUOTED_IDENTIFIER ON;
                SET ANSI_WARNINGS ON;
                SET ARITHABORT ON;
                SET CONCAT_NULL_YIELDS_NULL ON;
                SET NUMERIC_ROUNDABORT OFF;
            """)
            yield connection

    @contextmanager
    def exclusive(self):
        with self.session(Target.MASTER) as connection:
            if value(connection, "SELECT IS_SRVROLEMEMBER(N'sysadmin')") != 1:
                raise SafetyError("İkiz geri yükleme işlemi için laboratuvar yöneticisi hesabı gerekir.")
            result = value(connection, """
                DECLARE @rc int;
                EXEC @rc = sys.sp_getapplock @Resource=N'DBPilotTwinExperiment/v1',
                     @LockMode=N'Exclusive', @LockOwner=N'Session', @LockTimeout=0;
                SELECT @rc;
            """)
            if result < 0:
                raise SafetyError("Bu SQL örneğinde başka bir ikiz deneyi çalışıyor.")
            try:
                yield connection
            finally:
                execute(connection, "EXEC sys.sp_releaseapplock @Resource=N'DBPilotTwinExperiment/v1', @LockOwner=N'Session'")


def atomic_owner(path):
    from uuid import uuid4

    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(str(uuid4()) + "\n")
            file.flush()
            os.fsync(file.fileno())
    except FileExistsError:
        pass
    owner = path.read_text(encoding="utf-8").strip()
    owner_marker(owner, Target.BASELINE)
    return owner
