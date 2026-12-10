"""Multi-format synthetic data generation and PySpark readers for CSV, JSON, and Parquet."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import random

import pyarrow as pa
import pyarrow.parquet as pq
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.types import (
    ArrayType,
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
)

CATEGORIES = ("electronics", "clothing", "home", "books", "sports")
STATUSES = ("completed", "pending", "cancelled", "refunded")
REGIONS = ("eu-west", "eu-north", "us-east", "ap-south")
TIERS = ("bronze", "silver", "gold", "platinum")
COUNTRIES = ("DE", "NL", "PL", "LT", "US")
CITIES = ("Berlin", "Amsterdam", "Warsaw", "Vilnius", "Austin")
PROMO_CODES = (None, "SAVE10", "VIP20", "WINTER5")

ORDERS_CSV_SCHEMA = StructType(
    [
        StructField("order_id", StringType(), nullable=True),
        StructField("customer_id", IntegerType(), nullable=True),
        StructField("product_id", IntegerType(), nullable=True),
        StructField("amount", DoubleType(), nullable=True),
        StructField("discount_pct", DoubleType(), nullable=True),
        StructField("currency", StringType(), nullable=True),
        StructField("status", StringType(), nullable=True),
        StructField("region", StringType(), nullable=True),
        StructField("promo_code", StringType(), nullable=True),
        StructField("order_ts", StringType(), nullable=True),
        StructField("updated_at", StringType(), nullable=True),
    ]
)

CUSTOMERS_JSON_SCHEMA = StructType(
    [
        StructField("customer_id", IntegerType(), nullable=False),
        StructField("full_name", StringType(), nullable=True),
        StructField("tier", StringType(), nullable=True),
        StructField(
            "address",
            StructType(
                [
                    StructField("city", StringType(), nullable=True),
                    StructField("country", StringType(), nullable=True),
                ]
            ),
            nullable=True,
        ),
        StructField("tags", ArrayType(StringType()), nullable=True),
        StructField("updated_at", StringType(), nullable=True),
    ]
)

PRODUCTS_PARQUET_SCHEMA = StructType(
    [
        StructField("product_id", IntegerType(), nullable=False),
        StructField("sku", StringType(), nullable=False),
        StructField("category", StringType(), nullable=False),
        StructField("unit_price", DoubleType(), nullable=False),
        StructField("updated_at", StringType(), nullable=False),
    ]
)


def generate_multiformat_datasets(
    output_dir: Path,
    num_orders: int = 500,
    num_customers: int = 100,
    num_products: int = 50,
    seed: int = 42,
) -> dict[str, Path]:
    """Generate deterministic CSV (orders), NDJSON (customers), and Parquet (products) datasets."""
    if num_orders <= 0 or num_customers <= 10 or num_products <= 0:
        raise ValueError("num_orders, num_customers (>10), and num_products must be positive")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    base_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)

    # Reserve last 10% of customers without orders so left_anti join finds non-empty results.
    active_customer_cutoff = max(1, int(num_customers * 0.9))

    csv_path = output_dir / "orders.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "order_id",
                "customer_id",
                "product_id",
                "amount",
                "discount_pct",
                "currency",
                "status",
                "region",
                "promo_code",
                "order_ts",
                "updated_at",
            ],
        )
        writer.writeheader()
        for idx in range(1, num_orders + 1):
            order_ts = base_ts + timedelta(hours=rng.randint(0, 24 * 30))
            updated_at = order_ts + timedelta(minutes=rng.randint(1, 180))
            customer_id = rng.randint(1, active_customer_cutoff)
            product_id = rng.randint(1, num_products)
            amount = round(rng.uniform(12.0, 650.0), 2)
            discount_pct: str | float = (
                "" if idx % 5 == 0 else round(rng.choice((0.0, 0.05, 0.1, 0.15)), 2)
            )
            status = rng.choice(STATUSES)
            region = rng.choice(REGIONS)
            currency = "usd" if idx % 7 == 0 else "USD"
            promo_code = rng.choice(PROMO_CODES) or ""

            # Inject deterministic dirty rows for cleansing/quarantine verification.
            if idx % 50 == 0:
                amount = -25.0
            if idx % 13 == 0:
                status = f"  {status.upper()} "
                region = f" {region.upper()}  "

            writer.writerow(
                {
                    "order_id": f"ORD-{idx:06d}",
                    "customer_id": customer_id,
                    "product_id": product_id,
                    "amount": amount,
                    "discount_pct": discount_pct,
                    "currency": currency,
                    "status": status,
                    "region": region,
                    "promo_code": promo_code,
                    "order_ts": order_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "updated_at": updated_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )

    json_path = output_dir / "customers.json"
    with json_path.open("w", encoding="utf-8") as fh:
        for cid in range(1, num_customers + 1):
            idx = (cid - 1) % len(COUNTRIES)
            tags = ["retail"]
            if cid % 4 == 0:
                tags.append("vip")
            if cid % 3 == 0:
                tags.append("newsletter")
            record = {
                "customer_id": cid,
                "full_name": f"  customer {cid:04d}  ",
                "tier": rng.choice(TIERS),
                "address": {
                    "city": CITIES[idx],
                    "country": COUNTRIES[idx],
                },
                "tags": tags,
                "updated_at": (base_ts + timedelta(hours=cid)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            fh.write(json.dumps(record) + "\n")

    parquet_path = output_dir / "products.parquet"
    product_rows = []
    for pid in range(1, num_products + 1):
        product_rows.append(
            {
                "product_id": pid,
                "sku": f"SKU-{pid:04d}",
                "category": CATEGORIES[(pid - 1) % len(CATEGORIES)],
                "unit_price": round(rng.uniform(10.0, 400.0), 2),
                "updated_at": (base_ts + timedelta(minutes=pid * 10)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            }
        )
    arrow_schema = pa.schema(
        [
            pa.field("product_id", pa.int32(), nullable=False),
            pa.field("sku", pa.string(), nullable=False),
            pa.field("category", pa.string(), nullable=False),
            pa.field("unit_price", pa.float64(), nullable=False),
            pa.field("updated_at", pa.string(), nullable=False),
        ]
    )
    table = pa.Table.from_pylist(product_rows, schema=arrow_schema)
    pq.write_table(table, parquet_path)

    return {
        "csv": csv_path,
        "json": json_path,
        "parquet": parquet_path,
    }


def read_csv_orders(
    spark: SparkSession,
    path: Path,
    explicit_schema: bool = True,
) -> DataFrame:
    """Read orders CSV file with optional explicit StructType enforcement."""
    reader = spark.read.option("header", "true").option("emptyValue", "")
    if explicit_schema:
        reader = reader.schema(ORDERS_CSV_SCHEMA)
    else:
        reader = reader.option("inferSchema", "true")
    return reader.csv(str(path))


def read_json_customers(
    spark: SparkSession,
    path: Path,
    explicit_schema: bool = True,
) -> DataFrame:
    """Read nested customer NDJSON file with StructType and ArrayType support."""
    reader = spark.read
    if explicit_schema:
        reader = reader.schema(CUSTOMERS_JSON_SCHEMA)
    else:
        reader = reader.option("inferSchema", "true")
    return reader.json(str(path))


def read_parquet_products(spark: SparkSession, path: Path) -> DataFrame:
    """Read typed Parquet product catalog."""
    return spark.read.parquet(str(path))


def inspect_multiformat_reads(
    spark: SparkSession,
    paths: dict[str, Path],
) -> dict[str, dict[str, object]]:
    """Read CSV, JSON, and Parquet sources and return row counts and schema summaries."""
    orders_df = read_csv_orders(spark, paths["csv"], explicit_schema=True)
    customers_df = read_json_customers(spark, paths["json"], explicit_schema=True)
    products_df = read_parquet_products(spark, paths["parquet"])

    datasets = {
        "csv_orders": orders_df,
        "json_customers": customers_df,
        "parquet_products": products_df,
    }
    summary: dict[str, dict[str, object]] = {}
    for name, df in datasets.items():
        count = df.count()
        if count <= 0:
            raise ValueError(f"Expected non-empty dataset for {name}, got {count}")
        summary[name] = {
            "row_count": count,
            "columns": [(field.name, field.dataType.simpleString()) for field in df.schema.fields],
        }
    return summary
