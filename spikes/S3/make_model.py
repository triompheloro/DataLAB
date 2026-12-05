# SPDX-License-Identifier: AGPL-3.0-or-later
"""The fixed sample model of test-strategy.md, "Test data": Sales, Customers, Products, Calendar.

Every value is a closed-form function of the row number, so the totals can be derived by hand
(see model/README-free comment below and the known totals asserted in test_model.py). No
randomness, no clock. Run `python make_model.py` to rewrite the files under model/.

Hand-derived totals (the proof is in the report):
- 1,200 Sales rows, order ids 1..1200.
- Quantity is i % 5 + 1: 240 full cycles of 1+2+3+4+5, so the sum of Quantity is 3,600.
- UnitPrice is 10 * (i % 6 + 1). 5 and 6 are coprime, so over each block of 30 rows every pair
  (quantity, price index) occurs once: the sum of Amount (= Quantity * UnitPrice) per block is
  10 * (1+2+3+4+5) * (1+2+3+4+5+6) = 3,150, and 1,200 rows are 40 blocks: 126,000.
"""

import csv
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent / "model"
N_SALES = 1200
FIRST_DAY = date(2023, 1, 1)
LAST_DAY = date(2024, 12, 31)
REGIONS = ["West", "East", "North", "South"]
COUNTRY = {1: "FR", 2: "FR", 3: "FR", 4: "DE", 5: "DE", 6: "US", 7: "US", 8: "JP"}
CATEGORY = {
    1: "Hardware",
    2: "Hardware",
    3: "Software",
    4: "Software",
    5: "Services",
    6: "Services",
}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def calendar_rows() -> list[dict[str, object]]:
    rows = []
    day = FIRST_DAY
    while day <= LAST_DAY:
        rows.append(
            {
                "Date": day.isoformat(),
                "Year": day.year,
                "Quarter": (day.month - 1) // 3 + 1,
                "Month": day.month,
                "MonthName": MONTHS[day.month - 1],
                "YearMonth": f"{day.year}-{day.month:02d}",
                "Day": day.day,
            }
        )
        day += timedelta(days=1)
    return rows


def customer_rows() -> list[dict[str, object]]:
    return [
        {
            "Id": c,
            "Name": f"Customer {c}",
            "Country": COUNTRY[c],
            "Segment": "Retail" if c % 2 == 1 else "Corporate",
        }
        for c in range(1, 9)
    ]


def product_rows() -> list[dict[str, object]]:
    return [
        {
            "Id": p,
            "Name": f"Product {p}",
            "Category": CATEGORY[p],
            "ListPrice": 10 * p,
            "UnitCost": 5 * p,
        }
        for p in range(1, 7)
    ]


def sale_rows() -> list[dict[str, object]]:
    rows = []
    for i in range(1, N_SALES + 1):
        quantity = i % 5 + 1
        price = 10 * (i % 6 + 1)
        status = ["Paid", "Paid", "Paid", "Open", "Refunded"][i % 5]
        rows.append(
            {
                "OrderId": i,
                "OrderDate": (FIRST_DAY + timedelta(days=i * 37 % 700)).isoformat(),
                # customer 8 never buys; the last order has no customer (an orphan foreign key)
                "CustomerId": "" if i == N_SALES else i % 7 + 1,
                "ProductId": i % 6 + 1,
                "Region": REGIONS[i % 4],
                "Status": "" if i % 13 == 0 else status,
                "Quantity": quantity,
                "UnitPrice": price,
                "Amount": quantity * price,
                "DiscountPct": "" if i % 10 == 0 else (i // 3 % 4) * 5,
            }
        )
    return rows


def write(name: str, rows: list[dict[str, object]]) -> None:
    HERE.mkdir(exist_ok=True)
    with (HERE / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    write("Calendar", calendar_rows())
    write("Customers", customer_rows())
    write("Products", product_rows())
    write("Sales", sale_rows())


if __name__ == "__main__":
    main()
