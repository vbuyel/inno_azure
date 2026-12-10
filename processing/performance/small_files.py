"""Small Files Problem reproduction and compaction using Delta OPTIMIZE + VACUUM."""

from __future__ import annotations

from pathlib import Path
import statistics
import time

from delta.tables import DeltaTable
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from processing.spark_session import spark_conf_override


def _parquet_file_stats(table_path: Path) -> dict[str, object]:
    """Count non-hidden Parquet data files in table_path and compute total/avg byte sizes."""
    files = [p for p in table_path.rglob("*.parquet") if "_delta_log" not in p.parts]
    sizes = [p.stat().st_size for p in files]
    total_bytes = sum(sizes)
    avg_bytes = round(statistics.mean(sizes), 2) if sizes else 0.0
    return {
        "file_count": len(files),
        "total_bytes": total_bytes,
        "avg_file_bytes": avg_bytes,
    }


def _benchmark_scan(spark: SparkSession, table_path: Path) -> tuple[float, int, float]:
    """Time a full Delta scan aggregation and return (elapsed_ms, row_count, total_amount)."""
    t0 = time.perf_counter()
    row = (
        spark.read.format("delta")
        .load(str(table_path))
        .agg(
            F.count("*").alias("cnt"),
            F.round(F.sum("amount"), 2).alias("total_amount"),
        )
        .collect()[0]
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return elapsed_ms, int(row["cnt"]), float(row["total_amount"] or 0.0)


def run_small_files_experiment(
    spark: SparkSession,
    table_path: Path,
    num_small_files: int = 100,
    total_rows: int = 5_000,
) -> dict[str, object]:
    """Create a fragmented Delta table, compact with OPTIMIZE, and reclaim files with VACUUM."""
    table_path = Path(table_path)
    path_str = str(table_path)

    df = spark.range(0, total_rows).select(
        F.col("id").alias("event_id"),
        F.format_string("CUST-%04d", F.col("id") % 200).alias("customer_id"),
        ((F.col("id") % 500) + F.lit(1.5)).cast("double").alias("amount"),
    )
    df.repartition(num_small_files).write.format("delta").mode("overwrite").save(path_str)

    before_stats = _parquet_file_stats(table_path)
    before_read_ms, before_rows, before_sum = _benchmark_scan(spark, table_path)

    delta_tbl = DeltaTable.forPath(spark, path_str)
    opt_row = delta_tbl.optimize().executeCompaction().collect()[0]
    metrics_raw = opt_row["metrics"] if "metrics" in opt_row.asDict() else None
    metrics = metrics_raw.asDict(recursive=True) if metrics_raw is not None else {}

    after_opt_read_ms, after_opt_rows, after_opt_sum = _benchmark_scan(spark, table_path)

    with spark_conf_override(
        spark, {"spark.databricks.delta.retentionDurationCheck.enabled": "false"}
    ):
        delta_tbl.vacuum(0)

    after_vacuum_stats = _parquet_file_stats(table_path)
    after_vacuum_read_ms, after_vac_rows, after_vac_sum = _benchmark_scan(spark, table_path)

    data_unchanged = (
        (before_rows, before_sum)
        == (after_opt_rows, after_opt_sum)
        == (
            after_vac_rows,
            after_vac_sum,
        )
    )

    return {
        "table_path": path_str,
        "target_small_files": num_small_files,
        "total_rows": total_rows,
        "data_unchanged": data_unchanged,
        "before_optimize": {
            **before_stats,
            "read_ms": before_read_ms,
        },
        "optimize_metrics": {
            "num_files_added": int(metrics.get("numFilesAdded", 0)) if metrics else 0,
            "num_files_removed": int(metrics.get("numFilesRemoved", 0)) if metrics else 0,
            "read_ms": after_opt_read_ms,
        },
        "after_vacuum": {
            **after_vacuum_stats,
            "read_ms": after_vacuum_read_ms,
        },
    }
