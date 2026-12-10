"""End-to-end CLI demo for Warehouse tasks (DDL, Load, Star Schema, SCD1, SCD2, Analytics, Plans, Benchmark)."""

from __future__ import annotations

from pathlib import Path
import sqlite3

from warehouse.benchmark import run_optimization_benchmark
from warehouse.load_test_data import load_test_data
from warehouse.mock_validator import validate_synapse_ddl
from warehouse.scd import (
    apply_scd1_dim_product,
    apply_scd2_dim_customer,
    verify_star_schema_integrity,
)


def main() -> None:
    print("=== [MOCK MODE] Azure Synapse Warehouse Local Demo (Tasks 1-9) ===\n")

    # 1. DDL Audit
    audit = validate_synapse_ddl()
    assert audit.is_valid, audit.errors
    print(
        f"1. DDL Audit PASSED: {len(audit.schemas)} schemas, {len(audit.tables)} tables, "
        f"{len(audit.views)} views, {len(audit.statistics)} stats, {len(audit.indexes)} indexes."
    )

    # 2 & 3. Load Test Data & Star Schema Integrity
    db_path = Path(".warehouse_mock.db")
    load_res = load_test_data(db_path=db_path, num_orders=500, num_customers=100, num_products=50)
    conn = sqlite3.connect(db_path)
    try:
        integrity = verify_star_schema_integrity(conn)
        print(f"2-3. Star Schema loaded into {db_path}: {load_res['row_counts']}")
        print(f"     Referential integrity: {integrity}")

        # 4. SCD Type 1 Demo (dim_product)
        scd1 = apply_scd1_dim_product(
            conn,
            [
                {
                    "product_id": 1,
                    "sku": "SKU-0001-V2",
                    "category": "electronics",
                    "unit_price": 299.99,
                    "updated_at": "2026-02-02T10:00:00",
                },
                {
                    "product_id": 999,
                    "sku": "SKU-0999",
                    "category": "sports",
                    "unit_price": 89.50,
                    "updated_at": "2026-02-02T10:00:00",
                },
            ],
        )
        print(f"4. SCD Type 1 (dim_product): {scd1}")

        # 5. SCD Type 2 Demo (dim_customer)
        scd2 = apply_scd2_dim_customer(
            conn,
            [
                {
                    "customer_id": 1,
                    "full_name": "Customer 001",
                    "tier": "platinum",
                    "city": "Berlin",
                    "country": "DE",
                    "tag_count": 3,
                    "is_vip": 1,
                    "updated_at": "2026-02-02T10:00:00",
                },
                {
                    "customer_id": 999,
                    "full_name": "Customer 999",
                    "tier": "silver",
                    "city": "Vilnius",
                    "country": "LT",
                    "tag_count": 1,
                    "is_vip": 0,
                    "updated_at": "2026-02-02T10:00:00",
                },
            ],
        )
        print(f"5. SCD Type 2 (dim_customer): {scd2}")
    finally:
        conn.close()

    # 6-9. Analytical Queries, Indexes, EXPLAIN Plans & Before/After Benchmark
    print("\n6-9. Running Before/After Index Benchmark (25,000 orders)...")
    bench = run_optimization_benchmark(num_orders=25_000, iterations=5)
    for r in bench:
        print(
            f"     - {r.query_name}: rows={r.row_count}, match={r.results_match}, "
            f"before={r.before_ms:.2f}ms -> after={r.after_ms:.2f}ms ({r.speedup:.2f}x), idx={r.uses_index_after}"
        )

    print("\n10. Architectural comparison: see warehouse/ARCHITECTURE_COMPARISON.md")


if __name__ == "__main__":
    main()
