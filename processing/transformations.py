"""PySpark transformations, complex joins, and window function analytics."""

from __future__ import annotations

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F


def transform_orders(orders_df: DataFrame) -> tuple[DataFrame, DataFrame]:
    """Normalize order strings/timestamps, derive metrics, and split valid vs quarantine rows."""
    cleaned = (
        orders_df.withColumn("order_id", F.trim(F.col("order_id")))
        .withColumn("currency", F.upper(F.trim(F.coalesce(F.col("currency"), F.lit("USD")))))
        .withColumn("status", F.lower(F.trim(F.col("status"))))
        .withColumn("region", F.lower(F.trim(F.col("region"))))
        .withColumn(
            "promo_code",
            F.when(F.trim(F.col("promo_code")) == "", F.lit(None).cast("string")).otherwise(
                F.upper(F.trim(F.col("promo_code")))
            ),
        )
        .withColumn("discount_pct", F.coalesce(F.col("discount_pct"), F.lit(0.0)))
        .withColumn("order_ts_parsed", F.to_timestamp(F.col("order_ts")))
        .withColumn("updated_at_ts", F.to_timestamp(F.col("updated_at")))
        .withColumn("order_date", F.to_date(F.col("order_ts_parsed")))
        .withColumn("order_year", F.year(F.col("order_ts_parsed")))
        .withColumn("order_month", F.month(F.col("order_ts_parsed")))
        .withColumn(
            "net_amount",
            F.round(F.col("amount") * (F.lit(1.0) - F.col("discount_pct")), 2),
        )
        .withColumn(
            "order_value_tier",
            F.when(F.col("net_amount") < 50.0, F.lit("small"))
            .when(F.col("net_amount") < 200.0, F.lit("medium"))
            .when(F.col("net_amount") < 400.0, F.lit("large"))
            .otherwise(F.lit("enterprise")),
        )
        .withColumn("is_completed", F.col("status") == F.lit("completed"))
    )

    is_valid = (
        F.col("order_id").isNotNull()
        & (F.col("order_id") != "")
        & F.col("customer_id").isNotNull()
        & F.col("amount").isNotNull()
        & (F.col("amount") > 0.0)
        & F.col("order_ts_parsed").isNotNull()
    )

    valid_df = cleaned.filter(is_valid)
    quarantine_df = cleaned.filter(~is_valid).withColumn(
        "quarantine_reason",
        F.when(F.col("order_id").isNull() | (F.col("order_id") == ""), F.lit("missing_order_id"))
        .when(F.col("customer_id").isNull(), F.lit("missing_customer_id"))
        .when(F.col("amount").isNull() | (F.col("amount") <= 0.0), F.lit("non_positive_amount"))
        .otherwise(F.lit("invalid_timestamp")),
    )
    return valid_df, quarantine_df


def transform_customers(customers_df: DataFrame) -> DataFrame:
    """Flatten nested JSON address struct, normalize strings, and extract array features."""
    return (
        customers_df.withColumn("full_name", F.initcap(F.trim(F.col("full_name"))))
        .withColumn("tier", F.lower(F.trim(F.col("tier"))))
        .withColumn("city", F.col("address.city"))
        .withColumn("country", F.upper(F.trim(F.col("address.country"))))
        .withColumn("tag_count", F.size(F.coalesce(F.col("tags"), F.array())))
        .withColumn("is_vip", F.array_contains(F.coalesce(F.col("tags"), F.array()), "vip"))
        .withColumn("updated_at_ts", F.to_timestamp(F.col("updated_at")))
        .drop("address")
    )


def aggregate_region_category_pivot(enriched_df: DataFrame) -> DataFrame:
    """Compute a pivoted net revenue matrix by region across product categories."""
    pivoted = (
        enriched_df.groupBy("region")
        .pivot("category")
        .agg(F.round(F.sum("net_amount"), 2))
    )
    numeric_cols = [c for c in pivoted.columns if c != "region"]
    return pivoted.na.fill(0.0, subset=numeric_cols).orderBy("region")


def build_enriched_orders_join(
    orders_df: DataFrame,
    customers_df: DataFrame,
    products_df: DataFrame,
) -> DataFrame:
    """3-way join across orders, customers (LEFT), and products (INNER) with column disambiguation."""
    o = orders_df.alias("o")
    c = customers_df.alias("c")
    p = products_df.alias("p")

    return (
        o.join(c, F.col("o.customer_id") == F.col("c.customer_id"), "left")
        .join(p, F.col("o.product_id") == F.col("p.product_id"), "inner")
        .select(
            F.col("o.order_id").alias("order_id"),
            F.col("o.customer_id").alias("customer_id"),
            F.col("c.full_name").alias("customer_name"),
            F.col("c.tier").alias("customer_tier"),
            F.col("c.country").alias("customer_country"),
            F.col("c.is_vip").alias("is_vip"),
            F.col("o.product_id").alias("product_id"),
            F.col("p.sku").alias("sku"),
            F.col("p.category").alias("category"),
            F.col("p.unit_price").alias("catalog_unit_price"),
            F.col("o.amount").alias("amount"),
            F.col("o.discount_pct").alias("discount_pct"),
            F.col("o.net_amount").alias("net_amount"),
            F.col("o.order_value_tier").alias("order_value_tier"),
            F.col("o.status").alias("status"),
            F.col("o.is_completed").alias("is_completed"),
            F.col("o.region").alias("region"),
            F.col("o.promo_code").alias("promo_code"),
            F.col("o.order_ts_parsed").alias("order_ts"),
            F.col("o.order_date").alias("order_date"),
            F.col("o.updated_at").alias("order_updated_at"),
        )
    )


