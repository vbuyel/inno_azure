"""Idempotent Bronze layer ingestion from CSV, JSON, and Parquet into Delta Lake."""

from __future__ import annotations

from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from processing.io_formats import (
    read_csv_orders,
    read_json_customers,
    read_parquet_products,
)


def _escape_sql_literal(value: str) -> str:
    return value.replace("'", "''")


def _write_bronze_delta_idempotent(
    spark: SparkSession,
    df: DataFrame,
    target_path: Path,
    batch_id: str,
    source_format: str,
) -> dict[str, object]:
    """Write raw source records to Bronze Delta table idempotently per batch_id."""
    enriched = (
        df.withColumn("_batch_id", F.lit(batch_id))
        .withColumn("_source_format", F.lit(source_format))
        .withColumn("_ingested_at", F.current_timestamp())
    )
    target_path = Path(target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    path_str = str(target_path)

    writer = enriched.write.format("delta").mode("overwrite")
    if DeltaTable.isDeltaTable(spark, path_str):
        safe_batch = _escape_sql_literal(batch_id)
        writer = writer.option("replaceWhere", f"_batch_id = '{safe_batch}'")

    writer.save(path_str)
    total_rows = spark.read.format("delta").load(path_str).count()
    batch_rows = (
        spark.read.format("delta")
        .load(path_str)
        .filter(F.col("_batch_id") == batch_id)
        .count()
    )
    return {
        "table_path": path_str,
        "batch_id": batch_id,
        "source_format": source_format,
        "batch_rows": batch_rows,
        "total_rows": total_rows,
    }


def ingest_to_bronze(
    spark: SparkSession,
    raw_paths: dict[str, Path],
    bronze_dir: Path,
    batch_id: str,
) -> dict[str, dict[str, object]]:
    """Ingest raw CSV orders, JSON customers, and Parquet products into Bronze Delta tables."""
    bronze_dir = Path(bronze_dir)
    orders_df = read_csv_orders(spark, raw_paths["csv"], explicit_schema=True)
    customers_df = read_json_customers(spark, raw_paths["json"], explicit_schema=True)
    products_df = read_parquet_products(spark, raw_paths["parquet"])

    return {
        "orders": _write_bronze_delta_idempotent(
            spark, orders_df, bronze_dir / "orders", batch_id, "csv"
        ),
        "customers": _write_bronze_delta_idempotent(
            spark, customers_df, bronze_dir / "customers", batch_id, "json"
        ),
        "products": _write_bronze_delta_idempotent(
            spark, products_df, bronze_dir / "products", batch_id, "parquet"
        ),
    }
