"""End-to-end idempotent Medallion orchestrator (Bronze -> Silver -> Gold)."""

from __future__ import annotations

from pathlib import Path

from pyspark.sql import SparkSession

from processing.bronze.ingest_bronze import ingest_to_bronze
from processing.gold.aggregate_gold import build_gold_layer
from processing.silver.transform_silver import build_silver_layer


def run_medallion_pipeline(
    spark: SparkSession,
    raw_paths: dict[str, Path],
    lakehouse_dir: Path,
    batch_id: str,
    fail_before_gold: bool = False,
) -> dict[str, object]:
    """Execute Bronze -> Silver -> Gold pipeline with optional failure injection before Gold."""
    lakehouse_dir = Path(lakehouse_dir)
    bronze_dir = lakehouse_dir / "bronze"
    silver_dir = lakehouse_dir / "silver"
    gold_dir = lakehouse_dir / "gold"

    bronze_summary = ingest_to_bronze(spark, raw_paths, bronze_dir, batch_id=batch_id)
    silver_summary = build_silver_layer(spark, bronze_dir, silver_dir, batch_id=batch_id)

    if fail_before_gold:
        raise RuntimeError(f"Simulated job failure before Gold stage for batch_id={batch_id}")

    gold_summary = build_gold_layer(spark, silver_dir, gold_dir)
    return {
        "batch_id": batch_id,
        "bronze": bronze_summary,
        "silver": silver_summary,
        "gold": gold_summary,
    }
