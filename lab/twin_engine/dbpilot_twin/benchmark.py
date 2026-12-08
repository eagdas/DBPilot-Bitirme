from contextlib import closing
from dataclasses import dataclass
from datetime import date
from time import perf_counter_ns

from .results import error_info
from .safety import MeasurementError, SafetyError, Target, execute, literal, require_owner, rows, value


@dataclass(frozen=True)
class Workload:
    name: str
    kind: str
    sql: str
    definitions: str
    parameters: dict
    expected: tuple | int
    clients: int = 1


WORKLOADS = (
    Workload(
        "siparis_okuma", "okuma", """
        SELECT COUNT_BIG(*) AS OrderCount, SUM(CONVERT(bigint, o.OrderStatus)) AS OrderStatusChecksum
        FROM dbo.Orders o JOIN dbo.Customers c ON c.CustomerId=o.CustomerId
        WHERE o.CustomerId=@customer AND o.OrderDate>=@fromDate AND o.OrderDate<@toDate
          AND c.Region=@region;
        """,
        "@customer int, @fromDate date, @toDate date, @region char(2)",
        {"customer": 1372, "fromDate": date(2024, 1, 1), "toDate": date(2025, 1, 1), "region": "NL"},
        (14, 21),
    ),
    Workload(
        "siparis_ekleme", "ekleme", """
        INSERT dbo.Orders (OrderId, CustomerId, OrderDate, OrderStatus)
        SELECT @orderOffset + CustomerId, CustomerId, @orderDate, 0
        FROM dbo.Customers WHERE CustomerId BETWEEN @firstCustomer AND @lastCustomer;
        """,
        "@orderOffset int, @orderDate date, @firstCustomer int, @lastCustomer int",
        {"orderOffset": 1_000_000, "orderDate": date(2024, 6, 1), "firstCustomer": 501, "lastCustomer": 756},
        256,
    ),
    Workload(
        "siparis_guncelleme", "guncelleme", """
        UPDATE dbo.Orders SET OrderDate=DATEADD(day, @days, OrderDate)
        WHERE OrderId BETWEEN @firstOrder AND @lastOrder;
        """,
        "@days int, @firstOrder int, @lastOrder int",
        {"days": 1, "firstOrder": 10_001, "lastOrder": 10_256},
        256,
    ),
)


def ordered_targets(pair):
    return (Target.BASELINE, Target.CANDIDATE) if pair % 2 else (Target.CANDIDATE, Target.BASELINE)


def counters(connection, marker):
    return {row[0]: tuple(row[1:]) for row in rows(connection, """
        SELECT CONVERT(varchar(130), qs.plan_handle, 1), qs.execution_count, qs.last_elapsed_time,
               qs.last_worker_time, qs.last_logical_reads, qs.last_logical_writes, qs.last_physical_reads
        FROM sys.dm_exec_query_stats qs
        CROSS APPLY sys.dm_exec_sql_text(qs.sql_handle) st
        OUTER APPLY (
            SELECT TOP (1) TRY_CONVERT(int, p.value) AS database_id
            FROM sys.dm_exec_plan_attributes(qs.plan_handle) p WHERE p.attribute=N'dbid'
        ) pa
        WHERE COALESCE(st.dbid, pa.database_id)=DB_ID() AND CHARINDEX(?, st.text)>0
          AND CHARINDEX(N'EXEC sys.sp_executesql', st.text)=0
        """, marker)}


def sample(connection, target, owner, run_id, workload, measured):
    require_owner(connection, target, owner)
    marker = f"/* DBPilotTwin {run_id} {workload.name} */"
    statement = " ".join(line.strip() for line in workload.sql.splitlines() if line.strip())
    batch = f"EXEC sys.sp_executesql {literal(marker + ' ' + statement)}, {literal(workload.definitions)}"
    batch += ", " + ", ".join(f"@{key}=?" for key in workload.parameters)
    before = counters(connection, marker)
    write = workload.kind != "okuma"
    if write:
        execute(connection, "BEGIN TRANSACTION")
    try:
        with closing(connection.cursor()) as cursor:
            started = perf_counter_ns()
            cursor.execute(batch, *workload.parameters.values())
            if write:
                actual = cursor.rowcount
            else:
                dataset = cursor.fetchall()
                actual = tuple(dataset[0]) if len(dataset) == 1 else None
            while cursor.nextset():
                pass
            client_us = (perf_counter_ns() - started) / 1_000
        if actual != workload.expected:
            raise MeasurementError(
                f"{workload.name} sonucu beklenen değerle eşleşmiyor: {actual!r}."
            )

        after = counters(connection, marker)
        changed = [
            tuple(data) for handle, data in after.items()
            if data[0] - before.get(handle, (0,))[0] == 1
        ]
        if len(changed) != 1:
            raise MeasurementError("Plan önbelleğinde tek bir yeni yürütme doğrulanamadı.")
        count, elapsed, cpu, reads, writes, physical = changed[0]
        return {
            "measured": measured, "result": actual, "client_elapsed_us": client_us,
            "engine_elapsed_us": elapsed, "cpu_us": cpu, "logical_reads": reads,
            "logical_writes": writes, "physical_reads": physical, "plan_execution_count": count,
        }
    finally:
        if write:
            execute(connection, "IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;")
            if value(connection, "SELECT @@TRANCOUNT") != 0:
                raise SafetyError("Yazma ölçümünün işlemi kapatılamadı.")


def run_workloads(lab, owner, run_id, repetitions, warmups, records):
    with lab.session(Target.BASELINE) as baseline, lab.session(Target.CANDIDATE) as candidate:
        connections = {Target.BASELINE: baseline, Target.CANDIDATE: candidate}
        for workload in WORKLOADS:
            for measured, pairs in ((False, warmups), (True, repetitions)):
                for pair in range(1, pairs + 1):
                    for position, target in enumerate(ordered_targets(pair), start=1):
                        record = {
                            "workload": workload.name, "kind": workload.kind, "target": target.value,
                            "pair": pair, "position": position, "measured": measured,
                        }
                        records.append(record)
                        try:
                            record.update(sample(connections[target], target, owner, run_id, workload, measured))
                            record["status"] = "geçti"
                        except Exception as error:
                            record.update(error_info(error))
                            raise
