"""End-to-end CLI runner demonstrating all 14 local PySpark and Delta Lake tasks."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import time

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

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


def run_all_demos(
    work_dir: Path,
    keep_ui_seconds: int = 0,
    clean: bool = True,
) -> dict[str, object]:
    """Run all 14 PySpark & Delta Lake tasks sequentially and return structured metrics."""
    work_dir = Path(work_dir)
    if clean and work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    raw_dir = work_dir / "raw"
    lakehouse_dir = work_dir / "lakehouse"
    event_log_dir = work_dir / "spark-events"
    reports_dir = work_dir / "reports"

    spark: SparkSession = create_spark_session(
        app_name="inno_azure_spark_lab",
        warehouse_dir=work_dir / "warehouse",
        event_log_dir=event_log_dir,
        shuffle_partitions=8,
    )

    try:
        # 1. Local Spark environment
        task_01 = {
            "spark_version": spark.version,
            "master": spark.sparkContext.master,
            "ui_url": spark.sparkContext.uiWebUrl,
            "delta_extensions": spark.conf.get("spark.sql.extensions", ""),
        }
        print(f"[1/14] Spark Environment: v{task_01['spark_version']} | UI={task_01['ui_url']}")

        # 2. Multi-format CSV, JSON, Parquet I/O
        raw_paths = generate_multiformat_datasets(
            raw_dir, num_orders=500, num_customers=100, num_products=50, seed=42
        )
        task_02 = inspect_multiformat_reads(spark, raw_paths)
        print(
            "[2/14] Multi-format Reads: "
            f"CSV={task_02['csv_orders']['row_count']}, "
            f"JSON={task_02['json_customers']['row_count']}, "
            f"Parquet={task_02['parquet_products']['row_count']}"
        )

        # 3. PySpark transformations
        orders_raw = read_csv_orders(spark, raw_paths["csv"])
        customers_raw = read_json_customers(spark, raw_paths["json"])
        products_raw = read_parquet_products(spark, raw_paths["parquet"])

        valid_orders, quarantine_orders = transform_orders(orders_raw)
        cleaned_customers = transform_customers(customers_raw)
        enriched = build_enriched_orders_join(valid_orders, cleaned_customers, products_raw)
        region_pivot = aggregate_region_category_pivot(enriched)

        task_03 = {
            "valid_orders": valid_orders.count(),
            "quarantine_orders": quarantine_orders.count(),
            "cleaned_customers": cleaned_customers.count(),
            "pivot_regions": region_pivot.count(),
        }
        print(
            f"[3/14] Transformations: valid={task_03['valid_orders']}, "
            f"quarantine={task_03['quarantine_orders']}, pivot_regions={task_03['pivot_regions']}"
        )

        # 4. Complex Joins (3-way, left_anti, left_semi, non-equi temporal AS-OF, null-safe promo)
        inactive_customers = find_customers_without_orders(cleaned_customers, valid_orders)
        high_val_customers = find_high_value_customers_semi(
            cleaned_customers, valid_orders, min_amount=200.0
        )

        price_history_df = spark.createDataFrame(
            [
                (1, 100.0, "2025-12-01T00:00:00Z", "2026-01-15T00:00:00Z"),
                (1, 115.0, "2026-01-15T00:00:00Z", "2026-03-01T00:00:00Z"),
                (2, 50.0, "2025-12-01T00:00:00Z", "2026-03-01T00:00:00Z"),
            ],
            ["product_id", "historical_price", "effective_from", "effective_to"],
        ).select(
            "product_id",
            "historical_price",
            F.to_timestamp("effective_from").alias("effective_from"),
            F.to_timestamp("effective_to").alias("effective_to"),
        )
        as_of_joined = join_orders_with_price_history(valid_orders, price_history_df)

        promo_rules_df = spark.createDataFrame(
            [
                ("eu-west", None, 0.0, "eu_west_default"),
                ("eu-west", "SAVE10", 0.10, "eu_west_save10"),
                ("us-east", None, 0.02, "us_east_default"),
            ],
            ["region", "promo_code", "promo_bonus_pct", "rule_label"],
        )
        null_safe_joined = join_with_null_safe_promo(valid_orders, promo_rules_df)

        task_04 = {
            "enriched_3way_rows": enriched.count(),
            "customers_without_orders_anti": inactive_customers.count(),
            "high_value_customers_semi": high_val_customers.count(),
            "as_of_temporal_rows": as_of_joined.count(),
            "null_safe_matched_defaults": null_safe_joined.filter(
                F.col("promo_code").isNull() & F.col("rule_label").isNotNull()
            ).count(),
        }
        print(
            f"[4/14] Complex Joins: 3-way={task_04['enriched_3way_rows']}, "
            f"anti={task_04['customers_without_orders_anti']}, "
            f"semi={task_04['high_value_customers_semi']}, "
            f"as_of={task_04['as_of_temporal_rows']}"
        )

        # 5. Window Functions
        windowed_orders = apply_customer_order_windows(enriched)
        category_ranked = rank_products_per_category(enriched)
        task_05 = {
            "windowed_rows": windowed_orders.count(),
            "max_customer_order_seq": int(
                windowed_orders.agg(F.max("customer_order_seq")).collect()[0][0]
            ),
            "category_leaderboard_rows": category_ranked.count(),
        }
        print(
            f"[5/14] Window Functions: rows={task_05['windowed_rows']}, "
            f"max_seq={task_05['max_customer_order_seq']}, leaderboard={task_05['category_leaderboard_rows']}"
        )

        # 6. Bronze / Silver / Gold Medallion pipeline
        batch_1 = run_medallion_pipeline(
            spark, raw_paths, lakehouse_dir, batch_id="batch_2026_01_01"
        )
        print(
            f"[6/14] Medallion (Bronze/Silver/Gold): "
            f"Bronze orders={batch_1['bronze']['orders']['total_rows']}, "
            f"Silver orders={batch_1['silver']['orders']['total_rows']}, "
            f"Gold customer_360={batch_1['gold']['customer_360']['row_count']}"
        )

        # 7. Delta MERGE CDC (UPDATE, INSERT, DELETE, stale update ignored)
        cdc_df = spark.createDataFrame(
            [
                (
                    "ORD-000001",
                    1,
                    1,
                    999.99,
                    0.0,
                    "USD",
                    "completed",
                    "eu-west",
                    None,
                    "2026-01-01T00:00:00Z",
                    "2026-12-31T23:59:59Z",
                    "UPDATE",
                ),
                (
                    "ORD-999001",
                    2,
                    2,
                    250.0,
                    0.1,
                    "USD",
                    "completed",
                    "us-east",
                    "VIP20",
                    "2026-02-01T10:00:00Z",
                    "2026-02-01T10:05:00Z",
                    "INSERT",
                ),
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
            [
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
                "op_type",
            ],
        )
        cdc_valid, _ = transform_orders(cdc_df)
        cdc_valid = cdc_valid.withColumn("_batch_id", F.lit("batch_cdc_demo")).withColumn(
            "_source_format", F.lit("cdc")
        ).withColumn("_ingested_at", F.current_timestamp())
        task_07 = merge_silver_orders(spark, lakehouse_dir / "silver" / "orders", cdc_valid)
        print(
            f"[7/14] Delta MERGE CDC: inserted={task_07['num_inserted']}, "
            f"updated={task_07['num_updated']}, deleted={task_07['num_deleted']}"
        )

        # 8. Schema Evolution
        task_08 = run_schema_evolution_scenario(spark, work_dir / "labs" / "schema_evolution")
        print(
            f"[8/14] Schema Evolution: enforced={task_08['schema_enforced']}, "
            f"cols {len(task_08['v1_columns'])}->{len(task_08['v3_columns'])}, "
            f"versions={task_08['delta_versions']}"
        )

        # 9. Duplicates Scenario
        task_09 = run_duplicate_scenario(spark, work_dir / "labs" / "duplicates")
        print(
            f"[9/14] Duplicates Scenario: input={task_09['input_rows']}, "
            f"deduped={task_09['deduped_rows']}, raw_merge_failed={task_09['raw_merge_failed']}"
        )

        # 11. Data Skew & Fixes
        task_11 = run_data_skew_experiment(spark, total_fact_rows=50_000, hot_key_ratio=0.85)
        print(
            f"[11/14] Data Skew: baseline_ratio={task_11['baseline_skewed']['skew_ratio']} -> "
            f"salted_ratio={task_11['salted']['skew_ratio']} | "
            f"identical={task_11['results_identical']}"
        )

        # 12. Join Performance Benchmark
        task_12 = benchmark_join_strategies(spark, fact_rows=50_000, dim_rows=2_000, iterations=2)
        print(
            f"[12/14] Join Benchmark: fastest={task_12['fastest_strategy']} | "
            f"BHJ={task_12['strategies']['broadcast_hash']['mean_ms']}ms, "
            f"SMJ={task_12['strategies']['sort_merge']['mean_ms']}ms, "
            f"SHJ={task_12['strategies']['shuffle_hash']['mean_ms']}ms"
        )

        # 13. Small Files Problem
        task_13 = run_small_files_experiment(
            spark,
            table_path=work_dir / "labs" / "small_files_delta",
            num_small_files=80,
            total_rows=4_000,
        )
        print(
            f"[13/14] Small Files: files {task_13['before_optimize']['file_count']} -> "
            f"{task_13['after_vacuum']['file_count']} | "
            f"read {task_13['before_optimize']['read_ms']}ms -> {task_13['after_vacuum']['read_ms']}ms"
        )

        # 14. Idempotent Job Rerun (using fresh isolated lakehouse dir)
        rerun_dir = work_dir / "labs" / "idempotency"
        run1 = run_medallion_pipeline(spark, raw_paths, rerun_dir, batch_id="batch_idem_01")
        run2 = run_medallion_pipeline(spark, raw_paths, rerun_dir, batch_id="batch_idem_01")
        task_14 = {
            "run1_silver_orders": run1["silver"]["orders"]["total_rows"],
            "run2_silver_orders": run2["silver"]["orders"]["total_rows"],
            "run1_gold_c360": run1["gold"]["customer_360"]["row_count"],
            "run2_gold_c360": run2["gold"]["customer_360"]["row_count"],
            "idempotent": (
                run1["bronze"]["orders"]["total_rows"] == run2["bronze"]["orders"]["total_rows"]
                and run1["silver"]["orders"]["total_rows"] == run2["silver"]["orders"]["total_rows"]
                and run1["gold"]["customer_360"]["row_count"]
                == run2["gold"]["customer_360"]["row_count"]
            ),
        }
        print(
            f"[14/14] Idempotent Rerun: silver_orders={task_14['run1_silver_orders']} == "
            f"{task_14['run2_silver_orders']} (idempotent={task_14['idempotent']})"
        )

        # 10. Spark UI Inspection (run near end to capture all jobs/stages/SQL)
        task_10 = inspect_spark_ui(
            spark,
            sample_df=windowed_orders,
            report_path=reports_dir / "spark_ui_snapshot.json",
        )
        print(
            f"[10/14] Spark UI Inspector: jobs={task_10['jobs_total']} "
            f"(succeeded={task_10['jobs_succeeded']}), stages={task_10['stages_total']}, "
            f"tasks={task_10['total_tasks']}"
        )

        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "task_01_spark_env": task_01,
            "task_02_multiformat_io": task_02,
            "task_03_transformations": task_03,
            "task_04_complex_joins": task_04,
            "task_05_window_functions": task_05,
            "task_06_medallion": batch_1,
            "task_07_delta_merge": task_07,
            "task_08_schema_evolution": task_08,
            "task_09_duplicates": task_09,
            "task_10_spark_ui": task_10,
            "task_11_data_skew": task_11,
            "task_12_join_benchmark": task_12,
            "task_13_small_files": task_13,
            "task_14_idempotent_rerun": task_14,
        }
        reports_dir.mkdir(parents=True, exist_ok=True)
        (reports_dir / "pipeline_summary.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )

        if keep_ui_seconds > 0:
            print(
                f"Spark UI available at {spark.sparkContext.uiWebUrl} "
                f"for {keep_ui_seconds}s..."
            )
            time.sleep(keep_ui_seconds)

        return summary
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run local PySpark & Delta Lake 14-task demo.")
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=Path(".spark_runtime"),
        help="Working directory for generated data, Delta tables, and reports",
    )
    parser.add_argument(
        "--keep-ui-seconds",
        type=int,
        default=0,
        help="Keep SparkSession alive N seconds after completion for manual Spark UI inspection",
    )
    args = parser.parse_args()
    run_all_demos(work_dir=args.work_dir, keep_ui_seconds=args.keep_ui_seconds)


if __name__ == "__main__":
    main()
