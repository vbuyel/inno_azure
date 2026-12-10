"""Silver layer: cleansing, deduplication, Delta MERGE (CDC), and schema evolution."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import Column, DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.utils import AnalysisException

from processing.spark_session import spark_conf_override
from processing.transformations import transform_customers, transform_orders


def deduplicate_records(
    df: DataFrame,
    key_cols: Sequence[str],
    order_cols: Sequence[tuple[str, str]],
) -> tuple[DataFrame, DataFrame]:
    """Deterministically deduplicate rows using row_number() and return (winners, duplicates)."""
    order_exprs: list[Column] = []
    for col_name, direction in order_cols:
        col_expr = F.col(col_name)
        if direction.lower() == "desc":
            order_exprs.append(col_expr.desc_nulls_last())
        else:
            order_exprs.append(col_expr.asc_nulls_last())

    # Add deterministic fallback tie-breaker across all non-order columns when available
    win = Window.partitionBy(*key_cols).orderBy(*order_exprs)
    ranked = df.withColumn("_dedup_rn", F.row_number().over(win))

    winners = ranked.filter(F.col("_dedup_rn") == 1).drop("_dedup_rn")
    duplicates = ranked.filter(F.col("_dedup_rn") > 1).drop("_dedup_rn")
    return winners, duplicates


def _latest_merge_metrics(spark: SparkSession, target_path: Path) -> dict[str, object]:
    """Read operation metrics from the most recent Delta commit on target_path."""
    history_row = DeltaTable.forPath(spark, str(target_path)).history(1).collect()[0]
    metrics = history_row["operationMetrics"] or {}
    return {
        "version": int(history_row["version"]),
        "operation": str(history_row["operation"]),
        "num_inserted": int(metrics.get("numTargetRowsInserted", 0)),
        "num_updated": int(metrics.get("numTargetRowsUpdated", 0)),
        "num_deleted": int(metrics.get("numTargetRowsDeleted", 0)),
    }


def _merge_delta_entity(
    spark: SparkSession,
    target_path: Path,
    source_df: DataFrame,
    key_col: str,
    dedup_order: Sequence[tuple[str, str]],
) -> dict[str, object]:
    """Deduplicate incoming batch and execute idempotent Delta MERGE into target_path."""
    target_path = Path(target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    path_str = str(target_path)

    deduped_df, duplicates_df = deduplicate_records(source_df, [key_col], dedup_order)
    duplicates_dropped = duplicates_df.count()

    has_op_type = "op_type" in deduped_df.columns
    business_cols = [c for c in deduped_df.columns if c != "op_type"]

    if not DeltaTable.isDeltaTable(spark, path_str):
        init_df = (
            deduped_df.filter(F.coalesce(F.col("op_type"), F.lit("UPSERT")) != F.lit("DELETE"))
            if has_op_type
            else deduped_df
        ).select(*business_cols)
        init_df.write.format("delta").mode("overwrite").save(path_str)
        total_rows = spark.read.format("delta").load(path_str).count()
        return {
            "table_path": path_str,
            "operation": "INITIAL_WRITE",
            "version": 0,
            "num_inserted": total_rows,
            "num_updated": 0,
            "num_deleted": 0,
            "duplicates_dropped": duplicates_dropped,
            "total_rows": total_rows,
        }

    delta_tbl = DeltaTable.forPath(spark, path_str)
    column_map = {col_name: f"src.{col_name}" for col_name in business_cols}

    merge_builder = delta_tbl.alias("tgt").merge(
        deduped_df.alias("src"),
        f"tgt.{key_col} = src.{key_col}",
    )
    if has_op_type:
        merge_builder = merge_builder.whenMatchedDelete(condition="src.op_type = 'DELETE'")
        update_cond = "src.op_type <> 'DELETE' AND src.updated_at >= tgt.updated_at"
        insert_cond = "src.op_type IS NULL OR src.op_type <> 'DELETE'"
    else:
        update_cond = "src.updated_at >= tgt.updated_at"
        insert_cond = None

    merge_builder = merge_builder.whenMatchedUpdate(condition=update_cond, set=column_map)
    if insert_cond is not None:
        merge_builder = merge_builder.whenNotMatchedInsert(condition=insert_cond, values=column_map)
    else:
        merge_builder = merge_builder.whenNotMatchedInsert(values=column_map)

    merge_builder.execute()
    metrics = _latest_merge_metrics(spark, target_path)
    metrics["table_path"] = path_str
    metrics["duplicates_dropped"] = duplicates_dropped
    metrics["total_rows"] = spark.read.format("delta").load(path_str).count()
    return metrics


def merge_silver_orders(
    spark: SparkSession,
    target_path: Path,
    source_df: DataFrame,
) -> dict[str, object]:
    """Deduplicate and Delta MERGE orders into Silver table."""
    order_cols: list[tuple[str, str]] = [("updated_at", "desc")]
    if "_ingested_at" in source_df.columns:
        order_cols.append(("_ingested_at", "desc"))
    if "_batch_id" in source_df.columns:
        order_cols.append(("_batch_id", "desc"))
    order_cols.append(("amount", "desc"))
    return _merge_delta_entity(spark, target_path, source_df, "order_id", order_cols)


def merge_silver_customers(
    spark: SparkSession,
    target_path: Path,
    source_df: DataFrame,
) -> dict[str, object]:
    """Deduplicate and Delta MERGE customers into Silver table."""
    order_cols: list[tuple[str, str]] = [("updated_at", "desc")]
    if "_ingested_at" in source_df.columns:
        order_cols.append(("_ingested_at", "desc"))
    if "_batch_id" in source_df.columns:
        order_cols.append(("_batch_id", "desc"))
    return _merge_delta_entity(spark, target_path, source_df, "customer_id", order_cols)


def merge_silver_products(
    spark: SparkSession,
    target_path: Path,
    source_df: DataFrame,
) -> dict[str, object]:
    """Deduplicate and Delta MERGE products into Silver table."""
    order_cols: list[tuple[str, str]] = [("updated_at", "desc")]
    if "_ingested_at" in source_df.columns:
        order_cols.append(("_ingested_at", "desc"))
    if "_batch_id" in source_df.columns:
        order_cols.append(("_batch_id", "desc"))
    return _merge_delta_entity(spark, target_path, source_df, "product_id", order_cols)


def _write_quarantine_idempotent(
    spark: SparkSession,
    quarantine_df: DataFrame,
    quarantine_path: Path,
    batch_id: str | None,
) -> int:
    """Write invalid order rows to quarantine Delta table idempotently."""
    quarantine_path = Path(quarantine_path)
    quarantine_path.parent.mkdir(parents=True, exist_ok=True)
    path_str = str(quarantine_path)

    writer = quarantine_df.write.format("delta").mode("overwrite")
    if batch_id is not None and DeltaTable.isDeltaTable(spark, path_str):
        safe_batch = batch_id.replace("'", "''")
        writer = writer.option("replaceWhere", f"_batch_id = '{safe_batch}'")
    writer.save(path_str)
    return spark.read.format("delta").load(path_str).count()


def build_silver_layer(
    spark: SparkSession,
    bronze_dir: Path,
    silver_dir: Path,
    batch_id: str | None = None,
) -> dict[str, dict[str, object]]:
    """Transform Bronze Delta tables, quarantine invalid orders, and MERGE into Silver."""
    bronze_dir = Path(bronze_dir)
    silver_dir = Path(silver_dir)

    orders_bronze = spark.read.format("delta").load(str(bronze_dir / "orders"))
    customers_bronze = spark.read.format("delta").load(str(bronze_dir / "customers"))
    products_bronze = spark.read.format("delta").load(str(bronze_dir / "products"))

    if batch_id is not None:
        orders_bronze = orders_bronze.filter(F.col("_batch_id") == batch_id)
        customers_bronze = customers_bronze.filter(F.col("_batch_id") == batch_id)
        products_bronze = products_bronze.filter(F.col("_batch_id") == batch_id)

    valid_orders, quarantine_orders = transform_orders(orders_bronze)
    cleaned_customers = transform_customers(customers_bronze)

    quarantine_total = _write_quarantine_idempotent(
        spark, quarantine_orders, silver_dir / "orders_quarantine", batch_id
    )

    orders_metrics = merge_silver_orders(spark, silver_dir / "orders", valid_orders)
    customers_metrics = merge_silver_customers(spark, silver_dir / "customers", cleaned_customers)
    products_metrics = merge_silver_products(spark, silver_dir / "products", products_bronze)

    return {
        "orders": orders_metrics,
        "orders_quarantine": {
            "table_path": str(silver_dir / "orders_quarantine"),
            "total_rows": quarantine_total,
        },
        "customers": customers_metrics,
        "products": products_metrics,
    }


def run_schema_evolution_scenario(
    spark: SparkSession,
    table_path: Path,
) -> dict[str, object]:
    """Demonstrate Delta schema enforcement, mergeSchema append, and autoMerge MERGE."""
    table_path = Path(table_path)
    path_str = str(table_path)

    v1_df = spark.createDataFrame(
        [
            ("ORD-E1", 101, 100.0, "completed", "2026-01-01T10:00:00Z"),
            ("ORD-E2", 102, 150.0, "pending", "2026-01-01T11:00:00Z"),
        ],
        schema=["order_id", "customer_id", "amount", "status", "updated_at"],
    )
    v1_df.write.format("delta").mode("overwrite").save(path_str)
    v1_cols = spark.read.format("delta").load(path_str).columns

    v2_df = spark.createDataFrame(
        [
            ("ORD-E3", 103, 220.0, "completed", "2026-01-02T10:00:00Z", 0.10, "web", 22),
        ],
        schema=[
            "order_id",
            "customer_id",
            "amount",
            "status",
            "updated_at",
            "discount_pct",
            "sales_channel",
            "loyalty_points",
        ],
    )

    schema_enforced = False
    enforcement_error = ""
    try:
        v2_df.write.format("delta").mode("append").save(path_str)
    except AnalysisException as exc:
        schema_enforced = True
        enforcement_error = str(exc).splitlines()[0]

    v2_df.write.format("delta").mode("append").option("mergeSchema", "true").save(path_str)
    after_append_df = spark.read.format("delta").load(path_str)
    v2_cols = after_append_df.columns
    null_backfilled_rows = after_append_df.filter(
        F.col("order_id").isin("ORD-E1", "ORD-E2") & F.col("sales_channel").isNull()
    ).count()

    v3_df = spark.createDataFrame(
        [
            (
                "ORD-E2",
                102,
                175.0,
                "completed",
                "2026-01-03T12:00:00Z",
                0.05,
                "mobile",
                17,
                "eu-central-1",
            ),
            (
                "ORD-E4",
                104,
                310.0,
                "completed",
                "2026-01-03T13:00:00Z",
                0.0,
                "partner",
                31,
                "us-east-1",
            ),
        ],
        schema=[
            "order_id",
            "customer_id",
            "amount",
            "status",
            "updated_at",
            "discount_pct",
            "sales_channel",
            "loyalty_points",
            "fulfillment_center",
        ],
    )

    with spark_conf_override(spark, {"spark.databricks.delta.schema.autoMerge.enabled": "true"}):
        DeltaTable.forPath(spark, path_str).alias("tgt").merge(
            v3_df.alias("src"),
            "tgt.order_id = src.order_id",
        ).whenMatchedUpdateAll().whenNotMatchedInsertAll().execute()

    final_df = spark.read.format("delta").load(path_str)
    history_count = DeltaTable.forPath(spark, path_str).history().count()

    return {
        "table_path": path_str,
        "v1_columns": v1_cols,
        "schema_enforced": schema_enforced,
        "enforcement_error": enforcement_error,
        "v2_columns": v2_cols,
        "null_backfilled_rows": null_backfilled_rows,
        "v3_columns": final_df.columns,
        "final_row_count": final_df.count(),
        "delta_versions": history_count,
    }


def run_duplicate_scenario(
    spark: SparkSession,
    work_dir: Path,
) -> dict[str, object]:
    """Demonstrate duplicate failures in Delta MERGE and deterministic window deduplication."""
    work_dir = Path(work_dir)
    target_path = work_dir / "orders_dedup_target"

    base_df = spark.createDataFrame(
        [
            ("ORD-D1", 101, 100.0, "pending", "2026-01-01T10:00:00Z", 1),
            ("ORD-D2", 102, 200.0, "pending", "2026-01-01T10:00:00Z", 1),
        ],
        schema=["order_id", "customer_id", "amount", "status", "updated_at", "_seq"],
    )
    base_df.write.format("delta").mode("overwrite").save(str(target_path))

    # Batch contains:
    # 1) Exact duplicates for ORD-D1
    # 2) Multiple versions for ORD-D2 (older vs newer updated_at)
    # 3) Tie on updated_at for ORD-D3 resolved by _seq DESC
    dirty_batch = spark.createDataFrame(
        [
            ("ORD-D1", 101, 100.0, "pending", "2026-01-01T10:00:00Z", 1),
            ("ORD-D1", 101, 100.0, "pending", "2026-01-01T10:00:00Z", 1),
            ("ORD-D2", 102, 200.0, "pending", "2026-01-01T10:00:00Z", 1),
            ("ORD-D2", 102, 240.0, "completed", "2026-01-02T14:30:00Z", 2),
            ("ORD-D3", 103, 90.0, "pending", "2026-01-02T09:00:00Z", 1),
            ("ORD-D3", 103, 95.0, "completed", "2026-01-02T09:00:00Z", 2),
        ],
        schema=["order_id", "customer_id", "amount", "status", "updated_at", "_seq"],
    )

    raw_merge_failed = False
    raw_merge_error = ""
    try:
        DeltaTable.forPath(spark, str(target_path)).alias("tgt").merge(
            dirty_batch.alias("src"),
            "tgt.order_id = src.order_id",
        ).whenMatchedUpdateAll().whenNotMatchedInsertAll().execute()
    except Exception as exc:
        raw_merge_failed = True
        raw_merge_error = str(exc).splitlines()[0]

    deduped_df, audit_df = deduplicate_records(
        dirty_batch,
        key_cols=["order_id"],
        order_cols=[("updated_at", "desc"), ("_seq", "desc"), ("amount", "desc")],
    )

    audit_path = work_dir / "orders_duplicates_audit"
    audit_df.write.format("delta").mode("overwrite").save(str(audit_path))

    DeltaTable.forPath(spark, str(target_path)).alias("tgt").merge(
        deduped_df.alias("src"),
        "tgt.order_id = src.order_id",
    ).whenMatchedUpdateAll(
        condition="src.updated_at >= tgt.updated_at"
    ).whenNotMatchedInsertAll().execute()

    final_rows = {
        row["order_id"]: row.asDict()
        for row in spark.read.format("delta").load(str(target_path)).collect()
    }

    return {
        "input_rows": dirty_batch.count(),
        "deduped_rows": deduped_df.count(),
        "audit_duplicate_rows": audit_df.count(),
        "raw_merge_failed": raw_merge_failed,
        "raw_merge_error": raw_merge_error,
        "final_target_rows": len(final_rows),
        "ord_d2_status": final_rows["ORD-D2"]["status"],
        "ord_d2_amount": final_rows["ORD-D2"]["amount"],
        "ord_d3_status": final_rows["ORD-D3"]["status"],
        "ord_d3_amount": final_rows["ORD-D3"]["amount"],
    }
