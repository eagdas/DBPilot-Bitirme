from datetime import date

from ..safety import TWINS, Target
from .model import Index, Profile, Workload


LAB_TABLES = {
    "Customers": ("CustomerId",),
    "Products": ("ProductId",),
    "Orders": ("OrderId",),
    "OrderDetails": ("OrderId", "LineNumber"),
}

LAB = Profile(
    "lab", Target.SOURCE, TWINS, Index("dbo", "Orders", "IX_Orders_CustomerId_OrderDate", ("CustomerId", "OrderDate")), (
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
    ),
)
