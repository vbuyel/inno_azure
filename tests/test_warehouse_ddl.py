"""Tests for Azure Synapse Dedicated SQL Pool DDL scripts and local SQLite mock validator."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from warehouse.benchmark import run_optimization_benchmark
from warehouse.ddl_loader import (
    DDL_ROOT,
    list_analytics_scripts,
    list_ddl_scripts,
    list_etl_scripts,
    load_ddl,
)
from warehouse.load_test_data import load_test_data
from warehouse.mock_validator import (
    run_mock_sqlite_validation,
    transpile_synapse_to_sqlite,
    validate_synapse_ddl,
)
from warehouse.scd import (
    apply_scd1_dim_product,
    apply_scd2_dim_customer,
    verify_star_schema_integrity,
)

EXPECTED_DDL_SCRIPTS = [
    "00_schemas.sql",
    "01_staging_tables.sql",
    "02_dim_date.sql",
    "03_dim_customer.sql",
    "04_dim_product.sql",
    "05_fact_orders.sql",
    "06_gold_marts.sql",
    "07_views_and_stats.sql",
    "08_indexes.sql",
]


def test_all_warehouse_ddl_scripts_present_and_ordered() -> None:
    """Verify all expected ordered DDL scripts exist under `warehouse/sql/`."""
    assert list_ddl_scripts() == EXPECTED_DDL_SCRIPTS
    for script in EXPECTED_DDL_SCRIPTS:
        content = load_ddl(script)
        assert content.strip(), f"DDL script {script} is empty"
        assert (DDL_ROOT / script).is_file()


def test_load_ddl_rejects_traversal_and_missing_files() -> None:
    """Ensure `load_ddl` rejects path traversal, non-sql files, and missing scripts."""
    with pytest.raises(ValueError):
        load_ddl("../ddl_loader.py")
    with pytest.raises(ValueError):
        load_ddl("00_schemas.txt")
    with pytest.raises(FileNotFoundError):
        load_ddl("99_missing.sql")


def test_synapse_ddl_static_policy_audit_passes() -> None:
    """Verify Synapse Dedicated SQL Pool distribution, index, partitioning, and SCD2 rules."""
    report = validate_synapse_ddl()
    assert report.is_valid, f"Unexpected DDL audit errors: {report.errors}"
    assert report.schemas == ["stg", "dwh", "mart"]

    expected_tables = {
        "stg.orders",
        "stg.customers",
        "stg.products",
        "dwh.dim_date",
        "dwh.dim_customer",
        "dwh.dim_product",
        "dwh.fact_orders",
        "mart.customer_360",
        "mart.daily_region_revenue",
        "mart.category_leaderboard",
    }
    assert set(report.tables.keys()) == expected_tables

    # Staging tables: ROUND_ROBIN + HEAP
    for stg_table in ("stg.orders", "stg.customers", "stg.products"):
        assert report.tables[stg_table].distribution == "ROUND_ROBIN"
        assert report.tables[stg_table].storage == "HEAP"

    # Dimensions: REPLICATE
    assert report.tables["dwh.dim_date"].distribution == "REPLICATE"
    assert report.tables["dwh.dim_date"].storage == "CLUSTERED INDEX"
    assert report.tables["dwh.dim_customer"].distribution == "REPLICATE"
    assert report.tables["dwh.dim_customer"].storage == "CLUSTERED COLUMNSTORE INDEX"
    assert report.tables["dwh.dim_product"].distribution == "REPLICATE"
    assert report.tables["dwh.dim_product"].storage == "CLUSTERED COLUMNSTORE INDEX"

    # Fact table: HASH + CCI + RANGE RIGHT PARTITION
    fact = report.tables["dwh.fact_orders"]
    assert fact.distribution == "HASH(CUSTOMER_ID)"
    assert fact.storage == "CLUSTERED COLUMNSTORE INDEX"
    assert fact.partitioned is True

    # Views, statistics, and secondary indexes
    assert report.views == ["dwh.vw_dim_customer_current", "mart.vw_orders_enriched"]
    assert len(report.statistics) == 7
    assert len(report.indexes) == 6
    assert list_etl_scripts() == ["etl/scd1_dim_product.sql", "etl/scd2_dim_customer.sql"]
    assert len(list_analytics_scripts()) == 5


def test_gold_mart_tables_align_with_pyspark_gold_schemas() -> None:
    """Verify `mart.*` DDL columns cover every column produced by `processing/gold/aggregate_gold.py`."""
    report = validate_synapse_ddl()

    c360_expected = {
        "customer_id",
        "full_name",
        "tier",
        "city",
        "country",
        "is_vip",
        "total_orders",
        "completed_orders",
        "lifetime_net_spend",
        "avg_order_value",
        "last_order_ts",
        "lifetime_spend_rank",
        "spend_quartile",
    }
    assert c360_expected.issubset(set(report.tables["mart.customer_360"].columns))

    daily_expected = {
        "order_date",
        "region",
        "category",
        "order_count",
        "gross_revenue",
        "net_revenue",
        "rolling_3day_net_revenue",
    }
    assert daily_expected.issubset(set(report.tables["mart.daily_region_revenue"].columns))

    leaderboard_expected = {
        "category",
        "product_id",
        "sku",
        "order_count",
        "total_revenue",
        "category_rank",
        "category_revenue_share",
    }
    assert leaderboard_expected.issubset(set(report.tables["mart.category_leaderboard"].columns))


def test_mock_sqlite_transpilation_and_star_schema_execution() -> None:
    """Verify transpiled Synapse DDL executes cleanly in SQLite mock with SCD2 & Star Join."""
    statements = transpile_synapse_to_sqlite()
    assert len(statements) >= 12

    result = run_mock_sqlite_validation()
    assert result["mode"] == "mock_sqlite"
    assert len(result["tables_created"]) == 10
    assert result["current_customers"] == [(2, 101, "gold", 1)]
    assert result["enriched_orders"] == [
        ("ORD-000001", "2026-01-15", "Alice Meyer", "gold", "SKU-0501", 160.0)
    ]


def test_load_test_data_populates_all_layers_idempotently(tmp_path: Path) -> None:
    """Verify Python test data loader populates stg, dwh (with SCD2), and mart idempotently."""
    db_file = tmp_path / "warehouse_mock.db"

    first = load_test_data(
        db_path=db_file, num_orders=200, num_customers=40, num_products=20, seed=42
    )
    second = load_test_data(
        db_path=db_file, num_orders=200, num_customers=40, num_products=20, seed=42
    )

    assert first["mode"] == "mock_sqlite"
    assert first["row_counts"] == second["row_counts"]
    assert first["top_customers"] == second["top_customers"]

    counts = first["row_counts"]
    assert counts["stg.orders"] == 200
    assert counts["stg.customers"] == 40
    assert counts["stg.products"] == 20
    # Every 50th order has negative amount and is quarantined
    assert first["quarantined_orders"] == 4
    assert counts["dwh.fact_orders"] == 196
    assert counts["dwh.dim_product"] == 20
    assert counts["dwh.dim_date"] == 35
    # SCD Type 2 creates >40 rows in dim_customer, while mart.customer_360 has 40 current customers
    assert first["scd2_historical_rows"] > 0
    assert counts["dwh.dim_customer"] == 40 + first["scd2_historical_rows"]
    assert counts["mart.customer_360"] == 40
    assert counts["mart.daily_region_revenue"] > 0
    assert counts["mart.category_leaderboard"] > 0

    # Verify point-in-time join & Gold mart referential consistency in the SQLite file
    conn = sqlite3.connect(db_file)
    try:
        current_count = conn.execute(
            "SELECT COUNT(*) FROM dwh__vw_dim_customer_current"
        ).fetchone()[0]
        enriched_count = conn.execute("SELECT COUNT(*) FROM mart__vw_orders_enriched").fetchone()[0]
        assert current_count == 40
        assert enriched_count == 196
        integrity = verify_star_schema_integrity(conn)
        assert integrity == {
            "orphan_customer_sk": 0,
            "orphan_product_sk": 0,
            "orphan_date_key": 0,
            "duplicate_current_customers": 0,
        }
    finally:
        conn.close()


def test_scd1_dim_product_overwrites_in_place_and_is_idempotent(tmp_path: Path) -> None:
    """Verify SCD Type 1 updates attributes in-place preserving product_sk and inserts new products."""
    db_file = tmp_path / "scd1.db"
    load_test_data(db_path=db_file, num_orders=100, num_customers=20, num_products=10, seed=42)

    conn = sqlite3.connect(db_file)
    try:
        orig_sk = conn.execute(
            "SELECT product_sk FROM dwh__dim_product WHERE product_id = 1"
        ).fetchone()[0]

        batch = [
            {
                "product_id": 1,
                "sku": "SKU-0001-UPDATED",
                "category": "electronics",
                "unit_price": 321.50,
                "updated_at": "2026-02-02T00:00:00",
            },
            {
                "product_id": 999,
                "sku": "SKU-0999",
                "category": "books",
                "unit_price": 45.00,
                "updated_at": "2026-02-02T00:00:00",
            },
        ]
        m1 = apply_scd1_dim_product(conn, batch)
        assert (m1.inserted, m1.updated, m1.unchanged) == (1, 1, 0)

        # Surrogate key preserved, attributes overwritten, still 1 row for product_id=1
        rows = conn.execute(
            "SELECT product_sk, sku, unit_price FROM dwh__dim_product WHERE product_id = 1"
        ).fetchall()
        assert rows == [(orig_sk, "SKU-0001-UPDATED", 321.50)]

        # Re-applying identical batch is a no-op
        m2 = apply_scd1_dim_product(conn, batch)
        assert (m2.inserted, m2.updated, m2.unchanged) == (0, 0, 2)
    finally:
        conn.close()


def test_scd2_dim_customer_versions_history_and_is_idempotent(tmp_path: Path) -> None:
    """Verify SCD Type 2 expires old row, inserts new active version, and ignores unchanged rows."""
    db_file = tmp_path / "scd2.db"
    load_test_data(db_path=db_file, num_orders=100, num_customers=20, num_products=10, seed=42)

    conn = sqlite3.connect(db_file)
    try:
        batch = [
            {
                "customer_id": 1,
                "full_name": "Customer 001",
                "tier": "platinum",
                "city": "Berlin",
                "country": "DE",
                "tag_count": 3,
                "is_vip": 1,
                "updated_at": "2026-02-05T00:00:00",
            },
            {
                "customer_id": 999,
                "full_name": "Customer 999",
                "tier": "silver",
                "city": "Warsaw",
                "country": "PL",
                "tag_count": 1,
                "is_vip": 0,
                "updated_at": "2026-02-05T00:00:00",
            },
        ]
        m1 = apply_scd2_dim_customer(conn, batch)
        assert (m1.inserted_new, m1.expired_and_versioned, m1.unchanged) == (1, 1, 0)

        versions = conn.execute(
            """
            SELECT tier, effective_from, effective_to, is_current
            FROM dwh__dim_customer
            WHERE customer_id = 1
            ORDER BY customer_sk ASC
            """
        ).fetchall()
        assert len(versions) == 2
        assert versions[0][3] == 0
        assert versions[0][2] == "2026-02-05T00:00:00"
        assert versions[1] == ("platinum", "2026-02-05T00:00:00", "9999-12-31T23:59:59", 1)

        # Re-applying identical batch is a no-op
        m2 = apply_scd2_dim_customer(conn, batch)
        assert (m2.inserted_new, m2.expired_and_versioned, m2.unchanged) == (0, 0, 2)
        assert verify_star_schema_integrity(conn)["duplicate_current_customers"] == 0
    finally:
        conn.close()


def test_analytical_queries_execution_plans_and_before_after_optimization(tmp_path: Path) -> None:
    """Verify all 5 analytical queries match results before/after indexes and adopt indexes in plans."""
    db_file = tmp_path / "bench.db"
    results = run_optimization_benchmark(
        db_path=db_file,
        num_orders=3000,
        num_customers=150,
        num_products=40,
        iterations=3,
        seed=42,
    )
    assert len(results) == 5
    for res in results:
        assert res.results_match is True
        assert res.row_count > 0
        assert res.before_plan and res.after_plan
        assert res.uses_index_after is True, (
            f"{res.query_name} did not use an index: {res.after_plan}"
        )

    # Verify architectural comparison doc exists (Task 10)
    comparison_doc = (
        Path(__file__).resolve().parent.parent / "warehouse" / "ARCHITECTURE_COMPARISON.md"
    )
    assert comparison_doc.is_file()
    content = comparison_doc.read_text(encoding="utf-8")
    assert "Azure Synapse" in content and "Microsoft Fabric" in content
