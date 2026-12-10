"""Windows CPU gözlemi ve ölçüm dışındaki SQL Server tanıları."""

import ctypes
from ctypes.wintypes import FILETIME
import os

from ..safety import rows


def windows_cpu_ticks():
    if os.name != "nt":
        return None
    idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise ctypes.WinError()
    return tuple((item.dwHighDateTime << 32) | item.dwLowDateTime for item in (idle, kernel, user))


def busy_pct(start, end):
    if start is None or end is None:
        return None
    idle, kernel, user = (end[i] - start[i] for i in range(3))
    total = kernel + user
    return 100 * (total - idle) / total if total else None


def sql_probe(master, target, marker):
    schedulers = tuple(rows(master, """
        SELECT COUNT_BIG(*), SUM(runnable_tasks_count), SUM(active_workers_count), SUM(pending_disk_io_count)
        FROM sys.dm_os_schedulers WHERE status=N'VISIBLE ONLINE'
    """)[0])
    cache = tuple(rows(master, """
        SELECT COUNT_BIG(*), COALESCE(SUM(CONVERT(bigint,read_microsec)),0), COALESCE(SUM(CONVERT(bigint,is_modified)),0)
        FROM sys.dm_os_buffer_descriptors WHERE database_id=DB_ID(?)
    """, target.value)[0])
    plans = [tuple(row) for row in rows(master, """
        SELECT CONVERT(varchar(18),qs.query_hash,1),CONVERT(varchar(18),qs.query_plan_hash,1),
               qs.plan_generation_num,SUM(qs.execution_count)
        FROM sys.dm_exec_query_stats qs
        CROSS APPLY sys.dm_exec_sql_text(qs.sql_handle) st
        OUTER APPLY (SELECT TOP (1) TRY_CONVERT(int,p.value) AS dbid FROM sys.dm_exec_plan_attributes(qs.plan_handle) p
                     WHERE p.attribute=N'dbid') pa
        WHERE COALESCE(st.dbid,pa.dbid)=DB_ID(?) AND CHARINDEX(?,st.text)>0
          AND CHARINDEX(N'EXEC sys.sp_executesql',st.text)=0
        GROUP BY qs.query_hash,qs.query_plan_hash,qs.plan_generation_num
        ORDER BY 1,2,3
    """, target.value, marker)]
    return {"schedulers": schedulers, "cached_pages": cache, "plans": plans}
