from datetime import date
from decimal import Decimal

from ..safety import AW_TWINS, Target
from .model import Index, Profile, Workload


ADVENTUREWORKS = Profile(
    "adventureworks", Target.ADVENTUREWORKS, AW_TWINS,
    Index("Sales", "SalesOrderHeader", "IX_AW2022_SalesOrderHeader_TerritoryID_OrderDate",
          ("TerritoryID", "OrderDate"), ("TotalDue",)), (
        Workload(
            "bolgesel_satis_okuma", "okuma", """
            SELECT COUNT_BIG(*) AS OrderCount, SUM(CONVERT(decimal(19,4),TotalDue)) AS GrossTotal
            FROM Sales.SalesOrderHeader
            WHERE TerritoryID=@territory AND OrderDate>=@fromDate AND OrderDate<@toDate;
            """,
            "@territory int, @fromDate date, @toDate date",
            {"territory": 6, "fromDate": date(2013, 7, 1), "toDate": date(2014, 1, 1)},
            (1675, Decimal("3687186.5903")),
        ),
        Workload(
            "satis_siparisi_ekleme", "ekleme", """
            INSERT Sales.SalesOrderHeader (SalesOrderID, OrderDate, DueDate, Status, OnlineOrderFlag,
                CustomerID, SalesPersonID, TerritoryID, BillToAddressID, ShipToAddressID, ShipMethodID,
                CurrencyRateID, SubTotal, TaxAmt, Freight, ModifiedDate)
            SELECT SalesOrderID-@firstOrder+@firstNewOrder, OrderDate, DueDate, 1, OnlineOrderFlag,
                CustomerID, SalesPersonID, TerritoryID, BillToAddressID, ShipToAddressID, ShipMethodID,
                CurrencyRateID, SubTotal, TaxAmt, Freight, OrderDate
            FROM Sales.SalesOrderHeader WHERE SalesOrderID BETWEEN @firstOrder AND @lastOrder;
            """,
            "@firstOrder int, @lastOrder int, @firstNewOrder int",
            {"firstOrder": 60000, "lastOrder": 60255, "firstNewOrder": 1},
            256, identity_insert=("Sales", "SalesOrderHeader"),
        ),
        Workload(
            "satis_tarihi_guncelleme", "guncelleme", """
            UPDATE Sales.SalesOrderHeader SET OrderDate=DATEADD(day,@days,OrderDate)
            WHERE SalesOrderID BETWEEN @firstOrder AND @lastOrder;
            """,
            "@days int, @firstOrder int, @lastOrder int",
            {"days": -1, "firstOrder": 60000, "lastOrder": 60255},
            256,
        ),
    ),
)
