"""Benchmark BroadcastHashJoin vs SortMergeJoin vs ShuffledHashJoin."""

from __future__ import annotations

import statistics
import time

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from processing.spark_session import spark_conf_override


def _run_timed_join(
    join_df: DataFrame,
    expected_operator: str,
    iterations: int,
) -> dict[str, object]:
    """Execute join action multiple times and inspect executed physical plan."""
    timings_ms: list[float] = []
    checksum: tuple[int, float] = (0, 0.0)

    for _ in range(iterations):
        t0 = time.perf_counter()
        row = join_df.agg(
            F.count("*").alias("cnt"),
            F.round(F.sum("amount"), 2).alias("total_amount"),
        ).collect()[0]
        timings_ms.append((time.perf_counter() - t0) * 1000.0)
        checksum = (int(row["cnt"]), float(row["total_amount"] or 0.0))

    plan_str = join_df._jdf.queryExecution().executedPlan().toString()
    return {
        "expected_operator": expected_operator,
        "operator_verified": expected_operator in plan_str,
        "exchange_count": plan_str.count("Exchange"),
        "mean_ms": round(statistics.mean(timings_ms), 2),
        "min_ms": round(min(timings_ms), 2),
        "row_count": checksum[0],
        "total_amount": checksum[1],
    }


def benchmark_join_strategies(
    spark: SparkSession,
    fact_rows: int = 80_000,
    dim_rows: int = 2_000,
    iterations: int = 2,
    shuffle_partitions: int = 8,
) -> dict[str, object]:
    """Measure latency and shuffle exchanges across Broadcast, SortMerge, and ShuffleHash joins."""
    fact_df = (
        spark.range(0, fact_rows)
        .select(
            ((F.col("id") % F.lit(dim_rows)) + F.lit(1)).alias("customer_id"),
            ((F.col("id") % 200) + F.lit(5.0)).cast("double").alias("amount"),
        )
        .cache()
    )
    dim_df = (
        spark.range(1, dim_rows + 1)
        .select(
            F.col("id").alias("customer_id"),
            F.format_string("TIER-%d", F.col("id") % 4).alias("tier"),
        )
        .cache()
    )
    fact_df.count()
    dim_df.count()

    # Warm up JVM/Catalyst once before collecting timings.
    fact_df.join(F.broadcast(dim_df), on="customer_id").count()

    try:
        results: dict[str, dict[str, object]] = {}

        # 1. BroadcastHashJoin
        with spark_conf_override(
            spark,
            {
                "spark.sql.adaptive.enabled": "false",
                "spark.sql.shuffle.partitions": str(shuffle_partitions),
            },
        ):
            bhj_df = fact_df.join(F.broadcast(dim_df), on="customer_id", how="inner")
            results["broadcast_hash"] = _run_timed_join(
                bhj_df, "BroadcastHashJoin", iterations
            )

        # 2. SortMergeJoin
        with spark_conf_override(
            spark,
            {
                "spark.sql.autoBroadcastJoinThreshold": "-1",
                "spark.sql.adaptive.enabled": "false",
                "spark.sql.join.preferSortMergeJoin": "true",
                "spark.sql.shuffle.partitions": str(shuffle_partitions),
            },
        ):
            smj_df = fact_df.join(dim_df.hint("MERGE"), on="customer_id", how="inner")
            results["sort_merge"] = _run_timed_join(smj_df, "SortMergeJoin", iterations)

        # 3. ShuffledHashJoin
        with spark_conf_override(
            spark,
            {
                "spark.sql.autoBroadcastJoinThreshold": "-1",
                "spark.sql.adaptive.enabled": "false",
                "spark.sql.join.preferSortMergeJoin": "false",
                "spark.sql.shuffle.partitions": str(shuffle_partitions),
            },
        ):
            shj_df = fact_df.join(dim_df.hint("SHUFFLE_HASH"), on="customer_id", how="inner")
            results["shuffle_hash"] = _run_timed_join(
                shj_df, "ShuffledHashJoin", iterations
            )

        checksums = {(r["row_count"], r["total_amount"]) for r in results.values()}
        ranking = sorted(results.items(), key=lambda item: float(item[1]["mean_ms"]))

        return {
            "fact_rows": fact_rows,
            "dim_rows": dim_rows,
            "iterations": iterations,
            "checksums_identical": len(checksums) == 1,
            "fastest_strategy": ranking[0][0],
            "strategies": results,
        }
    finally:
        fact_df.unpersist()
        dim_df.unpersist()
