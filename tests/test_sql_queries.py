"""Tests for domain-organized `.sql` files, `sql_loader`, and `sql_store` constraints."""

from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.database import sql_store
from ingestion.database.sql_loader import SQL_ROOT, list_schema_scripts, load_sql
from ingestion.database.sql_store import DEFAULT_EPOCH_WATERMARK, IncrementalSqlStore

EXPECTED_SQL_FILES: set[str] = {
    "schema/01_source_tables.sql",
    "schema/02_etl_watermarks.sql",
    "schema/03_etl_pipeline_logs.sql",
    "source/seed_orders.sql",
    "source/seed_customers.sql",
    "source/seed_products.sql",
    "source/upsert_orders.sql",
    "source/upsert_customers.sql",
    "source/upsert_products.sql",
    "incremental/fetch_orders_delta.sql",
    "incremental/fetch_customers_delta.sql",
    "incremental/fetch_products_delta.sql",
    "watermark/get_watermark.sql",
    "watermark/upsert_watermark.sql",
    "watermark/get_all_watermarks.sql",
    "logging/start_log_entry.sql",
    "logging/finish_log_entry.sql",
    "logging/get_logs_by_run.sql",
    "logging/get_all_logs.sql",
}


def test_all_sql_files_present_and_non_empty() -> None:
    """Verify every expected `.sql` file exists under SQL_ROOT and loads non-empty SQL."""
    discovered = {
        path.relative_to(SQL_ROOT).as_posix()
        for path in SQL_ROOT.rglob("*.sql")
        if path.is_file()
    }
    assert discovered == EXPECTED_SQL_FILES

    for rel_path in sorted(discovered):
        content = load_sql(rel_path)
        assert content.strip(), f"SQL file {rel_path} is empty"

    assert list_schema_scripts() == [
        "schema/01_source_tables.sql",
        "schema/02_etl_watermarks.sql",
        "schema/03_etl_pipeline_logs.sql",
    ]


def test_load_sql_rejects_traversal_and_missing_files() -> None:
    """Verify path traversal / non-sql raises ValueError and missing files raise FileNotFoundError."""
    with pytest.raises(ValueError):
        load_sql("../sql_store.py")

    with pytest.raises(ValueError):
        load_sql("schema/../../sql_loader.py")

    with pytest.raises(FileNotFoundError):
        load_sql("watermark/missing.sql")


def test_sql_store_contains_no_inline_sql() -> None:
    """Ensure sql_store.py does not embed raw inline SQL statements."""
    source = Path(sql_store.__file__).read_text(encoding="utf-8")
    for forbidden in ("SELECT ", "INSERT ", "UPDATE ", "CREATE TABLE"):
        assert forbidden not in source


def test_fetch_incremental_rows_rejects_non_updated_at_watermark(tmp_path: Path) -> None:
    """Ensure only `updated_at` is accepted as the watermark column for delta queries."""
    store = IncrementalSqlStore(tmp_path / "x.db")
    store.initialize_schema()
    with pytest.raises(ValueError):
        store.fetch_incremental_rows("orders", DEFAULT_EPOCH_WATERMARK, watermark_column="amount")
