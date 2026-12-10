"""Deney verisi, sorgular ve yalnızca yapısal olarak tanımlanan indeks adayları."""

from dataclasses import dataclass
from datetime import date
import re

from .benchmark import workload_batch as bound_statement
from .profiles import LAB, require_profile
from .profiles.model import Index, Workload
from .safety import SCENARIO_TWINS, SafetyError, Target, execute, require_owner, rows, value


@dataclass(frozen=True)
class Candidate:
    index: Index
    origin: str
    estimated_impact_pct: float | None = None


AW_INSERT = """
    INSERT Sales.SalesOrderHeader (SalesOrderID, OrderDate, DueDate, Status, OnlineOrderFlag,
        CustomerID, SalesPersonID, TerritoryID, BillToAddressID, ShipToAddressID, ShipMethodID,
        CurrencyRateID, SubTotal, TaxAmt, Freight, rowguid, ModifiedDate)
    SELECT SalesOrderID-@firstOrder+@firstNewOrder, OrderDate, DueDate, 1, OnlineOrderFlag,
        CustomerID, SalesPersonID, TerritoryID, BillToAddressID, ShipToAddressID, ShipMethodID,
        CurrencyRateID, SubTotal, TaxAmt, Freight,
        CONVERT(uniqueidentifier, CONVERT(binary(16), HASHBYTES('SHA2_256',
            CONCAT('DBPilot4B/AW/', SalesOrderID-@firstOrder+@firstNewOrder)))), OrderDate
    FROM Sales.SalesOrderHeader WHERE SalesOrderID BETWEEN @firstOrder AND @lastOrder;
"""
AW_INSERT_PARAMS = "@firstOrder int, @lastOrder int, @firstNewOrder int"


def workloads(profile, worker):
    require_profile(profile)
    batch = 16
    start = 10_001 + worker * batch
    if profile is LAB:
        dates = {"startDate": date(2024, 1, 1), "endDate": date(2025, 1, 1)}
        return (
            LAB.workloads[0],
            Workload("durum_okuma", "okuma", """
                SELECT COUNT_BIG(*), SUM(CONVERT(bigint,CustomerId)) FROM dbo.Orders
                WHERE OrderStatus=@key AND OrderDate>=@startDate AND OrderDate<@endDate;
                """, "@key tinyint,@startDate date,@endDate date", {"key": worker % 4, **dates}, ()),
            Workload("siparis_ekleme", "ekleme", """
                INSERT dbo.Orders (OrderId,CustomerId,OrderDate,OrderStatus)
                SELECT @offset+CustomerId,CustomerId,@when,0 FROM dbo.Customers
                WHERE CustomerId BETWEEN @firstCustomer AND @lastCustomer;
                """, "@offset int,@when date,@firstCustomer int,@lastCustomer int",
                {"offset": 1_000_000, "when": date(2024, 6, 1), "firstCustomer": 501 + worker * batch,
                 "lastCustomer": 500 + (worker + 1) * batch}, batch),
            Workload("siparis_guncelleme", "guncelleme", """
                UPDATE dbo.Orders SET OrderDate=DATEADD(day, CASE WHEN MONTH(OrderDate)=12 AND DAY(OrderDate)=31
                    THEN -1 ELSE 1 END, OrderDate) WHERE OrderId BETWEEN @firstOrder AND @lastOrder;
                """, "@firstOrder int,@lastOrder int", {"firstOrder": start, "lastOrder": start + batch - 1}, batch),
        )

    dates = {"startDate": date(2013, 7, 1), "endDate": date(2014, 1, 1)}
    start = 60_000 + worker * batch
    return (
        Workload("bolge_okuma", "okuma", """
            SELECT COUNT_BIG(*), SUM(CONVERT(decimal(19,4),TotalDue)) FROM Sales.SalesOrderHeader
            WHERE TerritoryID=@key AND OrderDate>=@startDate AND OrderDate<@endDate;
            """, "@key int,@startDate date,@endDate date", {"key": 1 + (5 + worker) % 10, **dates}, ()),
        Workload("kanal_okuma", "okuma", """
            SELECT COUNT_BIG(*), SUM(CONVERT(decimal(19,4),TotalDue)) FROM Sales.SalesOrderHeader
            WHERE OnlineOrderFlag=@key AND OrderDate>=@startDate AND OrderDate<@endDate;
            """, "@key bit,@startDate date,@endDate date", {"key": worker % 2 == 0, **dates}, ()),
        Workload("satis_ekleme", "ekleme", AW_INSERT, AW_INSERT_PARAMS,
                 {"firstOrder": start, "lastOrder": start + batch - 1, "firstNewOrder": 20_000 + worker * batch},
                 batch, identity_insert=("Sales", "SalesOrderHeader")),
        Workload("satis_guncelleme", "guncelleme", """
            UPDATE Sales.SalesOrderHeader SET OrderDate=DATEADD(second,1,OrderDate)
            WHERE SalesOrderID BETWEEN @firstOrder AND @lastOrder;
            """, "@firstOrder int,@lastOrder int", {"firstOrder": start, "lastOrder": start + batch - 1}, batch),
    )


