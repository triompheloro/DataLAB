# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seeded generator of the reference dataset (WP-S1): 30 mixed columns, written as the extract of
query-engine.md: Parquet, Zstandard, row groups of about one million rows, column statistics.

An extract version is a directory of files of FILE_ROWS rows each (the last may be shorter), as an
incremental refresh produces. The same seed gives byte-identical files: every row group draws from
its own random stream, derived from (seed, file index, row group index).

Usage: generate.py OUTPUT_DIR ROWS [SEED]
"""

import sys
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

FILE_ROWS = 5_000_000
ROW_GROUP_ROWS = 1_000_000
COMPRESSION = "zstd"
COMPRESSION_LEVEL = 3
EPOCH = np.datetime64("2020-01-01")
DAYS = 1826  # five years of order dates

SCHEMA = pa.schema(
    [
        ("id", pa.int64()),
        ("order_date", pa.date32()),
        ("order_ts", pa.timestamp("us")),
        ("ship_date", pa.date32()),
        ("country", pa.string()),
        ("region", pa.string()),
        ("channel", pa.string()),
        ("category", pa.string()),
        ("subcategory", pa.string()),
        ("product", pa.string()),
        ("customer_id", pa.int64()),
        ("segment", pa.string()),
        ("status", pa.string()),
        ("payment", pa.string()),
        ("currency", pa.string()),
        ("quantity", pa.int32()),
        ("unit_price", pa.float64()),
        ("discount", pa.float64()),
        ("amount", pa.float64()),
        ("cost", pa.float64()),
        ("tax", pa.float64()),
        ("shipping", pa.decimal128(12, 2)),
        ("rating", pa.int8()),
        ("is_returned", pa.bool_()),
        ("is_gift", pa.bool_()),
        ("weight_kg", pa.float32()),
        ("lead_days", pa.int16()),
        ("sales_rep", pa.string()),
        ("promo_code", pa.string()),
        ("comment", pa.string()),
    ]
)
if len(SCHEMA) != 30:
    raise RuntimeError("the reference dataset has 30 columns")


def _vocab(prefix: str, count: int, width: int) -> list[str]:
    return [f"{prefix}{i:0{width}d}" for i in range(count)]


def _zipf(count: int) -> np.ndarray:
    weights = 1.0 / np.arange(1, count + 1)
    return weights / weights.sum()


# Fixed vocabularies: they do not depend on the seed.
COUNTRY = _vocab("C", 50, 2)
REGION = _vocab("R", 8, 1)
CHANNEL = ["web", "store", "phone", "partner", "app", "marketplace"]
CATEGORY = _vocab("cat-", 20, 2)
SUBCATEGORY = _vocab("sub-", 200, 3)
PRODUCT = _vocab("P-", 5_000, 5)
SEGMENT = ["consumer", "corporate", "small business", "public", "education"]
STATUS = ["new", "paid", "shipped", "delivered", "cancelled", "refunded"]
PAYMENT = ["card", "transfer", "cash", "voucher"]
CURRENCY = ["EUR", "USD", "GBP", "CHF", "JPY", "CAD", "AUD", "SEK"]
SALES_REP = _vocab("rep-", 500, 3)
PROMO = _vocab("PROMO", 100, 3)
WORDS = _vocab("w", 800, 3)
CUSTOMERS = 1_000_000


def _comments() -> list[str]:
    # 20,000 distinct comments of 3 to 8 words, from a fixed stream (independent of the seed).
    rng = np.random.Generator(np.random.PCG64(123456789))
    out = []
    for _ in range(20_000):
        n = int(rng.integers(3, 9))
        out.append(" ".join(WORDS[i] for i in rng.integers(0, len(WORDS), n)))
    return out


COMMENT = _comments()


def _pick(rng: np.random.Generator, vocab: list[str], n: int, p: np.ndarray | None = None):
    index = rng.choice(len(vocab), size=n, p=p)
    return pa.array(vocab, pa.string()).take(pa.array(index))


def row_group(seed: int, file_index: int, group_index: int, first_id: int, n: int) -> pa.Table:
    """One row group of n rows. Pure function of its arguments."""
    rng = np.random.Generator(
        np.random.PCG64(np.random.SeedSequence([seed, file_index, group_index]))
    )
    day = rng.integers(0, DAYS, n)
    second = rng.integers(0, 86_400, n)
    lead = rng.integers(0, 31, n)
    quantity = rng.integers(1, 21, n)
    unit_price = np.round(rng.lognormal(3.0, 0.8, n), 2)
    discount = np.round(rng.integers(0, 51, n) / 100.0, 2)
    amount = np.round(quantity * unit_price * (1.0 - discount), 2)
    cost = np.round(amount * rng.uniform(0.4, 0.9, n), 2)
    tax = np.round(amount * 0.2, 2)
    shipping = rng.integers(0, 5_000, n)
    rating = rng.integers(1, 6, n).astype(np.int8)
    promo = _pick(rng, PROMO, n)
    columns = {
        "id": pa.array(np.arange(first_id, first_id + n, dtype=np.int64)),
        "order_date": pa.array((EPOCH + day.astype("timedelta64[D]")).astype("datetime64[D]")),
        "order_ts": pa.array(
            (EPOCH + day.astype("timedelta64[D]")).astype("datetime64[us]")
            + (second * 1_000_000).astype("timedelta64[us]")
        ),
        "ship_date": pa.array(
            (EPOCH + (day + lead).astype("timedelta64[D]")).astype("datetime64[D]")
        ),
        "country": _pick(rng, COUNTRY, n, _zipf(len(COUNTRY))),
        "region": _pick(rng, REGION, n),
        "channel": _pick(rng, CHANNEL, n, _zipf(len(CHANNEL))),
        "category": _pick(rng, CATEGORY, n),
        "subcategory": _pick(rng, SUBCATEGORY, n),
        "product": _pick(rng, PRODUCT, n),
        "customer_id": pa.array(rng.integers(0, CUSTOMERS, n, dtype=np.int64)),
        "segment": _pick(rng, SEGMENT, n),
        "status": _pick(rng, STATUS, n, _zipf(len(STATUS))),
        "payment": _pick(rng, PAYMENT, n),
        "currency": _pick(rng, CURRENCY, n, _zipf(len(CURRENCY))),
        "quantity": pa.array(quantity.astype(np.int32)),
        "unit_price": pa.array(unit_price),
        "discount": pa.array(discount),
        "amount": pa.array(amount),
        "cost": pa.array(cost),
        "tax": pa.array(tax),
        "shipping": pa.array(shipping / 100.0).cast(pa.decimal128(12, 2), safe=False),
        "rating": pa.array(rating, mask=rng.random(n) < 0.3),
        "is_returned": pa.array(rng.random(n) < 0.05),
        "is_gift": pa.array(rng.random(n) < 0.1),
        "weight_kg": pa.array(np.round(rng.gamma(2.0, 1.5, n), 3).astype(np.float32)),
        "lead_days": pa.array(lead.astype(np.int16)),
        "sales_rep": _pick(rng, SALES_REP, n),
        "promo_code": pc.if_else(
            pa.array(rng.random(n) < 0.7), pa.scalar(None, pa.string()), promo
        ),
        "comment": _pick(rng, COMMENT, n),
    }
    return pa.table(columns, schema=SCHEMA)


def write_file(
    path: Path, seed: int, file_index: int, first_id: int, rows: int, group_rows: int
) -> None:
    with pq.ParquetWriter(
        path,
        SCHEMA,
        compression=COMPRESSION,
        compression_level=COMPRESSION_LEVEL,
        write_statistics=True,
        use_dictionary=True,
        data_page_version="2.0",
    ) as writer:
        done = 0
        group = 0
        while done < rows:
            n = min(group_rows, rows - done)
            table = row_group(seed, file_index, group, first_id + done, n)
            writer.write_table(table, row_group_size=n)
            done += n
            group += 1


def generate(
    out: Path,
    rows: int,
    seed: int = 1,
    file_rows: int = FILE_ROWS,
    group_rows: int = ROW_GROUP_ROWS,
) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    files = []
    first = 0
    index = 0
    while first < rows:
        n = min(file_rows, rows - first)
        path = out / f"part-{index:05d}.parquet"
        write_file(path, seed, index, first, n, group_rows)
        files.append(path)
        first += n
        index += 1
    return files


if __name__ == "__main__":
    target = Path(sys.argv[1])
    total = int(sys.argv[2])
    chosen_seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    for produced in generate(target, total, chosen_seed):
        print(produced, produced.stat().st_size, flush=True)
