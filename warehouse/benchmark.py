"""Execution Plan inspection and Before/After optimization benchmark (SQLite mock).

Follows sql-optimization-patterns:
  1. Verifies exact result-set equality (`results_before == results_after`) BEFORE
     comparing timings.
  2. Records observed `EXPLAIN QUERY PLAN` lines before and after applying indexes
     from `warehouse/sql/08_indexes.sql` + `ANALYZE`.
  3. Explicitly marks all runs as `[MOCK MODE]` (local SQLite row-store B-Tree timings
     illustrate index behavior locally and do not substitute for Synapse CCI / Fabric benchmarks).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sqlite3
import statistics
import time

from warehouse.ddl_loader import list_analytics_scripts, load_ddl
from warehouse.load_test_data import load_test_data
from warehouse.mock_validator import qualify_for_sqlite, transpile_index_statements


@dataclass
class QueryBenchmarkResult:
    """Before/after execution plan, timing, and equivalence metrics for one analytical query."""

    query_name: str
    row_count: int
    results_match: bool
    before_ms: float
    after_ms: float
    speedup: float
    before_plan: list[str]
    after_plan: list[str]
    uses_index_after: bool


def explain_query_plan(conn: sqlite3.Connection, sql: str) -> list[str]:
    """Return formatted `EXPLAIN QUERY PLAN` detail lines for a SQLite query."""
    rows = conn.execute(f"EXPLAIN QUERY PLAN {sql}").fetchall()
    return [str(row[3]) for row in rows]


def _measure_query(
    conn: sqlite3.Connection,
    sql: str,
    iterations: int = 5,
) -> tuple[float, list[tuple[object, ...]]]:
    """Run query `iterations` times and return `(median_ms, rows)`."""
    timings_ms: list[float] = []
    last_rows: list[tuple[object, ...]] = []
    for _ in range(iterations):
        start = time.perf_counter()
        last_rows = conn.execute(sql).fetchall()
        timings_ms.append((time.perf_counter() - start) * 1000.0)
    return round(statistics.median(timings_ms), 3), last_rows


def drop_secondary_indexes(conn: sqlite3.Connection) -> list[str]:
    """Drop all non-auto secondary indexes (`ix_*`) to establish an unindexed baseline."""
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE 'ix_%'"
    ).fetchall()
    dropped = [str(r[0]) for r in rows]
    for name in dropped:
        conn.execute(f"DROP INDEX IF EXISTS {name}")
    conn.commit()
    return dropped


def apply_warehouse_indexes(conn: sqlite3.Connection) -> list[str]:
    """Apply transpiled Synapse secondary/covering indexes (`08_indexes.sql`) + `ANALYZE`."""
    stmts = transpile_index_statements()
    for stmt in stmts:
        conn.execute(stmt)
    conn.execute("ANALYZE")
    conn.commit()
    return stmts


def run_optimization_benchmark(
    db_path: Path | str = Path(".warehouse_benchmark_mock.db"),
    num_orders: int = 25_000,
    num_customers: int = 500,
    num_products: int = 100,
    iterations: int = 5,
    seed: int = 42,
) -> list[QueryBenchmarkResult]:
    """Benchmark all analytical queries BEFORE and AFTER creating indexes + `ANALYZE`."""
    load_test_data(
        db_path=db_path,
        num_orders=num_orders,
        num_customers=num_customers,
        num_products=num_products,
        seed=seed,
        include_indexes=False,
    )

    analytics_scripts = list_analytics_scripts()
    queries = [(name, qualify_for_sqlite(load_ddl(name))) for name in analytics_scripts]

    conn = sqlite3.connect(str(db_path))
    try:
        # Phase 1: Baseline (unindexed)
        drop_secondary_indexes(conn)
        before_data: dict[str, tuple[float, list[tuple[object, ...]], list[str]]] = {}
        for name, sql in queries:
            plan = explain_query_plan(conn, sql)
            median_ms, rows = _measure_query(conn, sql, iterations=iterations)
            before_data[name] = (median_ms, rows, plan)

        # Phase 2: Optimized (indexes from 08_indexes.sql + ANALYZE)
        apply_warehouse_indexes(conn)
        results: list[QueryBenchmarkResult] = []
        for name, sql in queries:
            after_plan = explain_query_plan(conn, sql)
            after_ms, after_rows = _measure_query(conn, sql, iterations=iterations)
            before_ms, before_rows, before_plan = before_data[name]

            results_match = before_rows == after_rows
            if not results_match:
                raise AssertionError(
                    f"Result mismatch after optimization for {name}: "
                    f"before={len(before_rows)} rows, after={len(after_rows)} rows"
                )

            speedup = round(before_ms / after_ms, 2) if after_ms > 0 else 1.0
            uses_index_after = any("INDEX ix_" in line for line in after_plan)
            results.append(
                QueryBenchmarkResult(
                    query_name=name,
                    row_count=len(after_rows),
                    results_match=results_match,
                    before_ms=before_ms,
                    after_ms=after_ms,
                    speedup=speedup,
                    before_plan=before_plan,
                    after_plan=after_plan,
                    uses_index_after=uses_index_after,
                )
            )
        return results
    finally:
        conn.close()


def main() -> None:
    results = run_optimization_benchmark()
    print("[MOCK MODE] SQLite DWH Execution Plan & Before/After Index Benchmark (25,000 orders):")
    print(
        f"{'Query':<44} {'Rows':>5} {'Before(ms)':>11} {'After(ms)':>10} {'Speedup':>8} {'Idx?':>5}"
    )
    print("-" * 89)
    for r in results:
        print(
            f"{r.query_name:<44} {r.row_count:>5} {r.before_ms:>11.3f} "
            f"{r.after_ms:>10.3f} {r.speedup:>7.2f}x {'YES' if r.uses_index_after else 'NO':>5}"
        )
    print("\nObserved Execution Plans (Before -> After):")
    for r in results:
        print(f"\n  [{r.query_name}] (results_match={r.results_match})")
        print("    BEFORE:")
        for line in r.before_plan:
            print(f"      - {line}")
        print("    AFTER:")
        for line in r.after_plan:
            print(f"      - {line}")


if __name__ == "__main__":
    main()
