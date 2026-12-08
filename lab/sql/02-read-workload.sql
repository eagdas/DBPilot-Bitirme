:ON ERROR EXIT

-- Start the session in DBPilot_Lab. This script only reads data and DMVs.
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;

IF COALESCE(CONVERT(nvarchar(128), SERVERPROPERTY('InstanceName')), N'') <> N'DBPILOTLAB'
   OR DB_NAME() <> N'DBPilot_Lab'
   OR NOT EXISTS (
       SELECT 1 FROM sys.extended_properties
       WHERE class = 0 AND name = N'DBPilotLabDatasetVersion' AND CONVERT(int, value) = 1
   )
    THROW 51001, 'Expected DBPilot_Lab dataset version 1. No workload was run.', 1;

DECLARE @Query nvarchar(max) = N'/* DBPilotLabStage2Join */
SELECT COUNT_BIG(*) AS OrderCount, SUM(CONVERT(bigint, o.OrderStatus)) AS OrderStatusChecksum
FROM dbo.Orders AS o
JOIN dbo.Customers AS c ON c.CustomerId = o.CustomerId
WHERE o.CustomerId = @CustomerId AND o.OrderDate >= @FromDate AND o.OrderDate < @ToDate
  AND c.Region = @Region;';
DECLARE @Params nvarchar(200) = N'@CustomerId int, @FromDate date, @ToDate date, @Region char(2)';
DECLARE @FromDate date = '20240101';
DECLARE @ToDate date = '20250101';

SET STATISTICS IO ON;
SET STATISTICS TIME ON;
EXEC sys.sp_executesql @Query, @Params, @CustomerId = 1372, @FromDate = @FromDate, @ToDate = @ToDate, @Region = 'NL';
SET STATISTICS TIME OFF;
SET STATISTICS IO OFF;

DECLARE @Iteration int = 0;
WHILE @Iteration < 19
BEGIN
    EXEC sys.sp_executesql @Query, @Params, @CustomerId = 1372, @FromDate = @FromDate, @ToDate = @ToDate, @Region = 'NL';
    SET @Iteration += 1;
END;

SELECT TOP (5) qs.execution_count, qs.last_logical_reads, qs.last_worker_time AS LastCpuUs,
       qs.last_elapsed_time AS LastElapsedUs
FROM sys.dm_exec_query_stats AS qs
CROSS APPLY sys.dm_exec_plan_attributes(qs.plan_handle) AS pa
CROSS APPLY sys.dm_exec_sql_text(qs.sql_handle) AS st
WHERE pa.attribute = N'dbid' AND TRY_CONVERT(int, pa.value) = DB_ID()
  AND CHARINDEX(N'DBPilotLab' + N'Stage2Join', st.text) > 0
ORDER BY qs.last_execution_time DESC;

SELECT TOP (10) OBJECT_NAME(mid.object_id, mid.database_id) AS TableName,
       mid.equality_columns, mid.inequality_columns, mid.included_columns,
       migs.user_seeks, migs.avg_user_impact
FROM sys.dm_db_missing_index_details AS mid
JOIN sys.dm_db_missing_index_groups AS mig ON mid.index_handle = mig.index_handle
JOIN sys.dm_db_missing_index_group_stats AS migs ON mig.index_group_handle = migs.group_handle
WHERE mid.database_id = DB_ID() AND mid.object_id = OBJECT_ID(N'dbo.Orders', N'U')
ORDER BY migs.user_seeks DESC;
