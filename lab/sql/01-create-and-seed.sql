:ON ERROR EXIT

-- Run only after approval on the intended local SQL Server instance via sqlcmd -b.
USE [master];
GO

IF COALESCE(CONVERT(nvarchar(128), SERVERPROPERTY('InstanceName')), N'') <> N'DBPILOTLAB'
    THROW 51002, 'Expected the DBPILOTLAB SQL Server instance.', 1;

IF DB_ID(N'DBPilot_Lab') IS NOT NULL
    THROW 51000, 'DBPilot_Lab already exists. Existing data has been left untouched.', 1;

EXEC(N'CREATE DATABASE [DBPilot_Lab]');
GO

USE [DBPilot_Lab];
GO

SET NOCOUNT ON;
SET XACT_ABORT ON;

BEGIN TRANSACTION;

CREATE TABLE dbo.Customers (
    CustomerId int NOT NULL CONSTRAINT PK_Customers PRIMARY KEY,
    CustomerName nvarchar(80) NOT NULL,
    Region char(2) NOT NULL
);

CREATE TABLE dbo.Products (
    ProductId int NOT NULL CONSTRAINT PK_Products PRIMARY KEY,
    ProductName nvarchar(80) NOT NULL,
    ListPrice decimal(12, 2) NOT NULL CONSTRAINT CK_Products_ListPrice CHECK (ListPrice > 0)
);

CREATE TABLE dbo.Orders (
    OrderId int NOT NULL CONSTRAINT PK_Orders PRIMARY KEY,
    CustomerId int NOT NULL CONSTRAINT FK_Orders_Customers REFERENCES dbo.Customers (CustomerId),
    OrderDate date NOT NULL,
    OrderStatus tinyint NOT NULL CONSTRAINT CK_Orders_OrderStatus CHECK (OrderStatus BETWEEN 0 AND 2)
);

CREATE TABLE dbo.OrderDetails (
    OrderId int NOT NULL CONSTRAINT FK_OrderDetails_Orders REFERENCES dbo.Orders (OrderId),
    LineNumber tinyint NOT NULL,
    ProductId int NOT NULL CONSTRAINT FK_OrderDetails_Products REFERENCES dbo.Products (ProductId),
    Quantity smallint NOT NULL CONSTRAINT CK_OrderDetails_Quantity CHECK (Quantity > 0),
    UnitPrice decimal(12, 2) NOT NULL CONSTRAINT CK_OrderDetails_UnitPrice CHECK (UnitPrice > 0),
    CONSTRAINT PK_OrderDetails PRIMARY KEY (OrderId, LineNumber)
);

-- Dataset version 1. The seed and date origin are fixed values.
DECLARE @Seed int = 2026;
DECLARE @DateOrigin date = DATEFROMPARTS(2024, 1, 1);

INSERT dbo.Customers (CustomerId, CustomerName, Region)
SELECT value, CONCAT(N'Synthetic customer ', value),
       CASE (value + @Seed) % 4 WHEN 0 THEN 'TR' WHEN 1 THEN 'DE' WHEN 2 THEN 'NL' ELSE 'PL' END
FROM GENERATE_SERIES(1, 2000);

INSERT dbo.Products (ProductId, ProductName, ListPrice)
SELECT value, CONCAT(N'Synthetic product ', value),
       CONVERT(decimal(12, 2), (100 + (value * 83 + @Seed) % 30000) / 100.0)
FROM GENERATE_SERIES(1, 200);

-- Keep the customer/date index absent in the baseline. Customer 1372 is a selective case.
INSERT dbo.Orders (OrderId, CustomerId, OrderDate, OrderStatus)
SELECT value,
       CASE WHEN value % 5 = 0 THEN 1 + ((value / 5) * 37 + @Seed) % 20
            ELSE 21 + ((value - value / 5 - 1) * 53 + @Seed) % 1980 END,
       DATEADD(day, (value * 13 + @Seed) % 730, @DateOrigin),
       (value / 97 + value * 11 + @Seed) % 3
FROM GENERATE_SERIES(1, 60000);

INSERT dbo.OrderDetails (OrderId, LineNumber, ProductId, Quantity, UnitPrice)
SELECT o.OrderId, l.LineNumber, p.ProductId, 1 + (o.OrderId + l.LineNumber + @Seed) % 5, p.ListPrice
FROM dbo.Orders AS o
CROSS JOIN (VALUES (1), (2), (3)) AS l (LineNumber)
JOIN dbo.Products AS p ON p.ProductId = 1 + (o.OrderId * 29 + l.LineNumber * 17 + @Seed) % 200;

EXEC sys.sp_addextendedproperty @name = N'DBPilotLabDatasetVersion', @value = 1;

COMMIT TRANSACTION;

SELECT N'Customers' AS TableName, COUNT_BIG(*) AS SeededRows FROM dbo.Customers
UNION ALL SELECT N'Products', COUNT_BIG(*) FROM dbo.Products
UNION ALL SELECT N'Orders', COUNT_BIG(*) FROM dbo.Orders
UNION ALL SELECT N'OrderDetails', COUNT_BIG(*) FROM dbo.OrderDetails;
