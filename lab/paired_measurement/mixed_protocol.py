"""Fixed schedules and guarded, parameterized SQL for the mixed validation."""

from datetime import date
from pathlib import Path
import re


APP = "DBPilot-Mixed-Python"
KINDS = ("okuma", "ekleme", "guncelleme")
KEYWORDS = dict(zip(KINDS, ("SELECT", "INSERT", "UPDATE"), strict=True))
PATTERN = ("okuma", "ekleme", "okuma", "guncelleme")
CLIENTS = 4
ROWS = 16
WARMUPS = 48
PILOT_CALLS = 160
CALLS = 1200
READ = " ".join(Path(__file__).with_name("siparis_okuma.sql").read_text(encoding="utf-8").split())
DML = {
    "ekleme": "INSERT dbo.Orders (OrderId,CustomerId,OrderDate,OrderStatus) "
              "SELECT @offset+CustomerId,CustomerId,@when,0 FROM dbo.Customers "
              "WHERE CustomerId BETWEEN @firstCustomer AND @lastCustomer;",
    "guncelleme": "UPDATE dbo.Orders SET OrderDate=DATEADD(day, "
                  "CASE WHEN MONTH(OrderDate)=12 AND DAY(OrderDate)=31 THEN -1 ELSE 1 END, OrderDate) "
                  "WHERE OrderId BETWEEN @firstOrder AND @lastOrder;",
}
PARAMETERS = {
    "okuma": (("customer", "int"), ("fromDate", "date"), ("toDate", "date"), ("region", "char(2)")),
    "ekleme": (("offset", "int"), ("when", "date"), ("firstCustomer", "int"), ("lastCustomer", "int")),
    "guncelleme": (("firstOrder", "int"), ("lastOrder", "int")),
}
GUARD = """
IF DB_NAME() <> ? OR SYSUTCDATETIME() >= ? OR @@TRANCOUNT <> 0 OR XACT_STATE() < 0
   OR NOT EXISTS (
       SELECT 1 FROM sys.extended_properties WHERE class=0 AND name=N'DBPilotTwinOwnership'
         AND CONVERT(nvarchar(256),value)=?
   )
    THROW 51051, 'Diagnostic scope, deadline, or transaction mismatch.', 1;
"""


def schedule(client, calls):
    if client not in range(1, CLIENTS + 1) or calls <= 0 or calls % len(PATTERN):
        raise ValueError("Invalid mixed workload schedule.")
    rotation = client - 1
    return (PATTERN[rotation:] + PATTERN[:rotation]) * (calls // len(PATTERN))


def values(client):
    if client not in range(1, CLIENTS + 1):
        raise ValueError("Invalid client number.")
    first_customer = 501 + (client - 1) * ROWS
    first_order = 10_001 + (client - 1) * ROWS
    return {
        "okuma": (1372, date(2024, 1, 1), date(2025, 1, 1), "NL"),
        "ekleme": (1_000_000, date(2024, 6, 1), first_customer, first_customer + ROWS - 1),
        "guncelleme": (first_order, first_order + ROWS - 1),
    }


def statement(kind, token, label):
    if not re.fullmatch(r"[0-9a-f]{32}", token) or not re.fullmatch(r"p[0-9]{2}c[1-4]", label):
        raise ValueError("Invalid mixed statement marker.")
    sql = READ if kind == "okuma" else DML[kind]
    keyword = KEYWORDS[kind]
    return sql.replace(keyword + " ", f"{keyword} /* DBPilotXE {token} {label} */ ", 1)


def prepared(kind, token, label, client, target, deadline, owner):
    parameters = PARAMETERS[kind]
    declarations = ",".join(f"@{name} {sql_type}" for name, sql_type in parameters)
    assignments = ",".join(f"@{name}=?" for name, _ in parameters)
    sql = statement(kind, token, label)
    arguments = (target, deadline, owner)
    if kind == "okuma":
        return (GUARD + f"EXEC sys.sp_executesql ?, N'{declarations}', {assignments};",
                (*arguments, sql, *values(client)[kind]), (14, 21))

    sql += " SET @affected=@@ROWCOUNT;"
    batch = GUARD + f"""
    DECLARE @affected int;
    BEGIN TRY
        BEGIN TRANSACTION;
        EXEC sys.sp_executesql ?, N'{declarations},@affected int OUTPUT',
            {assignments},@affected=@affected OUTPUT;
        ROLLBACK TRANSACTION;
    END TRY
    BEGIN CATCH
        IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
        THROW;
    END CATCH;
    SELECT @affected, @@TRANCOUNT;
    """
    return batch, (*arguments, sql, *values(client)[kind]), (ROWS, 0)
