from contextlib import closing
from time import perf_counter_ns

from .profiles import LAB, require_profile
from .profiles.model import identifier
from .results import error_info
from .safety import MeasurementError, SafetyError, execute, literal, require_owner, rows, value


WORKLOADS = LAB.workloads


def ordered_targets(pair, twins=LAB.twins):
    return twins if pair % 2 else twins[::-1]


def counters(connection, marker):
    return {tuple(row[:4]): tuple(row[4:]) for row in rows(connection, """
        SELECT CONVERT(varchar(130), qs.plan_handle, 1), qs.statement_start_offset,
               qs.plan_generation_num, qs.creation_time, qs.execution_count, qs.last_elapsed_time,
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


def workload_batch(workload, marker=""):
    statement = " ".join(line.strip() for line in workload.sql.splitlines() if line.strip())
    batch = f"EXEC sys.sp_executesql {literal((marker + ' ' + statement).strip())}, {literal(workload.definitions)}"
    return batch + ", " + ", ".join(f"@{key}=?" for key in workload.parameters)


def execute_observed(connection, batch, workload):
    with closing(connection.cursor()) as cursor:
        started = perf_counter_ns()
        cursor.execute(batch, *workload.parameters.values())
        if workload.kind != "okuma":
            actual = cursor.rowcount
        else:
            dataset = cursor.fetchall()
            actual = tuple(dataset[0]) if len(dataset) == 1 else None
        while cursor.nextset():
            pass
        client_us = (perf_counter_ns() - started) / 1_000
    return {"result": actual, "client_elapsed_us": client_us}


def execution_delta(before, after, workload, observation):
    changes = [(data[0] - before.get(handle, (0,))[0], data) for handle, data in after.items()]
    changed = [(delta, data) for delta, data in changes if delta]
    if len(changed) != 1 or changed[0][0] != 1:
        raise MeasurementError(f"{workload.name}: DMV yürütme artışı doğrulanamadı "
                               f"(önce {len(before)}, sonra {len(after)}, değişen {len(changed)}).",
                               {**observation, "counter_deltas": [delta for delta, _ in changed]})
    return changed[0][1]


def sample(connection, target, owner, run_id, workload, measured, *, collect_dmv=True):
    require_owner(connection, target, owner)
    marker = f"/* DBPilotTwin {run_id} {workload.name} */"
    batch = workload_batch(workload, marker)
    before = counters(connection, marker) if collect_dmv else None
    write = workload.kind != "okuma"
    identity_table = ".".join(map(identifier, workload.identity_insert or ()))
    if write:
        execute(connection, "BEGIN TRANSACTION")
    try:
        if identity_table:
            execute(connection, f"SET IDENTITY_INSERT {identity_table} ON;")
        observed = execute_observed(connection, batch, workload)
        if observed["result"] != workload.expected:
            raise MeasurementError(
                f"{workload.name} sonucu beklenen değerle eşleşmiyor: {observed['result']!r}.", observed
            )

        if not collect_dmv:
            return {"measured": measured, **observed}
        after = counters(connection, marker)
        count, elapsed, cpu, reads, writes, physical = execution_delta(before, after, workload, observed)
        return {
            "measured": measured, **observed,
            "engine_elapsed_us": elapsed, "cpu_us": cpu, "logical_reads": reads,
            "logical_writes": writes, "physical_reads": physical, "plan_execution_count": count,
        }
    finally:
        if write:
            execute(connection, "IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;")
            if identity_table:
                execute(connection, f"SET IDENTITY_INSERT {identity_table} OFF;")
            if value(connection, "SELECT @@TRANCOUNT") != 0:
                raise SafetyError("Yazma ölçümünün işlemi kapatılamadı.")


def run_workloads(lab, owner, run_id, repetitions, warmups, records, profile=LAB):
    require_profile(profile)
    control, optimized = profile.twins
    with lab.session(control) as baseline, lab.session(optimized) as candidate:
        connections = {control: baseline, optimized: candidate}
        for workload in profile.workloads:
            for measured, pairs in ((False, warmups), (True, repetitions)):
                for pair in range(1, pairs + 1):
                    for position, target in enumerate(ordered_targets(pair, profile.twins), start=1):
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
