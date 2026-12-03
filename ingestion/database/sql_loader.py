"""Loader for domain-organized `.sql` files under `ingestion/database/sql/`."""

from __future__ import annotations

import functools
from pathlib import Path

SQL_ROOT = Path(__file__).resolve().parent / "sql"


@functools.lru_cache(maxsize=None)
def load_sql(relative_path: str) -> str:
    """Load and cache a `.sql` file located under `SQL_ROOT`."""
    resolved = (SQL_ROOT / relative_path).resolve()
    if not resolved.is_relative_to(SQL_ROOT) or resolved.suffix != ".sql":
        raise ValueError(f"Invalid SQL path {relative_path!r}: must be a .sql file inside {SQL_ROOT}")
    if not resolved.is_file():
        raise FileNotFoundError(f"SQL file not found: {resolved}")
    return resolved.read_text(encoding="utf-8")


def list_schema_scripts() -> list[str]:
    """Return sorted relative paths of schema DDL scripts (e.g., `schema/01_source_tables.sql`)."""
    schema_dir = SQL_ROOT / "schema"
    return sorted(
        path.relative_to(SQL_ROOT).as_posix()
        for path in schema_dir.glob("*.sql")
        if path.is_file()
    )
