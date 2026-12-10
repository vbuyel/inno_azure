"""Data skew reproduction and mitigation (Salting, AQE Skew Join, Broadcast Join)."""

from __future__ import annotations

import statistics
import time

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from processing.spark_session import spark_conf_override


def _measure_partition_skew(df: DataFrame) -> dict[str, object]:
    """Compute per-partition row distribution and max/median skew ratio."""
    counts = [
        int(row["cnt"])
        for row in df.groupBy(F.spark_partition_id().alias("pid"))
        .agg(F.count("*").alias("cnt"))
        .collect()
    ]
    if not counts:
        return {
            "non_empty_partitions": 0,
            "min_rows": 0,
            "median_rows": 0.0,
            "max_rows": 0,
            "skew_ratio": 1.0,
        }

    median_val = float(statistics.median(counts))
    max_val = max(counts)
    return {
        "non_empty_partitions": len(counts),
        "min_rows": min(counts),
        "median_rows": round(median_val, 2),
        "max_rows": max_val,
        "skew_ratio": round(max_val / max(median_val, 1.0), 2),
    }


def _checksum(df: DataFrame) -> tuple[int, float]:
    row = df.agg(
        F.count("*").alias("cnt"),
        F.round(F.sum("weighted_amount"), 2).alias("total"),
    ).collect()[0]
    return int(row["cnt"]), float(row["total"] or 0.0)


def run_data_skew_experiment(
    spark: SparkSession,
    total_fact_rows: int = 80_000,
    hot_key_ratio: float = 0.85,
    num_normal_keys: int = 500,
    salt_buckets: int = 16,
    shuffle_partitions: int = 16,
) -> dict[str, object]:
    """Reproduce severe join data skew on a hot key and verify Salting, AQE, and Broadcast fixes."""
    hot_rows = int(total_fact_rows * hot_key_ratio)
    normal_rows = total_fact_rows - hot_rows

    hot_df = spark.range(0, hot_rows).select(
        F.lit("CUST-HOT-0001").alias("customer_id"),
        ((F.col("id") % 100) + F.lit(10.0)).cast("double").alias("amount"),
    )
    normal_df = spark.range(0, normal_rows).select(
        F.format_string("CUST-%04d", (F.col("id") % F.lit(num_normal_keys)) + F.lit(1)).alias(
            "customer_id"
        ),
        ((F.col("id") % 100) + F.lit(10.0)).cast("double").alias("amount"),
    )
    fact_df = hot_df.unionAll(normal_df).cache()
    fact_df.count()

    hot_dim = spark.createDataFrame(
        [("CUST-HOT-0001", 1.25, "vip")], ["customer_id", "multiplier", "segment"]
    )
    normal_dim = spark.range(1, num_normal_keys + 1).select(
        F.format_string("CUST-%04d", F.col("id")).alias("customer_id"),
        F.lit(1.0).cast("double").alias("multiplier"),
        F.lit("standard").alias("segment"),
    )
    dim_df = hot_dim.unionAll(normal_dim).cache()
    dim_df.count()

    try:
        # 1. Baseline skewed SortMergeJoin (no broadcast, no AQE)
        with spark_conf_override(
            spark,
            {
                "spark.sql.autoBroadcastJoinThreshold": "-1",
                "spark.sql.adaptive.enabled": "false",
                "spark.sql.shuffle.partitions": str(shuffle_partitions),
            },
        ):
            t0 = time.perf_counter()
            baseline_joined = (
                fact_df.repartition(shuffle_partitions, "customer_id")
                .join(
                    dim_df.repartition(shuffle_partitions, "customer_id"),
                    on="customer_id",
                    how="inner",
                )
                .withColumn("weighted_amount", F.col("amount") * F.col("multiplier"))
            )
            baseline_skew = _measure_partition_skew(baseline_joined)
            baseline_checksum = _checksum(baseline_joined)
            baseline_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # 2. Fix 1: Key Salting + Dimension Explosion
        with spark_conf_override(
            spark,
            {
                "spark.sql.autoBroadcastJoinThreshold": "-1",
                "spark.sql.adaptive.enabled": "false",
                "spark.sql.shuffle.partitions": str(shuffle_partitions),
            },
        ):
            t0 = time.perf_counter()
            salted_fact = fact_df.withColumn(
                "salt",
                F.floor(F.rand(42) * F.lit(salt_buckets)).cast("int"),
            )
            exploded_dim = dim_df.withColumn(
                "salt",
                F.explode(F.sequence(F.lit(0), F.lit(salt_buckets - 1))),
            )
            salted_joined = (
                salted_fact.repartition(shuffle_partitions, "customer_id", "salt")
                .join(
                    exploded_dim.repartition(shuffle_partitions, "customer_id", "salt"),
                    on=["customer_id", "salt"],
                    how="inner",
                )
                .drop("salt")
                .withColumn("weighted_amount", F.col("amount") * F.col("multiplier"))
            )
            salted_skew = _measure_partition_skew(salted_joined)
            salted_checksum = _checksum(salted_joined)
            salted_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # 3. Fix 2: Adaptive Query Execution (AQE) Skew Join
        with spark_conf_override(
            spark,
            {
                "spark.sql.autoBroadcastJoinThreshold": "-1",
                "spark.sql.adaptive.enabled": "true",
                "spark.sql.adaptive.skewJoin.enabled": "true",
                "spark.sql.adaptive.skewJoin.skewedPartitionFactor": "2",
                "spark.sql.adaptive.skewJoin.skewedPartitionThresholdInBytes": "1024",
                "spark.sql.shuffle.partitions": str(shuffle_partitions),
            },
        ):
            t0 = time.perf_counter()
            aqe_joined = fact_df.join(dim_df, on="customer_id", how="inner").withColumn(
                "weighted_amount", F.col("amount") * F.col("multiplier")
            )
            aqe_checksum = _checksum(aqe_joined)
            aqe_plan = aqe_joined._jdf.queryExecution().executedPlan().toString()
            aqe_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # 4. Fix 3: Broadcast Hash Join (eliminates fact shuffle completely)
        with spark_conf_override(
            spark,
            {
                "spark.sql.shuffle.partitions": str(shuffle_partitions),
            },
        ):
            t0 = time.perf_counter()
            broadcast_joined = fact_df.join(
                F.broadcast(dim_df), on="customer_id", how="inner"
            ).withColumn("weighted_amount", F.col("amount") * F.col("multiplier"))
            broadcast_checksum = _checksum(broadcast_joined)
            broadcast_plan = broadcast_joined._jdf.queryExecution().executedPlan().toString()
            broadcast_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        results_identical = (
            baseline_checksum == salted_checksum == aqe_checksum == broadcast_checksum
        )

        return {
            "total_fact_rows": total_fact_rows,
            "hot_key_ratio": hot_key_ratio,
            "salt_buckets": salt_buckets,
            "results_identical": results_identical,
            "checksum": {
                "row_count": baseline_checksum[0],
                "weighted_sum": baseline_checksum[1],
            },
            "baseline_skewed": {
                "elapsed_ms": baseline_ms,
                **baseline_skew,
            },
            "salted": {
                "elapsed_ms": salted_ms,
                **salted_skew,
            },
            "aqe_skew_join": {
                "elapsed_ms": aqe_ms,
                "aqe_enabled_in_plan": "AdaptiveSparkPlan" in aqe_plan,
            },
            "broadcast_join": {
                "elapsed_ms": broadcast_ms,
                "broadcast_in_plan": "BroadcastHashJoin" in broadcast_plan,
            },
        }
    finally:
        fact_df.unpersist()
        dim_df.unpersist()
