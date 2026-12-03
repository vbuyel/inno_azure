"""SQLite-backed SQL store for incremental load, watermark pattern, and pipeline logging."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Iterator

import pandas as pd

from ingestion.database.sql_loader import list_schema_scripts, load_sql

DEFAULT_EPOCH_WATERMARK = "1970-01-01T00:00:00Z"

ALLOWED_SOURCE_TABLES: dict[str, tuple[str, ...]] = {
    "orders": ("order_id", "customer_id", "amount", "status", "updated_at"),
    "customers": ("customer_id", "full_name", "country", "tier", "updated_at"),
    "products": ("product_id", "sku", "category", "price", "updated_at"),
}


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_source_table(table_name: str, watermark_column: str = "updated_at") -> None:
    if table_name not in ALLOWED_SOURCE_TABLES:
        raise ValueError(f"Unsupported source table: {table_name!r}")
    if watermark_column not in ALLOWED_SOURCE_TABLES[table_name]:
        raise ValueError(
            f"Unsupported watermark column {watermark_column!r} for table {table_name!r}"
        )
    if watermark_column != "updated_at":
        raise ValueError("Only 'updated_at' watermark column is supported by SQL delta queries")


class IncrementalSqlStore:
    """Manages source tables, watermarks (`etl_watermarks`), and logs (`etl_pipeline_logs`)."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize_schema(self) -> None:
        """Create source tables, watermark table, and pipeline logging table."""
        with self._connect() as conn:
            for script_path in list_schema_scripts():
                conn.executescript(load_sql(script_path))

    def seed_initial_data(self) -> None:
        """Populate initial records across orders, customers, and products (idempotent)."""
        seed_batches: dict[str, list[tuple[object, ...]]] = {
            "orders": [
                (1, 101, 120.50, "completed", "2026-12-01T09:00:00Z"),
                (2, 102, 75.00, "pending", "2026-12-01T10:15:00Z"),
                (3, 103, 340.00, "completed", "2026-12-01T11:30:00Z"),
            ],
            "customers": [
                (101, "Alice Smith", "DE", "gold", "2026-12-01T08:00:00Z"),
                (102, "Bob Mueller", "NL", "silver", "2026-12-01T09:30:00Z"),
                (103, "Clara Novak", "PL", "bronze", "2026-12-01T10:45:00Z"),
            ],
            "products": [
                (1001, "SKU-AZ-01", "cloud", 49.99, "2026-12-01T07:00:00Z"),
                (1002, "SKU-AZ-02", "storage", 19.50, "2026-12-01T08:30:00Z"),
            ],
        }
        with self._connect() as conn:
            for table, rows in seed_batches.items():
                conn.executemany(load_sql(f"source/seed_{table}.sql"), rows)

    def append_incremental_changes(self) -> None:
        """Insert/update delta rows with newer timestamps to simulate CDC/incremental changes."""
        delta_batches: dict[str, list[tuple[object, ...]]] = {
            "orders": [
                (4, 101, 510.00, "completed", "2026-12-02T12:00:00Z"),
                (2, 102, 85.00, "completed", "2026-12-02T12:05:00Z"),
            ],
            "customers": [
                (104, "Dmitry Volkov", "LT", "gold", "2026-12-02T12:10:00Z"),
            ],
            "products": [
                (1003, "SKU-AZ-03", "compute", 99.00, "2026-12-02T12:15:00Z"),
            ],
        }
        with self._connect() as conn:
            for table, rows in delta_batches.items():
                conn.executemany(load_sql(f"source/upsert_{table}.sql"), rows)

    def get_watermark(self, table_name: str, watermark_column: str = "updated_at") -> str:
        """Return last persisted watermark for table, or epoch default if none exists."""
        _validate_source_table(table_name, watermark_column)
        with self._connect() as conn:
            row = conn.execute(
                load_sql("watermark/get_watermark.sql"),
                (table_name,),
            ).fetchone()
        return str(row["last_watermark"]) if row else DEFAULT_EPOCH_WATERMARK

    def upsert_watermark(
        self,
        table_name: str,
        new_watermark: str,
        watermark_column: str = "updated_at",
    ) -> None:
        """Persist new watermark value for table after successful load."""
        _validate_source_table(table_name, watermark_column)
        with self._connect() as conn:
            conn.execute(
                load_sql("watermark/upsert_watermark.sql"),
                (table_name, watermark_column, new_watermark, utc_now_iso()),
            )

    def fetch_incremental_rows(
        self,
        table_name: str,
        last_watermark: str,
        watermark_column: str = "updated_at",
    ) -> pd.DataFrame:
        """Fetch rows strictly newer than last_watermark ordered deterministically."""
        _validate_source_table(table_name, watermark_column)
        with self._connect() as conn:
            return pd.read_sql_query(
                load_sql(f"incremental/fetch_{table_name}_delta.sql"),
                conn,
                params=(last_watermark,),
            )

    def start_log_entry(
        self,
        run_id: str,
        pipeline_name: str,
        table_name: str,
        watermark_before: str,
    ) -> int:
        """Insert a RUNNING entry into etl_pipeline_logs and return its log_id."""
        with self._connect() as conn:
            cursor = conn.execute(
                load_sql("logging/start_log_entry.sql"),
                (run_id, pipeline_name, table_name, watermark_before, utc_now_iso()),
            )
            return int(cursor.lastrowid)

    def finish_log_entry(
        self,
        log_id: int,
        *,
        status: str,
        rows_read: int,
        rows_loaded: int,
        watermark_after: str | None,
        attempt_count: int,
        error_message: str | None = None,
    ) -> None:
        """Update an existing etl_pipeline_logs record with final execution metrics."""
        with self._connect() as conn:
            conn.execute(
                load_sql("logging/finish_log_entry.sql"),
                (
                    status,
                    rows_read,
                    rows_loaded,
                    watermark_after,
                    attempt_count,
                    error_message,
                    utc_now_iso(),
                    log_id,
                ),
            )

    def get_pipeline_logs(self, run_id: str | None = None) -> list[dict[str, object]]:
        """Return log entries ordered by log_id ascending, optionally filtered by run_id."""
        with self._connect() as conn:
            if run_id is not None:
                rows = conn.execute(
                    load_sql("logging/get_logs_by_run.sql"),
                    (run_id,),
                ).fetchall()
            else:
                rows = conn.execute(load_sql("logging/get_all_logs.sql")).fetchall()
        return [dict(row) for row in rows]

    def get_all_watermarks(self) -> list[dict[str, object]]:
        """Return all watermark rows ordered by table_name."""
        with self._connect() as conn:
            rows = conn.execute(load_sql("watermark/get_all_watermarks.sql")).fetchall()
        return [dict(row) for row in rows]
