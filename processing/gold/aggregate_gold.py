"""Gold layer: business-level aggregations and window-enriched Delta marts."""

from __future__ import annotations

from pathlib import Path

from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F

from processing.transformations import (
    apply_customer_order_windows,
    build_enriched_orders_join,
    rank_products_per_category,
)


def build_gold_layer(
    spark: SparkSession,
    silver_dir: Path,
    gold_dir: Path,
) -> dict[str, dict[str, object]]:
    """Build Customer 360, Daily Region Revenue, and Category Leaderboard Gold Delta tables."""
    silver_dir = Path(silver_dir)
    gold_dir = Path(gold_dir)
    gold_dir.mkdir(parents=True, exist_ok=True)

    orders_silver = spark.read.format("delta").load(str(silver_dir / "orders"))
    customers_silver = spark.read.format("delta").load(str(silver_dir / "customers"))
    products_silver = spark.read.format("delta").load(str(silver_dir / "products"))

    enriched = build_enriched_orders_join(orders_silver, customers_silver, products_silver)
    windowed_orders = apply_customer_order_windows(enriched)

    # 1. Gold Customer 360 (includes customers with zero orders via left join)
    order_stats = windowed_orders.groupBy("customer_id").agg(
        F.count("order_id").alias("total_orders"),
        F.sum(F.when(F.col("is_completed"), F.lit(1)).otherwise(F.lit(0))).alias(
            "completed_orders"
        ),
        F.round(F.sum("net_amount"), 2).alias("lifetime_net_spend"),
        F.round(F.avg("net_amount"), 2).alias("avg_order_value"),
        F.max("order_ts").alias("last_order_ts"),
    )

    c360_base = (
        customers_silver.alias("c")
        .join(order_stats.alias("s"), on="customer_id", how="left")
        .select(
            F.col("c.customer_id"),
            F.col("c.full_name"),
            F.col("c.tier"),
            F.col("c.city"),
            F.col("c.country"),
            F.col("c.is_vip"),
            F.coalesce(F.col("s.total_orders"), F.lit(0)).alias("total_orders"),
            F.coalesce(F.col("s.completed_orders"), F.lit(0)).alias("completed_orders"),
            F.coalesce(F.col("s.lifetime_net_spend"), F.lit(0.0)).alias("lifetime_net_spend"),
            F.coalesce(F.col("s.avg_order_value"), F.lit(0.0)).alias("avg_order_value"),
            F.col("s.last_order_ts"),
        )
    )
    spend_desc = Window.orderBy(F.col("lifetime_net_spend").desc(), F.col("customer_id").asc())
    spend_asc = Window.orderBy(F.col("lifetime_net_spend").asc(), F.col("customer_id").asc())
    customer_360 = (
        c360_base.withColumn("lifetime_spend_rank", F.dense_rank().over(spend_desc))
        .withColumn("spend_quartile", F.ntile(4).over(spend_asc))
    )

    c360_path = gold_dir / "customer_360"
    customer_360.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(
        str(c360_path)
    )

    # 2. Gold Daily Region Revenue with 3-day rolling net revenue window
    daily_base = windowed_orders.groupBy("order_date", "region", "category").agg(
        F.count("order_id").alias("order_count"),
        F.round(F.sum("amount"), 2).alias("gross_revenue"),
        F.round(F.sum("net_amount"), 2).alias("net_revenue"),
    )
    rolling_win = (
        Window.partitionBy("region", "category")
        .orderBy("order_date")
        .rowsBetween(-2, 0)
    )
    daily_region_revenue = daily_base.withColumn(
        "rolling_3day_net_revenue",
        F.round(F.sum("net_revenue").over(rolling_win), 2),
    )

    daily_path = gold_dir / "daily_region_revenue"
    daily_region_revenue.write.format("delta").mode("overwrite").option(
        "overwriteSchema", "true"
    ).save(str(daily_path))

    # 3. Gold Category Leaderboard
    leaderboard = rank_products_per_category(windowed_orders)
    leaderboard_path = gold_dir / "category_leaderboard"
    leaderboard.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(
        str(leaderboard_path)
    )

    return {
        "customer_360": {
            "table_path": str(c360_path),
            "row_count": spark.read.format("delta").load(str(c360_path)).count(),
        },
        "daily_region_revenue": {
            "table_path": str(daily_path),
            "row_count": spark.read.format("delta").load(str(daily_path)).count(),
        },
        "category_leaderboard": {
            "table_path": str(leaderboard_path),
            "row_count": spark.read.format("delta").load(str(leaderboard_path)).count(),
        },
    }