def column_list(text):
    if text is None:
        return ()
    parts = [part.strip() for part in text.split(",")]
    if not all(re.fullmatch(r"\[[A-Za-z_][A-Za-z_0-9]*\]", part) for part in parts):
        raise SafetyError("DMV sütun tanımı izinli biçime uymuyor.")
    return tuple(part[1:-1] for part in parts)


def covers(keys, include, target, *, clustered=False):
    return (keys[:len(target.keys)] == target.keys
            and (clustered or set(target.include) <= set(keys) | set(include)))


def validate_candidate(connection, profile, index, earlier=()):
    if (index.schema, index.table) != (profile.index.schema, profile.index.table):
        raise SafetyError("İndeks hedef tablosu bu profilde izinli değil.")
    columns = index.keys + index.include
    known = {row[0] for row in rows(connection, "SELECT name FROM sys.columns WHERE object_id=OBJECT_ID(?)",
                                    index.qualified_table)}
    if not index.keys or len(columns) != len(set(columns)) or not set(columns) <= known:
        raise SafetyError("İndeks sütunları doğrulanamadı.")
    technical_name_exists = value(connection, "SELECT COUNT(*) FROM sys.indexes WHERE object_id=OBJECT_ID(?) AND name=?",
                                  index.qualified_table, index.name)
    if technical_name_exists:
        return f"Mevcut indeks adı: {index.name}"
    existing = {}
    for name, kind, ordinal, col, included, descending in rows(connection, """
        SELECT i.name,i.type,ic.key_ordinal,c.name,ic.is_included_column,ic.is_descending_key
        FROM sys.indexes i JOIN sys.index_columns ic ON i.object_id=ic.object_id AND i.index_id=ic.index_id
        JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
        WHERE i.object_id=OBJECT_ID(?) AND i.type IN (1,2) AND i.is_disabled=0 AND i.has_filter=0 AND i.is_hypothetical=0
        ORDER BY i.name,ic.key_ordinal,ic.index_column_id
    """, index.qualified_table):
        keys, include, directions, _ = existing.setdefault(name, ([], [], [], kind))
        if ordinal > 0:
            keys.append(col)
            directions.append(descending)
        elif included:
            include.append(col)
    for name, (keys, include, directions, kind) in existing.items():
        if len(set(directions[:len(index.keys)])) <= 1 and covers(tuple(keys), include, index, clustered=kind == 1):
            return f"Mevcut indeks kapsıyor: {name}"
    for previous in earlier:
        if covers(previous.keys, previous.include, index) and covers(index.keys, index.include, previous):
            return f"Yinelenen aday: {previous.name}"
    return None