def find_customers_without_orders(
    customers_df: DataFrame,
    orders_df: DataFrame,
) -> DataFrame:
    """Return customers with zero matching orders using a left_anti join."""
    return customers_df.join(orders_df, on="customer_id", how="left_anti")


def find_high_value_customers_semi(
    customers_df: DataFrame,
    orders_df: DataFrame,
    min_amount: float = 200.0,
) -> DataFrame:
    """Return customers with >=1 completed order above min_amount via left_semi join."""
    high_value_orders = orders_df.filter(
        (F.col("status") == "completed") & (F.col("net_amount") >= F.lit(min_amount))
    )
    return customers_df.join(high_value_orders, on="customer_id", how="left_semi")


def join_orders_with_price_history(
    orders_df: DataFrame,
    price_history_df: DataFrame,
) -> DataFrame:
    """Non-equi temporal range (AS-OF) join matching each order to active product price window."""
    o = orders_df.alias("o")
    ph = price_history_df.alias("ph")
    return (
        o.join(
            ph,
            (F.col("o.product_id") == F.col("ph.product_id"))
            & (F.col("o.order_ts_parsed") >= F.col("ph.effective_from"))
            & (F.col("o.order_ts_parsed") < F.col("ph.effective_to")),
            how="inner",
        )
        .select(
            F.col("o.order_id"),
            F.col("o.product_id"),
            F.col("o.order_ts_parsed").alias("order_ts"),
            F.col("o.net_amount"),
            F.col("ph.historical_price"),
            F.col("ph.effective_from"),
            F.col("ph.effective_to"),
        )
    )


def join_with_null_safe_promo(
    orders_df: DataFrame,
    promo_rules_df: DataFrame,
) -> DataFrame:
    """Composite multi-key join using eqNullSafe so NULL promo_code matches default rules."""
    o = orders_df.alias("o")
    r = promo_rules_df.alias("r")
    return (
        o.join(
            r,
            (F.col("o.region") == F.col("r.region"))
            & F.col("o.promo_code").eqNullSafe(F.col("r.promo_code")),
            how="left",
        )
        .select(
            F.col("o.order_id"),
            F.col("o.region"),
            F.col("o.promo_code"),
            F.col("o.net_amount"),
            F.coalesce(F.col("r.promo_bonus_pct"), F.lit(0.0)).alias("promo_bonus_pct"),
            F.col("r.rule_label"),
        )
    )


def apply_customer_order_windows(enriched_orders_df: DataFrame) -> DataFrame:
    """Add ranking, lag/lead, running total, moving average, and distribution window metrics."""
    cust_chrono_win = Window.partitionBy("customer_id").orderBy(
        F.col("order_ts").asc(), F.col("order_id").asc()
    )
    cust_running_win = cust_chrono_win.rowsBetween(Window.unboundedPreceding, Window.currentRow)
    cust_moving_3_win = cust_chrono_win.rowsBetween(-2, 0)

    region_spend_desc = Window.partitionBy("region").orderBy(
        F.col("net_amount").desc(), F.col("order_id").asc()
    )
    region_spend_asc = Window.partitionBy("region").orderBy(
        F.col("net_amount").asc(), F.col("order_id").asc()
    )
    region_total_win = Window.partitionBy("region")

    return (
        enriched_orders_df.withColumn("customer_order_seq", F.row_number().over(cust_chrono_win))
        .withColumn("spend_rank_in_region", F.rank().over(region_spend_desc))
        .withColumn("spend_dense_rank_in_region", F.dense_rank().over(region_spend_desc))
        .withColumn("prev_order_amount", F.lag("net_amount", 1).over(cust_chrono_win))
        .withColumn("next_order_ts", F.lead("order_ts", 1).over(cust_chrono_win))
        .withColumn(
            "amount_delta_from_prev",
            F.round(F.col("net_amount") - F.col("prev_order_amount"), 2),
        )
        .withColumn(
            "customer_running_spend",
            F.round(F.sum("net_amount").over(cust_running_win), 2),
        )
        .withColumn(
            "moving_avg_3_orders",
            F.round(F.avg("net_amount").over(cust_moving_3_win), 2),
        )
        .withColumn(
            "region_revenue_share",
            F.round(F.col("net_amount") / F.sum("net_amount").over(region_total_win), 6),
        )
        .withColumn("spend_quartile", F.ntile(4).over(region_spend_asc))
        .withColumn("spend_percent_rank", F.round(F.percent_rank().over(region_spend_asc), 4))
    )


def rank_products_per_category(enriched_orders_df: DataFrame) -> DataFrame:
    """Aggregate product revenue and rank each product within its category."""
    aggregated = enriched_orders_df.groupBy("category", "product_id", "sku").agg(
        F.count("order_id").alias("order_count"),
        F.round(F.sum("net_amount"), 2).alias("total_revenue"),
    )
    cat_rank_win = Window.partitionBy("category").orderBy(
        F.col("total_revenue").desc(), F.col("product_id").asc()
    )
    cat_total_win = Window.partitionBy("category")

    return (
        aggregated.withColumn("category_rank", F.dense_rank().over(cat_rank_win))
        .withColumn(
            "category_revenue_share",
            F.round(F.col("total_revenue") / F.sum("total_revenue").over(cat_total_win), 4),
        )
        .orderBy("category", "category_rank")
    )
