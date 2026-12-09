"""Path-safe loader for ordered Synapse T-SQL DDL scripts under `warehouse/sql/`."""

from __future__ import annotations

import functools
from pathlib import Path

DDL_ROOT = Path(__file__).resolve().parent / "sql"


@functools.lru_cache(maxsize=None)
def load_ddl(relative_path: str) -> str:
    """Load and cache a `.sql` DDL file located under `DDL_ROOT`."""
    resolved = (DDL_ROOT / relative_path).resolve()
    if not resolved.is_relative_to(DDL_ROOT) or resolved.suffix != ".sql":
        raise ValueError(
            f"Invalid DDL path {relative_path!r}: must be a .sql file inside {DDL_ROOT}"
        )
    if not resolved.is_file():
        raise FileNotFoundError(f"DDL file not found: {resolved}")
    return resolved.read_text(encoding="utf-8")


def list_ddl_scripts() -> list[str]:
    """Return sorted relative filenames of all top-level warehouse DDL scripts."""
    return sorted(
        path.relative_to(DDL_ROOT).as_posix()
        for path in DDL_ROOT.glob("*.sql")
        if path.is_file()
    )


def list_etl_scripts() -> list[str]:
    """Return sorted relative paths of ETL scripts under `warehouse/sql/etl/`."""
    etl_dir = DDL_ROOT / "etl"
    if not etl_dir.is_dir():
        return []
    return sorted(
        path.relative_to(DDL_ROOT).as_posix()
        for path in etl_dir.glob("*.sql")
        if path.is_file()
    )


def list_analytics_scripts() -> list[str]:
    """Return sorted relative paths of analytical queries under `warehouse/sql/analytics/`."""
    analytics_dir = DDL_ROOT / "analytics"
    if not analytics_dir.is_dir():
        return []
    return sorted(
        path.relative_to(DDL_ROOT).as_posix()
        for path in analytics_dir.glob("*.sql")
        if path.is_file()
    )