def discover(connection, profile):
    for workload in workloads(profile, 0)[:2]:
        for _ in range(3):
            rows(connection, bound_statement(workload), *workload.parameters.values())
    table = profile.index
    manual = (Index("dbo", "Orders", "IX_S4B_Orders_Status_Date", ("OrderStatus", "OrderDate"), ("CustomerId",))
              if profile is LAB else Index("Sales", "SalesOrderHeader", "IX_S4B_Header_Channel_Date",
                                           ("OnlineOrderFlag", "OrderDate"), ("TotalDue",)))
    suggestions = []
    for equality, inequality, included, seeks, impact in rows(connection, """
        SELECT d.equality_columns,d.inequality_columns,d.included_columns,s.user_seeks,s.avg_user_impact
        FROM sys.dm_db_missing_index_details d JOIN sys.dm_db_missing_index_groups g ON d.index_handle=g.index_handle
        JOIN sys.dm_db_missing_index_group_stats s ON g.index_group_handle=s.group_handle
        WHERE d.database_id=DB_ID() AND d.object_id=OBJECT_ID(?) ORDER BY s.user_seeks DESC,s.avg_user_impact DESC
    """, table.qualified_table):
        suggestions.append((column_list(equality) + column_list(inequality), column_list(included), seeks, impact))
    match = next((row for row in suggestions if row[0] == table.keys), None)
    manual_match = next((row for row in suggestions if row[0] == manual.keys and set(row[1]) == set(manual.include)), None)
    candidates = {"manual": Candidate(manual, "el_ile", manual_match[3] if manual_match else None)}
    if match:
        keys, include, _, impact = match
        candidates["dmv"] = Candidate(Index(table.schema, table.table, "IX_S4B_SQL_" + table.table, keys, include),
                                      "sql_server_dmv", impact)
    approved = {}
    rejected = []
    for name, candidate in candidates.items():
        reason = validate_candidate(connection, profile, candidate.index, [current.index for current in approved.values()])
        if reason:
            rejected.append({"name": name, "reason": reason})
        else:
            approved[name] = candidate
    duplicate = validate_candidate(connection, profile, manual, (manual,))
    if duplicate:
        rejected.append({"name": "manual_duplicate", "reason": duplicate})
    for keys, include, seeks, impact in suggestions:
        if keys == manual.keys:
            overlap_index = Index(table.schema, table.table, "IX_S4B_Overlap", keys, include)
            reason = validate_candidate(connection, profile, overlap_index, (manual,))
            if reason:
                rejected.append({"name": "dmv_manual_overlap", "reason": reason})
    return approved, suggestions, rejected


def grow(connection, target, owner, profile):
    require_profile(profile)
    if not isinstance(target, Target) or target not in SCENARIO_TWINS[profile.source]:
        raise SafetyError("Veri büyütme yalnız bu profilin Aşama 4B ikizlerinde yapılabilir.")
    require_owner(connection, target, owner)
    table_bytes = value(connection, "SELECT SUM(CONVERT(bigint,size))*8192 FROM sys.database_files WHERE type=0")
    if table_bytes > 2 * 1024**3:
        raise SafetyError("Büyütme koşusu veri dosyası bütçesini aşıyor.")
    execute(connection, "BEGIN TRANSACTION;")
    try:
        if profile is LAB:
            execute(connection, """
                INSERT dbo.Orders (OrderId,CustomerId,OrderDate,OrderStatus)
                SELECT OrderId+200000,CustomerId,OrderDate,OrderStatus FROM dbo.Orders WHERE OrderId BETWEEN 1 AND 15000;
                INSERT dbo.OrderDetails (OrderId,LineNumber,ProductId,Quantity,UnitPrice)
                SELECT OrderId+200000,LineNumber,ProductId,Quantity,UnitPrice FROM dbo.OrderDetails
                WHERE OrderId BETWEEN 1 AND 15000;
            """)
            added = {"Orders": 15000, "OrderDetails": 45000}
        else:
            execute(connection, "SET IDENTITY_INSERT Sales.SalesOrderHeader ON;")
            expansion = Workload("hacim", "ekleme", AW_INSERT, AW_INSERT_PARAMS,
                                 {"firstOrder": 43659, "lastOrder": 47754, "firstNewOrder": 1}, 4096)
            execute(connection, bound_statement(expansion), *expansion.parameters.values())
            execute(connection, "SET IDENTITY_INSERT Sales.SalesOrderHeader OFF;")
            added = {"Sales.SalesOrderHeader": 4096}
        execute(connection, "COMMIT TRANSACTION;")
        return added
    finally:
        execute(connection, "IF XACT_STATE()<>0 ROLLBACK TRANSACTION;")
