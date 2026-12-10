"""Comprehensive automated tests covering all 14 local PySpark and Delta Lake tasks."""

from __future__ import annotations

from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
import pytest

from processing.bronze.ingest_bronze import ingest_to_bronze
from processing.gold.aggregate_gold import build_gold_layer
from processing.io_formats import (
    generate_multiformat_datasets,
    inspect_multiformat_reads,
    read_csv_orders,
    read_json_customers,
    read_parquet_products,
)
from processing.medallion import run_medallion_pipeline
from processing.performance.data_skew import run_data_skew_experiment
from processing.performance.join_benchmark import benchmark_join_strategies
from processing.performance.small_files import run_small_files_experiment
from processing.performance.spark_ui_inspector import inspect_spark_ui
from processing.silver.transform_silver import (
    build_silver_layer,
    merge_silver_orders,
    run_duplicate_scenario,
    run_schema_evolution_scenario,
)
from processing.spark_session import create_spark_session
from processing.transformations import (
    aggregate_region_category_pivot,
    apply_customer_order_windows,
    build_enriched_orders_join,
    find_customers_without_orders,
    find_high_value_customers_semi,
    join_orders_with_price_history,
    join_with_null_safe_promo,
    rank_products_per_category,
    transform_customers,
    transform_orders,
)


@pytest.fixture(scope="module")
def spark(tmp_path_factory: pytest.TempPathFactory) -> SparkSession:
    """Create a module-scoped local SparkSession with Delta Lake and Spark UI enabled."""
    base_dir = tmp_path_factory.mktemp("spark_env")
    session = create_spark_session(
        app_name="inno_azure_pytest",
        warehouse_dir=base_dir / "warehouse",
        event_log_dir=base_dir / "spark-events",
        ui_port=4041,
        shuffle_partitions=4,
    )
    yield session
    session.stop()


