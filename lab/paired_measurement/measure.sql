IF DB_NAME() <> @pTarget OR SYSUTCDATETIME() >= @pDeadline OR NOT EXISTS (
    SELECT 1 FROM sys.extended_properties WHERE class=0 AND name=N'DBPilotTwinOwnership'
        AND CONVERT(nvarchar(256),value)=@pOwner
)
    THROW 51051, 'Diagnostic target or deadline mismatch.', 1;

EXEC sys.sp_executesql @pStmt, N'@customer int, @fromDate date, @toDate date, @region char(2)',
    @customer=@pCustomer, @fromDate=@pFrom, @toDate=@pTo, @region=@pRegion;
