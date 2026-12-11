SELECT COUNT_BIG(*) AS OrderCount, SUM(CONVERT(bigint, o.OrderStatus)) AS OrderStatusChecksum
FROM dbo.Orders o JOIN dbo.Customers c ON c.CustomerId=o.CustomerId
WHERE o.CustomerId=@customer AND o.OrderDate>=@fromDate AND o.OrderDate<@toDate
  AND c.Region=@region;