@pytest.fixture(scope="module")
def raw_datasets(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Generate deterministic CSV, JSON, and Parquet datasets once for the test module."""
    raw_dir = tmp_path_factory.mktemp("raw_multiformat")
    return generate_multiformat_datasets(
        raw_dir,
        num_orders=120,
        num_customers=30,
        num_products=15,
        seed=42,
    )


def test_01_local_spark_delta_environment(spark: SparkSession, tmp_path: Path) -> None:
    """Task 1: Verify local SparkSession with Delta Lake catalog and SQL extensions."""
    assert spark.version.startswith("3.")
    assert "DeltaSparkSessionExtension" in spark.conf.get("spark.sql.extensions")
    assert "DeltaCatalog" in spark.conf.get("spark.sql.catalog.spark_catalog")
    assert spark.sparkContext.uiWebUrl is not None

    delta_path = tmp_path / "smoke_delta"
    df = spark.createDataFrame([(1, "ok"), (2, "delta")], ["id", "status"])
    df.write.format("delta").mode("overwrite").save(str(delta_path))
    assert DeltaTable.isDeltaTable(spark, str(delta_path))
    assert spark.read.format("delta").load(str(delta_path)).count() == 2


def test_02_read_csv_json_parquet(
    spark: SparkSession,
    raw_datasets: dict[str, Path],
) -> None:
    """Task 2: Read CSV, nested JSON, and typed Parquet datasets with explicit schemas."""
    summary = inspect_multiformat_reads(spark, raw_datasets)
    assert summary["csv_orders"]["row_count"] == 120
    assert summary["json_customers"]["row_count"] == 30
    assert summary["parquet_products"]["row_count"] == 15

    customers_df = read_json_customers(spark, raw_datasets["json"], explicit_schema=True)
    address_type = dict(summary["json_customers"]["columns"])["address"]
    assert "city:string" in address_type and "country:string" in address_type
    assert (
        customers_df.select("address.city").filter(F.col("address.city").isNotNull()).count() == 30
    )


def test_03_pyspark_transformations(
    spark: SparkSession,
    raw_datasets: dict[str, Path],
) -> None:
    """Task 3: Validate string normalization, null handling, quarantine split, and pivot."""
    orders_raw = read_csv_orders(spark, raw_datasets["csv"])
    customers_raw = read_json_customers(spark, raw_datasets["json"])
    products_raw = read_parquet_products(spark, raw_datasets["parquet"])

    valid_df, quarantine_df = transform_orders(orders_raw)
    # 120 rows with idx % 50 == 0 invalid -> 2 invalid rows (50, 100), 118 valid rows
    assert quarantine_df.count() == 2
    assert valid_df.count() == 118
    assert valid_df.filter(F.col("discount_pct").isNull()).count() == 0
    assert valid_df.filter(F.col("status") != F.lower(F.trim(F.col("status")))).count() == 0

    cleaned_customers = transform_customers(customers_raw)
    assert "city" in cleaned_customers.columns and "address" not in cleaned_customers.columns
    assert cleaned_customers.filter(F.col("is_vip")).count() > 0

    enriched = build_enriched_orders_join(valid_df, cleaned_customers, products_raw)
    pivot_df = aggregate_region_category_pivot(enriched)
    assert pivot_df.count() == 4  # 4 regions


def test_04_complex_joins(
    spark: SparkSession,
    raw_datasets: dict[str, Path],
) -> None:
    """Task 4: Verify 3-way, left_anti, left_semi, non-equi AS-OF, and null-safe joins."""
    valid_orders, _ = transform_orders(read_csv_orders(spark, raw_datasets["csv"]))
    cleaned_customers = transform_customers(read_json_customers(spark, raw_datasets["json"]))
    products = read_parquet_products(spark, raw_datasets["parquet"])

    enriched = build_enriched_orders_join(valid_orders, cleaned_customers, products)
    assert enriched.count() == valid_orders.count()

    # Last 10% of 30 customers (IDs 28, 29, 30) have no orders
    no_orders = find_customers_without_orders(cleaned_customers, valid_orders)
    no_order_ids = {row["customer_id"] for row in no_orders.select("customer_id").collect()}
    assert {28, 29, 30}.issubset(no_order_ids)

    semi_df = find_high_value_customers_semi(cleaned_customers, valid_orders, min_amount=200.0)
    assert semi_df.count() == semi_df.select("customer_id").distinct().count()
    assert set(semi_df.columns) == set(cleaned_customers.columns)

    price_history = spark.createDataFrame(
        [
            (1, 99.0, "2025-12-01T00:00:00Z", "2026-01-15T00:00:00Z"),
            (1, 129.0, "2026-01-15T00:00:00Z", "2026-03-01T00:00:00Z"),
        ],
        ["product_id", "historical_price", "effective_from", "effective_to"],
    ).select(
        "product_id",
        "historical_price",
        F.to_timestamp("effective_from").alias("effective_from"),
        F.to_timestamp("effective_to").alias("effective_to"),
    )
    as_of_df = join_orders_with_price_history(valid_orders, price_history)
    expected_p1_count = valid_orders.filter(F.col("product_id") == 1).count()
    assert as_of_df.count() == expected_p1_count

    promo_rules = spark.createDataFrame(
        [("eu-west", None, 0.0, "default_rule")],
        schema="region STRING, promo_code STRING, promo_bonus_pct DOUBLE, rule_label STRING",
    )
    ns_df = join_with_null_safe_promo(valid_orders, promo_rules)
    matched_null_promos = ns_df.filter(
        (F.col("region") == "eu-west") & F.col("promo_code").isNull()
    )
    assert matched_null_promos.count() > 0
    assert matched_null_promos.filter(F.col("rule_label") != "default_rule").count() == 0


def test_05_window_functions(
    spark: SparkSession,
    raw_datasets: dict[str, Path],
) -> None:
    """Task 5: Verify row_number, rank, dense_rank, lag/lead, running sum, moving avg, ntile."""
    valid_orders, _ = transform_orders(read_csv_orders(spark, raw_datasets["csv"]))
    cleaned_customers = transform_customers(read_json_customers(spark, raw_datasets["json"]))
    products = read_parquet_products(spark, raw_datasets["parquet"])
    enriched = build_enriched_orders_join(valid_orders, cleaned_customers, products)

    windowed = apply_customer_order_windows(enriched)
    assert (
        windowed.filter(F.col("customer_order_seq") == 1)
        .filter(F.col("prev_order_amount").isNotNull())
        .count()
        == 0
    )
    assert windowed.filter(F.col("customer_running_spend") < F.col("net_amount")).count() == 0

    # Verify sum of region_revenue_share per region is ~1.0
    region_shares = (
        windowed.groupBy("region")
        .agg(F.round(F.sum("region_revenue_share"), 2).alias("total_share"))
        .collect()
    )
    for row in region_shares:
        assert abs(float(row["total_share"]) - 1.0) <= 0.02

    leaderboard = rank_products_per_category(enriched)
    assert leaderboard.filter(F.col("category_rank") == 1).count() == 5  # 5 categories


def test_06_medallion_bronze_silver_gold(
    spark: SparkSession,
    raw_datasets: dict[str, Path],
    tmp_path: Path,
) -> None:
    """Task 6: Verify end-to-end Bronze -> Silver -> Gold Delta Lake pipeline."""
    lakehouse = tmp_path / "medallion"
    bronze_res = ingest_to_bronze(spark, raw_datasets, lakehouse / "bronze", batch_id="b1")
    assert bronze_res["orders"]["total_rows"] == 120

    silver_res = build_silver_layer(
        spark, lakehouse / "bronze", lakehouse / "silver", batch_id="b1"
    )
    assert silver_res["orders"]["total_rows"] == 118
    assert silver_res["orders_quarantine"]["total_rows"] == 2
    assert silver_res["customers"]["total_rows"] == 30
    assert silver_res["products"]["total_rows"] == 15

    gold_res = build_gold_layer(spark, lakehouse / "silver", lakehouse / "gold")
    assert gold_res["customer_360"]["row_count"] == 30
    assert gold_res["daily_region_revenue"]["row_count"] > 0
    assert gold_res["category_leaderboard"]["row_count"] > 0


def test_07_delta_merge_cdc(
    spark: SparkSession,
    raw_datasets: dict[str, Path],
    tmp_path: Path,
) -> None:
    """Task 7: Verify Delta MERGE handles INSERT, UPDATE, DELETE, and ignores stale updates."""
    lakehouse = tmp_path / "cdc_lakehouse"
    run_medallion_pipeline(spark, raw_datasets, lakehouse, batch_id="b1")

    silver_orders_path = lakehouse / "silver" / "orders"
    initial_count = spark.read.format("delta").load(str(silver_orders_path)).count()

    cdc_raw = spark.createDataFrame(
        [
            # Newer UPDATE for ORD-000001
            (
                "ORD-000001",
                1,
                1,
                888.88,
                0.0,
                "USD",
                "completed",
                "eu-west",
                None,
                "2026-01-01T00:00:00Z",
                "2026-12-31T23:59:59Z",
                "UPDATE",
            ),
            # Stale UPDATE for ORD-000003 (older updated_at must NOT overwrite)
            (
                "ORD-000003",
                1,
                1,
                1.01,
                0.0,
                "USD",
                "cancelled",
                "eu-west",
                None,
                "2026-01-01T00:00:00Z",
                "2020-01-01T00:00:00Z",
                "UPDATE",
            ),
            # New INSERT
            (
                "ORD-999999",
                2,
                2,
                321.0,
                0.0,
                "USD",
                "completed",
                "us-east",
                None,
                "2026-02-01T12:00:00Z",
                "2026-02-01T12:05:00Z",
                "INSERT",
            ),
            # DELETE existing ORD-000002
            (
                "ORD-000002",
                1,
                1,
                10.0,
                0.0,
                "USD",
                "cancelled",
                "eu-west",
                None,
                "2026-01-01T00:00:00Z",
                "2026-12-31T23:59:59Z",
                "DELETE",
            ),
        ],
        schema=(
            "order_id STRING, customer_id INT, product_id INT, amount DOUBLE, "
            "discount_pct DOUBLE, currency STRING, status STRING, region STRING, "
            "promo_code STRING, order_ts STRING, updated_at STRING, op_type STRING"
        ),
    )
    cdc_valid, _ = transform_orders(cdc_raw)
    cdc_valid = (
        cdc_valid.withColumn("_batch_id", F.lit("b_cdc"))
        .withColumn("_source_format", F.lit("cdc"))
        .withColumn("_ingested_at", F.current_timestamp())
    )

    metrics = merge_silver_orders(spark, silver_orders_path, cdc_valid)
    assert metrics["num_inserted"] == 1
    assert metrics["num_updated"] == 1
    assert metrics["num_deleted"] == 1

    final_df = spark.read.format("delta").load(str(silver_orders_path))
    assert final_df.count() == initial_count  # +1 insert, -1 delete
    assert final_df.filter(F.col("order_id") == "ORD-000001").collect()[0]["amount"] == 888.88
    assert final_df.filter(F.col("order_id") == "ORD-000003").collect()[0]["amount"] != 1.01
    assert final_df.filter(F.col("order_id") == "ORD-000002").count() == 0
    assert final_df.filter(F.col("order_id") == "ORD-999999").count() == 1


def test_08_schema_evolution(spark: SparkSession, tmp_path: Path) -> None:
    """Task 8: Verify schema enforcement, mergeSchema append, and autoMerge MERGE."""
    result = run_schema_evolution_scenario(spark, tmp_path / "schema_evo")
    assert result["schema_enforced"] is True
    assert result["null_backfilled_rows"] == 2
    assert "fulfillment_center" in result["v3_columns"]
    assert result["final_row_count"] == 4
    assert result["delta_versions"] >= 3


def test_09_duplicates_scenario(spark: SparkSession, tmp_path: Path) -> None:
    """Task 9: Verify duplicate keys fail raw MERGE and resolve cleanly via window dedup."""
    result = run_duplicate_scenario(spark, tmp_path / "dup_lab")
    assert result["raw_merge_failed"] is True
    assert result["input_rows"] == 6
    assert result["deduped_rows"] == 3
    assert result["audit_duplicate_rows"] == 3
    assert result["final_target_rows"] == 3
    assert result["ord_d2_status"] == "completed"
    assert result["ord_d2_amount"] == 240.0
    assert result["ord_d3_status"] == "completed"
    assert result["ord_d3_amount"] == 95.0


def test_10_spark_ui_inspection(spark: SparkSession, tmp_path: Path) -> None:
    """Task 10: Query live Spark UI REST API and verify job/stage/task/SQL telemetry."""
    df = spark.range(0, 1000).repartition(4).groupBy((F.col("id") % 5).alias("k")).count()
    df.collect()

    report_file = tmp_path / "spark_ui_report.json"
    report = inspect_spark_ui(spark, sample_df=df, report_path=report_file)
    assert report["applications_count"] >= 1
    assert report["jobs_succeeded"] >= 1
    assert report["stages_total"] >= 1
    assert report["total_tasks"] >= 1
    assert report["sample_physical_plan"] != ""
    assert report_file.exists()


def test_11_data_skew_and_fixes(spark: SparkSession) -> None:
    """Task 11: Reproduce skewed join and verify Salting, AQE Skew Join, and Broadcast fixes."""
    report = run_data_skew_experiment(
        spark,
        total_fact_rows=15_000,
        hot_key_ratio=0.85,
        num_normal_keys=200,
        salt_buckets=8,
        shuffle_partitions=8,
    )
    assert report["results_identical"] is True
    assert report["baseline_skewed"]["skew_ratio"] > 3.0
    assert report["salted"]["skew_ratio"] < report["baseline_skewed"]["skew_ratio"]
    assert report["aqe_skew_join"]["aqe_enabled_in_plan"] is True
    assert report["broadcast_join"]["broadcast_in_plan"] is True


def test_12_join_performance_benchmark(spark: SparkSession) -> None:
    """Task 12: Benchmark BroadcastHashJoin, SortMergeJoin, and ShuffledHashJoin."""
    report = benchmark_join_strategies(
        spark,
        fact_rows=15_000,
        dim_rows=1_000,
        iterations=2,
        shuffle_partitions=4,
    )
    assert report["checksums_identical"] is True
    strategies = report["strategies"]
    assert strategies["broadcast_hash"]["operator_verified"] is True
    assert strategies["sort_merge"]["operator_verified"] is True
    assert strategies["shuffle_hash"]["operator_verified"] is True
    assert (
        strategies["broadcast_hash"]["exchange_count"] < strategies["sort_merge"]["exchange_count"]
    )


def test_13_small_files_problem_and_optimize(spark: SparkSession, tmp_path: Path) -> None:
    """Task 13: Create fragmented Delta table, compact with OPTIMIZE, and reclaim via VACUUM."""
    report = run_small_files_experiment(
        spark,
        table_path=tmp_path / "small_files_tbl",
        num_small_files=40,
        total_rows=2_000,
    )
    assert report["data_unchanged"] is True
    assert report["before_optimize"]["file_count"] == 40
    assert report["optimize_metrics"]["num_files_removed"] == 40
    assert report["after_vacuum"]["file_count"] < report["before_optimize"]["file_count"]
    assert report["after_vacuum"]["avg_file_bytes"] > report["before_optimize"]["avg_file_bytes"]


def test_14_idempotent_job_rerun_and_recovery(
    spark: SparkSession,
    raw_datasets: dict[str, Path],
    tmp_path: Path,
) -> None:
    """Task 14: Verify idempotent identical reruns, post-failure recovery, and incremental batch reruns."""
    lakehouse = tmp_path / "idem_lakehouse"

    # 1. Identical batch rerun produces exact same counts
    run1 = run_medallion_pipeline(spark, raw_datasets, lakehouse, batch_id="batch_01")
    run2 = run_medallion_pipeline(spark, raw_datasets, lakehouse, batch_id="batch_01")
    assert run1["bronze"]["orders"]["total_rows"] == run2["bronze"]["orders"]["total_rows"] == 120
    assert run1["silver"]["orders"]["total_rows"] == run2["silver"]["orders"]["total_rows"] == 118
    assert (
        run1["gold"]["customer_360"]["row_count"] == run2["gold"]["customer_360"]["row_count"] == 30
    )

    # 2. Simulated failure mid-job (before Gold) followed by recovery rerun
    raw_batch2_dir = tmp_path / "raw_batch2"
    raw_batch2 = generate_multiformat_datasets(
        raw_batch2_dir, num_orders=60, num_customers=30, num_products=15, seed=99
    )
    with pytest.raises(RuntimeError, match="Simulated job failure"):
        run_medallion_pipeline(
            spark,
            raw_batch2,
            lakehouse,
            batch_id="batch_02",
            fail_before_gold=True,
        )

    recovery_run = run_medallion_pipeline(
        spark,
        raw_batch2,
        lakehouse,
        batch_id="batch_02",
        fail_before_gold=False,
    )
    recovery_rerun = run_medallion_pipeline(
        spark,
        raw_batch2,
        lakehouse,
        batch_id="batch_02",
        fail_before_gold=False,
    )
    assert (
        recovery_run["bronze"]["orders"]["total_rows"]
        == recovery_rerun["bronze"]["orders"]["total_rows"]
        == 180
    )
    assert (
        recovery_run["silver"]["orders"]["total_rows"]
        == recovery_rerun["silver"]["orders"]["total_rows"]
    )
    assert (
        recovery_run["gold"]["customer_360"]["row_count"]
        == recovery_rerun["gold"]["customer_360"]["row_count"]
        == 30
    )
