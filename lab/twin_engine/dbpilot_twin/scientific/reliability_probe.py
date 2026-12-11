"""5B.3 SQL sınır sayaçları ve tek oturumlu okuma karşılaştırması."""

from time import perf_counter_ns

from ..safety import EXPRESS_PILOT_TWINS, OWNER_PROPERTY, RELIABILITY_TWINS, SafetyError, Target, owner_marker, require_owner, rows
from .runner import GUARD, phase_counters


COUNTERS = ("executions", "elapsed_us", "cpu_us", "logical_reads", "physical_reads", "logical_writes")


def lab_resources(connection):
    host = rows(connection, """
        SELECT i.socket_count,i.cores_per_socket,i.cpu_count,i.scheduler_count,
               i.process_kernel_time_ms+i.process_user_time_ms,i.committed_kb,i.committed_target_kb,
               m.available_physical_memory_kb,p.physical_memory_in_use_kb,p.process_physical_memory_low
        FROM sys.dm_os_sys_info i CROSS JOIN sys.dm_os_sys_memory m CROSS JOIN sys.dm_os_process_memory p
    """)[0]
    schedulers = rows(connection, """
        SELECT scheduler_id,cpu_id,runnable_tasks_count,work_queue_count
        FROM sys.dm_os_schedulers WHERE status=N'VISIBLE ONLINE' AND scheduler_id<1048576
        ORDER BY scheduler_id
    """)
    grants = rows(connection, """
        SELECT SUM(grantee_count),SUM(waiter_count)
        FROM sys.dm_exec_query_resource_semaphores
    """)[0]
    keys = ("sockets", "cores_per_socket", "logical_cpus", "scheduler_count", "sql_process_cpu_ms",
            "sql_committed_kb", "sql_commit_target_kb", "host_available_kb", "sql_physical_kb", "sql_physical_memory_low")
    return {**dict(zip(keys, host, strict=True)), "memory_grantees": grants[0], "memory_waiters": grants[1],
            "online_schedulers": [{"id": row[0], "cpu_id": row[1], "runnable": row[2], "queued": row[3]}
                                  for row in schedulers]}


def observe(lab, target, tag):
    if target not in (*RELIABILITY_TWINS, *EXPRESS_PILOT_TWINS):
        raise SafetyError("Sınır sayaçları yalnız bu tanıya ayrılan ikizlere açık.")
    with lab.session(Target.MASTER) as connection:
        plans = rows(connection, """
            SELECT CONVERT(varchar(130),q.plan_handle,1),q.statement_start_offset,q.plan_generation_num,
                   CONVERT(varchar(18),q.query_hash,1),CONVERT(varchar(18),q.query_plan_hash,1),
                   q.execution_count,q.total_elapsed_time,q.total_worker_time,q.total_logical_reads,
                   q.total_physical_reads,q.total_logical_writes
            FROM sys.dm_exec_query_stats q CROSS APPLY sys.dm_exec_sql_text(q.sql_handle) s
            OUTER APPLY (SELECT TOP(1) TRY_CONVERT(int,a.value) dbid FROM sys.dm_exec_plan_attributes(q.plan_handle) a
                         WHERE a.attribute=N'dbid') p
            WHERE COALESCE(s.dbid,p.dbid)=DB_ID(?) AND CHARINDEX(?, s.text)>0
              AND CHARINDEX(N'EXEC sys.sp_executesql', s.text)=0
        """, target.value, f"/* DBPilot5B {tag} ")
        cache = rows(connection, """
            SELECT COUNT_BIG(*) FROM sys.dm_os_buffer_descriptors WHERE database_id=DB_ID(?)
        """, target.value)[0][0]
        io = rows(connection, """
            SELECT file_id,num_of_reads,num_of_bytes_read,io_stall_read_ms,num_of_writes,io_stall_write_ms
            FROM sys.dm_io_virtual_file_stats(DB_ID(?),NULL) WHERE database_id=DB_ID(?) ORDER BY file_id
        """, target.value, target.value)
        result = {"plans": [tuple(row) for row in plans], "cached_pages": cache, "file_io": [tuple(row) for row in io]}
        if target in EXPRESS_PILOT_TWINS:
            result["resources"] = lab_resources(connection)
        return result


def engine_delta(start, end, expected):
    if not start or not end or "failure" in start or "failure" in end:
        return {"usable": False, "reason": "sınır yoklaması eksik"}
    old = {tuple(row[:5]): row[5:] for row in start["plans"]}
    new = {tuple(row[:5]): row[5:] for row in end["plans"]}
    new_keys = new.keys() - old.keys()
    lost_keys = old.keys() - new.keys()
    deltas = [tuple(b - a for a, b in zip(old.get(key, (0,) * len(COUNTERS)), values, strict=True))
              for key, values in new.items()]
    observed = sum(row[0] for row in deltas)
    result = {"usable": False, "expected_executions": expected, "observed_executions": observed,
              "before_plans": len(old), "after_plans": len(new), "new_plan_keys": len(new_keys),
              "lost_plan_keys": len(lost_keys), "plan_hashes": sorted({key[-1] for key in new if key[-1] is not None})}
    if observed != expected or lost_keys or not old or any(value < 0 for row in deltas for value in row):
        return {**result, "reason": "plan önbelleği veya yürütme sayısı doğrulanamadı"}
    return {**result, "usable": True, "counts": dict(zip(COUNTERS, map(sum, zip(*deltas)), strict=True))}


def sql_loop(lab, target, owner, calls):
    """LAB sipariş okumasının eşdeğer predikatı. Süre T-SQL döngüsünü de içerir."""
    if target not in RELIABILITY_TWINS or not 1 <= calls <= 1200:
        raise SafetyError("Toplu okumanın hedefi veya çağrı sınırı geçersiz.")
    sql = GUARD + """
        SET NOCOUNT ON;
        DECLARE @n int=?, @i int=0, @c bigint, @s bigint;
        DECLARE @customer int=1372, @fromDate date='20240101', @toDate date='20250101', @region char(2)='NL';
        DECLARE @start bigint=(SELECT ms_ticks FROM sys.dm_os_sys_info);
        WHILE @i<@n BEGIN
            SELECT @c=COUNT_BIG(*), @s=SUM(CONVERT(bigint,o.OrderStatus))
            FROM dbo.Orders o JOIN dbo.Customers c ON c.CustomerId=o.CustomerId
            WHERE o.CustomerId=@customer AND o.OrderDate>=@fromDate AND o.OrderDate<@toDate AND c.Region=@region;
            IF @c<>14 OR @s IS NULL OR @s<>21 THROW 51053, 'Beklenen okuma sonucu eslesmedi.',1;
            SET @i+=1;
        END;
        SELECT @i,ms_ticks-@start FROM sys.dm_os_sys_info;
    """
    with lab.session(target) as connection:
        require_owner(connection, target, owner)
        bindings = (target.value, OWNER_PROPERTY, owner_marker(owner, target))
        rows(connection, sql, *bindings, 24)
        before = phase_counters(connection)
        started = perf_counter_ns()
        done, elapsed = rows(connection, sql, *bindings, calls)[0]
        wall = (perf_counter_ns()-started)/1e9
        after = phase_counters(connection)
        if done != calls or elapsed <= 0:
            raise SafetyError("Toplu okuma ölçümü doğrulanamadı.")
        return {"calls": done, "engine_batch_ms": elapsed, "one_odbc_call_s": wall,
                "phase": {key: after[key]-before[key] for key in before}}
