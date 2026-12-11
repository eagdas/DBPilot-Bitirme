SELECT CONVERT(nvarchar(128),SERVERPROPERTY('MachineName')) AS Machine,
    CONVERT(nvarchar(128),SERVERPROPERTY('InstanceName')) AS Instance,
    CONVERT(int,SERVERPROPERTY('ProductMajorVersion')) AS MajorVersion,
    CONVERT(nvarchar(128),SERVERPROPERTY('Edition')) AS Edition,
    DB_NAME() AS Target, CONVERT(nvarchar(32),CONNECTIONPROPERTY('net_transport')) AS Transport,
    CONVERT(nvarchar(32),CONNECTIONPROPERTY('auth_scheme')) AS AuthScheme,
    s.transaction_isolation_level AS IsolationLevel, @@OPTIONS AS SessionOptions, @@LANGUAGE AS SessionLanguage,
    @@LOCK_TIMEOUT AS LockTimeoutMs, @@TRANCOUNT AS OpenTransactions, @@SPID AS SessionId,
    c.net_packet_size AS PacketSize, c.encrypt_option AS EncryptOption,
    d.is_auto_close_on AS AutoClose, CONVERT(nvarchar(256),ep.value) AS OwnerMarker
FROM sys.dm_exec_sessions s JOIN sys.databases d ON d.database_id=DB_ID()
JOIN sys.dm_exec_connections c ON c.session_id=s.session_id AND c.parent_connection_id IS NULL
CROSS JOIN sys.extended_properties ep
WHERE s.session_id=@@SPID AND ep.class=0 AND ep.name=N'DBPilotTwinOwnership';
