# SPDX-License-Identifier: AGPL-3.0-or-later
"""The schema of the sample model: columns and types, relationships, date table, key columns."""

# Column types: int, num, text, date, bool.
COLUMNS: dict[str, dict[str, str]] = {
    "Sales": {
        "OrderId": "int",
        "OrderDate": "date",
        "CustomerId": "int",
        "ProductId": "int",
        "Region": "text",
        "Status": "text",
        "Quantity": "int",
        "UnitPrice": "int",
        "Amount": "int",
        "DiscountPct": "int",
    },
    "Customers": {"Id": "int", "Name": "text", "Country": "text", "Segment": "text"},
    "Products": {
        "Id": "int",
        "Name": "text",
        "Category": "text",
        "ListPrice": "int",
        "UnitCost": "int",
    },
    "Calendar": {
        "Date": "date",
        "Year": "int",
        "Quarter": "int",
        "Month": "int",
        "MonthName": "text",
        "YearMonth": "text",
        "Day": "int",
    },
}
FACT = "Sales"
# (fact column, dimension, dimension column): many-to-one, filters flow from the "one" side.
RELATIONSHIPS = {
    "Customers": ("CustomerId", "Id"),
    "Products": ("ProductId", "Id"),
    "Calendar": ("OrderDate", "Date"),
}
DATE_TABLE = "Calendar"
DATE_COLUMN = "Date"
FACT_DATE = "OrderDate"
KEYS = {"Sales": "OrderId", "Customers": "Id", "Products": "Id", "Calendar": "Date"}

# Measures of the model (FR-MODEL-011), in the language itself.
MEASURES: dict[str, str] = {
    "Total revenue": "SUM(Sales[Amount])",
    "Order count": "COUNTROWS(Sales)",
    "Units": "SUM(Sales[Quantity])",
    "Customer count": "DISTINCTCOUNT(Sales[CustomerId])",
    "Average basket": "DIVIDE([Total revenue], [Order count])",
    "Total cost": "SUM(Sales[Quantity] * Products[UnitCost])",
    "Margin": "[Total revenue] - [Total cost]",
    "Margin pct": "DIVIDE([Margin], [Total revenue])",
    "Revenue West": 'CALCULATE([Total revenue], Sales[Region] = "West")',
    "Revenue all": "CALCULATE([Total revenue], ALL())",
    "Share of total": "DIVIDE([Total revenue], [Revenue all])",
    "Revenue last year": "CALCULATE([Total revenue], SAMEPERIODLASTYEAR())",
    "Growth": "DIVIDE([Total revenue] - [Revenue last year], [Revenue last year])",
    "Revenue YTD": "CALCULATE([Total revenue], YTD())",
    "Loop A": "[Loop B] + 1",
    "Loop B": "[Loop A] + 1",
}
