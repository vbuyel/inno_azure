"""Star Schema ETL operations: SCD Type 1 (dim_product) and SCD Type 2 (dim_customer).

Executes the local SQLite mock equivalent of:
  - `warehouse/sql/etl/scd1_dim_product.sql`
  - `warehouse/sql/etl/scd2_dim_customer.sql`
and verifies Star Schema referential integrity across `dim_date`, `dim_customer`,
`dim_product`, and `fact_orders`.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import sqlite3

MAX_EFFECTIVE_TO = "9999-12-31T23:59:59"


def compute_customer_row_hash(
    full_name: str,
    tier: str,
    city: str | None,
    country: str,
    tag_count: int,
    is_vip: int,
) -> str:
    """Deterministic SHA-256 hash of SCD Type 2 tracked customer attributes."""
    payload = "|".join(
        [
            full_name or "",
            tier or "",
            city or "",
            country or "",
            str(tag_count),
            str(is_vip),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class Scd1Metrics:
    """Counts produced by an SCD Type 1 upsert run on `dwh.dim_product`."""

    inserted: int
    updated: int
    unchanged: int


@dataclass
class Scd2Metrics:
    """Counts produced by an SCD Type 2 merge run on `dwh.dim_customer`."""

    inserted_new: int
    expired_and_versioned: int
    unchanged: int


def apply_scd1_dim_product(
    conn: sqlite3.Connection,
    staged_products: list[dict[str, object]],
    loaded_at: str = "2026-02-02T00:00:00",
) -> Scd1Metrics:
    """Apply SCD Type 1 (overwrite in-place, preserve `product_sk`) to `dwh__dim_product`."""
    inserted = 0
    updated = 0
    unchanged = 0

    next_sk = conn.execute(
        "SELECT COALESCE(MAX(product_sk), 0) + 1 FROM dwh__dim_product"
    ).fetchone()[0]

    for row in staged_products:
        pid = int(row["product_id"])
        sku = str(row["sku"]).strip()
        category = str(row["category"]).strip().lower()
        unit_price = round(float(row["unit_price"]), 2)
        src_updated = str(row["updated_at"])

        existing = conn.execute(
            "SELECT product_sk, sku, category, unit_price FROM dwh__dim_product WHERE product_id = ?",
            (pid,),
        ).fetchone()

        if existing is None:
            conn.execute(
                """
                INSERT INTO dwh__dim_product (
                    product_sk, product_id, sku, category, unit_price,
                    source_updated_at, dwh_loaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (next_sk, pid, sku, category, unit_price, src_updated, loaded_at),
            )
            next_sk += 1
            inserted += 1
        elif (existing[1], existing[2], round(float(existing[3]), 2)) != (
            sku,
            category,
            unit_price,
        ):
            conn.execute(
                """
                UPDATE dwh__dim_product
                SET sku = ?, category = ?, unit_price = ?,
                    source_updated_at = ?, dwh_loaded_at = ?
                WHERE product_sk = ?
                """,
                (sku, category, unit_price, src_updated, loaded_at, existing[0]),
            )
            updated += 1
        else:
            unchanged += 1

    conn.commit()
    return Scd1Metrics(inserted=inserted, updated=updated, unchanged=unchanged)


