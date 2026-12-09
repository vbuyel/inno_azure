"""Tests for Azure Synapse Dedicated SQL Pool DDL scripts and local SQLite mock validator."""

from __future__ import annotations

import pytest

from warehouse.ddl_loader import DDL_ROOT, list_ddl_scripts, load_ddl
from warehouse.mock_validator import (
    run_mock_sqlite_validation,
    transpile_synapse_to_sqlite,
    validate_synapse_ddl,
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

    # Views and statistics
    assert report.views == ["dwh.vw_dim_customer_current", "mart.vw_orders_enriched"]
    assert len(report.statistics) == 7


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