def apply_scd2_dim_customer(
    conn: sqlite3.Connection,
    staged_customers: list[dict[str, object]],
    loaded_at: str = "2026-02-02T00:00:00",
) -> Scd2Metrics:
    """Apply SCD Type 2 (expire old active row + insert new version) to `dwh__dim_customer`."""
    inserted_new = 0
    expired_and_versioned = 0
    unchanged = 0

    next_sk = conn.execute(
        "SELECT COALESCE(MAX(customer_sk), 0) + 1 FROM dwh__dim_customer"
    ).fetchone()[0]

    for row in staged_customers:
        cid = int(row["customer_id"])
        full_name = str(row["full_name"]).strip()
        tier = str(row["tier"]).strip().lower()
        city = str(row["city"]).strip() if row.get("city") is not None else None
        country = str(row["country"]).strip().upper()
        tag_count = int(row.get("tag_count", 0))
        is_vip = int(bool(row.get("is_vip", 0)))
        effective_ts = str(row["updated_at"])
        new_hash = compute_customer_row_hash(full_name, tier, city, country, tag_count, is_vip)

        active = conn.execute(
            """
            SELECT customer_sk, row_hash
            FROM dwh__dim_customer
            WHERE customer_id = ? AND is_current = 1
            """,
            (cid,),
        ).fetchone()

        if active is None:
            conn.execute(
                """
                INSERT INTO dwh__dim_customer (
                    customer_sk, customer_id, full_name, tier, city, country,
                    tag_count, is_vip, effective_from, effective_to, is_current,
                    row_hash, source_updated_at, dwh_loaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    next_sk,
                    cid,
                    full_name,
                    tier,
                    city,
                    country,
                    tag_count,
                    is_vip,
                    effective_ts,
                    MAX_EFFECTIVE_TO,
                    new_hash,
                    effective_ts,
                    loaded_at,
                ),
            )
            next_sk += 1
            inserted_new += 1
        elif active[1] == new_hash:
            unchanged += 1
        else:
            # 1. Expire currently active row
            conn.execute(
                """
                UPDATE dwh__dim_customer
                SET effective_to = ?, is_current = 0, dwh_loaded_at = ?
                WHERE customer_sk = ?
                """,
                (effective_ts, loaded_at, active[0]),
            )
            # 2. Insert new active version
            conn.execute(
                """
                INSERT INTO dwh__dim_customer (
                    customer_sk, customer_id, full_name, tier, city, country,
                    tag_count, is_vip, effective_from, effective_to, is_current,
                    row_hash, source_updated_at, dwh_loaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    next_sk,
                    cid,
                    full_name,
                    tier,
                    city,
                    country,
                    tag_count,
                    is_vip,
                    effective_ts,
                    MAX_EFFECTIVE_TO,
                    new_hash,
                    effective_ts,
                    loaded_at,
                ),
            )
            next_sk += 1
            expired_and_versioned += 1

    conn.commit()
    return Scd2Metrics(
        inserted_new=inserted_new,
        expired_and_versioned=expired_and_versioned,
        unchanged=unchanged,
    )


def verify_star_schema_integrity(conn: sqlite3.Connection) -> dict[str, int]:
    """Check Star Schema invariants: 0 orphan fact FKs and at most 1 current SCD2 row per customer."""
    orphan_customers = conn.execute(
        """
        SELECT COUNT(*)
        FROM dwh__fact_orders AS f
        LEFT JOIN dwh__dim_customer AS c ON f.customer_sk = c.customer_sk
        WHERE c.customer_sk IS NULL
        """
    ).fetchone()[0]
    orphan_products = conn.execute(
        """
        SELECT COUNT(*)
        FROM dwh__fact_orders AS f
        LEFT JOIN dwh__dim_product AS p ON f.product_sk = p.product_sk
        WHERE p.product_sk IS NULL
        """
    ).fetchone()[0]
    orphan_dates = conn.execute(
        """
        SELECT COUNT(*)
        FROM dwh__fact_orders AS f
        LEFT JOIN dwh__dim_date AS d ON f.order_date_key = d.date_key
        WHERE d.date_key IS NULL
        """
    ).fetchone()[0]
    duplicate_current_customers = conn.execute(
        """
        SELECT COUNT(*)
        FROM (
            SELECT customer_id
            FROM dwh__dim_customer
            WHERE is_current = 1
            GROUP BY customer_id
            HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]
    return {
        "orphan_customer_sk": orphan_customers,
        "orphan_product_sk": orphan_products,
        "orphan_date_key": orphan_dates,
        "duplicate_current_customers": duplicate_current_customers,
    }
