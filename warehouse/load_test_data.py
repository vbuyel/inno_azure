"""Load synthetic test data into the local SQLite mock of the Synapse Warehouse DDL.

Per AGENTS.md (Mock Implementation Rule), when no active Azure Synapse Dedicated SQL
Pool is available, this loader transpiles `warehouse/sql/*.sql` into SQLite and loads
deterministic test data across all three warehouse layers:
  1. Staging (`stg__orders`, `stg__customers`, `stg__products`)
  2. Star Schema (`dwh__dim_date`, `dwh__dim_customer` SCD2, `dwh__dim_product`, `dwh__fact_orders`)
  3. Gold Marts (`mart__customer_360`, `mart__daily_region_revenue`, `mart__category_leaderboard`)
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
import hashlib
from pathlib import Path
import random
import sqlite3

from warehouse.mock_validator import transpile_synapse_to_sqlite, validate_synapse_ddl

CATEGORIES = ("electronics", "clothing", "home", "books", "sports")
STATUSES = ("completed", "pending", "cancelled", "refunded")
REGIONS = ("eu-west", "eu-north", "us-east", "ap-south")
TIERS = ("bronze", "silver", "gold", "platinum")
COUNTRIES = ("DE", "NL", "PL", "LT", "US")
CITIES = ("Berlin", "Amsterdam", "Warsaw", "Vilnius", "Austin")
PROMO_CODES = (None, "SAVE10", "VIP20", "WINTER5")
NEXT_TIER = {"bronze": "silver", "silver": "gold", "gold": "platinum", "platinum": "platinum"}

DEFAULT_MOCK_DB_PATH = Path(".warehouse_mock.db")
MAX_EFFECTIVE_TO = "9999-12-31T23:59:59"


def _row_hash(*values: object) -> str:
    payload = "|".join("" if v is None else str(v) for v in values)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _order_value_tier(net_amount: float) -> str:
    if net_amount < 50.0:
        return "small"
    if net_amount < 200.0:
        return "medium"
    if net_amount < 400.0:
        return "large"
    return "enterprise"


def load_test_data(
    db_path: Path | str = DEFAULT_MOCK_DB_PATH,
    num_orders: int = 500,
    num_customers: int = 100,
    num_products: int = 50,
    seed: int = 42,
    include_indexes: bool = True,
) -> dict[str, object]:
    """Initialize mock Synapse DDL in SQLite and load synthetic Staging -> DWH -> Mart data."""
    if num_orders <= 0 or num_customers <= 10 or num_products <= 0:
        raise ValueError("num_orders, num_customers (>10), and num_products must be positive")

    audit = validate_synapse_ddl()
    if not audit.is_valid:
        raise ValueError(f"Synapse DDL audit failed: {audit.errors}")

    db_target = str(db_path)
    if db_target != ":memory:":
        Path(db_target).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_target)
    try:
        for stmt in transpile_synapse_to_sqlite(include_indexes=include_indexes):
            conn.execute(stmt)

        # Idempotent reload: clear all tables before inserting deterministic batch
        for table in (
            "mart__category_leaderboard",
            "mart__daily_region_revenue",
            "mart__customer_360",
            "dwh__fact_orders",
            "dwh__dim_product",
            "dwh__dim_customer",
            "dwh__dim_date",
            "stg__orders",
            "stg__customers",
            "stg__products",
        ):
            conn.execute(f"DELETE FROM {table}")

        rng = random.Random(seed)
        base_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
        batch_id = f"batch-mock-{seed}"
        loaded_at = "2026-02-01T00:00:00"
        active_customer_cutoff = max(1, int(num_customers * 0.9))

        # ------------------------------------------------------------------
        # 1. Stage Customers, Products, Orders
        # ------------------------------------------------------------------
        stg_customers_rows: list[tuple[object, ...]] = []
        for cid in range(1, num_customers + 1):
            idx = (cid - 1) % len(COUNTRIES)
            tier = TIERS[(cid - 1) % len(TIERS)]
            tag_count = 1 + int(cid % 4 == 0) + int(cid % 3 == 0)
            is_vip = 1 if cid % 4 == 0 else 0
            stg_customers_rows.append(
                (
                    cid,
                    f"Customer {cid:03d}",
                    tier,
                    CITIES[idx],
                    COUNTRIES[idx],
                    tag_count,
                    is_vip,
                    base_ts.strftime("%Y-%m-%dT%H:%M:%S"),
                    batch_id,
                    loaded_at,
                )
            )
        conn.executemany(
            """
            INSERT INTO stg__customers (
                customer_id, full_name, tier, city, country, tag_count, is_vip,
                updated_at, _batch_id, _ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            stg_customers_rows,
        )

        stg_products_rows: list[tuple[object, ...]] = []
        for pid in range(1, num_products + 1):
            category = CATEGORIES[(pid - 1) % len(CATEGORIES)]
            unit_price = round(rng.uniform(15.0, 450.0), 2)
            stg_products_rows.append(
                (
                    pid,
                    f"SKU-{pid:04d}",
                    category,
                    unit_price,
                    base_ts.strftime("%Y-%m-%dT%H:%M:%S"),
                    batch_id,
                    loaded_at,
                )
            )
        conn.executemany(
            """
            INSERT INTO stg__products (
                product_id, sku, category, unit_price, updated_at, _batch_id, _ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            stg_products_rows,
        )

        stg_orders_rows: list[tuple[object, ...]] = []
        for idx in range(1, num_orders + 1):
            order_dt = base_ts + timedelta(hours=rng.randint(0, 24 * 30))
            updated_dt = order_dt + timedelta(minutes=rng.randint(1, 180))
            customer_id = rng.randint(1, active_customer_cutoff)
            product_id = rng.randint(1, num_products)
            amount = round(rng.uniform(12.0, 650.0), 2)
            discount_pct = None if idx % 5 == 0 else round(rng.choice((0.0, 0.05, 0.1, 0.15)), 2)
            status = rng.choice(STATUSES)
            region = rng.choice(REGIONS)
            currency = "usd" if idx % 7 == 0 else "USD"
            promo_code = rng.choice(PROMO_CODES)

            # Inject deterministic dirty rows (quarantined before fact load)
            if idx % 50 == 0:
                amount = -25.0
            if idx % 13 == 0:
                status = f"  {status.upper()} "
                region = f" {region.upper()}  "

            stg_orders_rows.append(
                (
                    f"ORD-{idx:06d}",
                    customer_id,
                    product_id,
                    amount,
                    discount_pct,
                    currency,
                    status,
                    region,
                    promo_code,
                    order_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                    updated_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                    batch_id,
                    loaded_at,
                )
            )
        conn.executemany(
            """
            INSERT INTO stg__orders (
                order_id, customer_id, product_id, amount, discount_pct, currency,
                status, region, promo_code, order_ts, updated_at, _batch_id, _ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            stg_orders_rows,
        )

        # ------------------------------------------------------------------
        # 2. Load DWH Star Schema (dim_date, dim_customer SCD2, dim_product, fact_orders)
        # ------------------------------------------------------------------
        dim_date_rows: list[tuple[object, ...]] = []
        for day_offset in range(0, 35):
            d = (base_ts + timedelta(days=day_offset)).date()
            date_key = int(d.strftime("%Y%m%d"))
            dim_date_rows.append(
                (
                    date_key,
                    d.isoformat(),
                    d.isoweekday(),
                    d.strftime("%A"),
                    d.day,
                    d.timetuple().tm_yday,
                    d.isocalendar().week,
                    d.month,
                    d.strftime("%B"),
                    (d.month - 1) // 3 + 1,
                    d.year,
                    1 if d.isoweekday() >= 6 else 0,
                )
            )
        conn.executemany(
            """
            INSERT INTO dwh__dim_date (
                date_key, full_date, day_of_week, day_name, day_of_month,
                day_of_year, week_of_year, month_num, month_name, quarter_num, year_num, is_weekend
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            dim_date_rows,
        )

        # SCD Type 2: every 10th customer gets a mid-month tier upgrade on 2026-01-15
        upgrade_ts = "2026-01-15T00:00:00"
        dim_customer_rows: list[tuple[object, ...]] = []
        customer_versions: dict[int, list[tuple[int, str, str]]] = {}
        sk = 1
        for (
            cid,
            full_name,
            tier,
            city,
            country,
            tag_count,
            is_vip,
            upd_at,
            _,
            _,
        ) in stg_customers_rows:
            cid_int = int(cid)
            tier_str = str(tier)
            is_upgraded = cid_int % 10 == 0 and NEXT_TIER[tier_str] != tier_str
            if is_upgraded:
                # Historical version
                dim_customer_rows.append(
                    (
                        sk,
                        cid_int,
                        full_name,
                        tier_str,
                        city,
                        country,
                        tag_count,
                        is_vip,
                        upd_at,
                        upgrade_ts,
                        0,
                        _row_hash(full_name, tier_str, city, country, tag_count, is_vip),
                        upd_at,
                        loaded_at,
                    )
                )
                customer_versions.setdefault(cid_int, []).append((sk, str(upd_at), upgrade_ts))
                sk += 1

                # Current upgraded version
                new_tier = NEXT_TIER[tier_str]
                new_vip = 1 if new_tier in ("gold", "platinum") else int(is_vip)
                new_tags = int(tag_count) + (1 if new_vip and not is_vip else 0)
                dim_customer_rows.append(
                    (
                        sk,
                        cid_int,
                        full_name,
                        new_tier,
                        city,
                        country,
                        new_tags,
                        new_vip,
                        upgrade_ts,
                        MAX_EFFECTIVE_TO,
                        1,
                        _row_hash(full_name, new_tier, city, country, new_tags, new_vip),
                        upgrade_ts,
                        loaded_at,
                    )
                )
                customer_versions[cid_int].append((sk, upgrade_ts, MAX_EFFECTIVE_TO))
                sk += 1
            else:
                dim_customer_rows.append(
                    (
                        sk,
                        cid_int,
                        full_name,
                        tier_str,
                        city,
                        country,
                        tag_count,
                        is_vip,
                        upd_at,
                        MAX_EFFECTIVE_TO,
                        1,
                        _row_hash(full_name, tier_str, city, country, tag_count, is_vip),
                        upd_at,
                        loaded_at,
                    )
                )
                customer_versions.setdefault(cid_int, []).append(
                    (sk, str(upd_at), MAX_EFFECTIVE_TO)
                )
                sk += 1

        conn.executemany(
            """
            INSERT INTO dwh__dim_customer (
                customer_sk, customer_id, full_name, tier, city, country, tag_count, is_vip,
                effective_from, effective_to, is_current, row_hash, source_updated_at, dwh_loaded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            dim_customer_rows,
        )

        product_sk_map: dict[int, int] = {}
        dim_product_rows: list[tuple[object, ...]] = []
        for idx, (pid, sku, category, unit_price, upd_at, _, _) in enumerate(
            stg_products_rows, start=1
        ):
            product_sk_map[int(pid)] = idx
            dim_product_rows.append((idx, pid, sku, category, unit_price, upd_at, loaded_at))

        conn.executemany(
            """
            INSERT INTO dwh__dim_product (
                product_sk, product_id, sku, category, unit_price, source_updated_at, dwh_loaded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            dim_product_rows,
        )

        fact_rows: list[tuple[object, ...]] = []
        quarantined_orders = 0
        for (
            order_id,
            customer_id,
            product_id,
            amount,
            discount_pct,
            currency,
            status,
            region,
            promo_code,
            order_ts,
            updated_at,
            _,
            _,
        ) in stg_orders_rows:
            amount_f = float(amount)
            if amount_f <= 0.0:
                quarantined_orders += 1
                continue

            disc = 0.0 if discount_pct is None else float(discount_pct)
            net_amount = round(amount_f * (1.0 - disc), 2)
            norm_status = str(status).strip().lower()
            norm_region = str(region).strip().lower()
            norm_currency = str(currency).strip().upper() if currency else "USD"
            norm_promo = str(promo_code).strip().upper() if promo_code else None
            order_ts_str = str(order_ts)
            date_key = int(order_ts_str[:10].replace("-", ""))

            # Point-in-time SCD Type 2 surrogate key resolution
            resolved_csk = customer_versions[int(customer_id)][-1][0]
            for cand_sk, eff_from, eff_to in customer_versions[int(customer_id)]:
                if eff_from <= order_ts_str < eff_to:
                    resolved_csk = cand_sk
                    break

            fact_rows.append(
                (
                    order_id,
                    resolved_csk,
                    customer_id,
                    product_sk_map[int(product_id)],
                    product_id,
                    date_key,
                    order_ts_str,
                    norm_currency,
                    norm_status,
                    1 if norm_status == "completed" else 0,
                    norm_region,
                    norm_promo,
                    amount_f,
                    disc,
                    net_amount,
                    _order_value_tier(net_amount),
                    updated_at,
                    loaded_at,
                )
            )

        conn.executemany(
            """
            INSERT INTO dwh__fact_orders (
                order_id, customer_sk, customer_id, product_sk, product_id, order_date_key,
                order_ts, currency, status, is_completed, region, promo_code,
                amount, discount_pct, net_amount, order_value_tier, source_updated_at, dwh_loaded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            fact_rows,
        )

        # ------------------------------------------------------------------
        # 3. Populate Gold Data Marts (mart__customer_360, daily_region_revenue, category_leaderboard)
        # ------------------------------------------------------------------
        conn.execute(
            """
            WITH order_stats AS (
                SELECT
                    customer_id,
                    COUNT(order_id) AS total_orders,
                    SUM(CASE WHEN is_completed = 1 THEN 1 ELSE 0 END) AS completed_orders,
                    ROUND(SUM(net_amount), 2) AS lifetime_net_spend,
                    ROUND(AVG(net_amount), 2) AS avg_order_value,
                    MAX(order_ts) AS last_order_ts
                FROM dwh__fact_orders
                GROUP BY customer_id
            ),
            base AS (
                SELECT
                    c.customer_id,
                    c.full_name,
                    c.tier,
                    c.city,
                    c.country,
                    c.is_vip,
                    COALESCE(s.total_orders, 0) AS total_orders,
                    COALESCE(s.completed_orders, 0) AS completed_orders,
                    COALESCE(s.lifetime_net_spend, 0.0) AS lifetime_net_spend,
                    COALESCE(s.avg_order_value, 0.0) AS avg_order_value,
                    s.last_order_ts
                FROM dwh__vw_dim_customer_current AS c
                LEFT JOIN order_stats AS s
                    ON c.customer_id = s.customer_id
            )
            INSERT INTO mart__customer_360 (
                customer_id, full_name, tier, city, country, is_vip,
                total_orders, completed_orders, lifetime_net_spend, avg_order_value,
                last_order_ts, lifetime_spend_rank, spend_quartile, dwh_refreshed_at
            )
            SELECT
                customer_id,
                full_name,
                tier,
                city,
                country,
                is_vip,
                total_orders,
                completed_orders,
                lifetime_net_spend,
                avg_order_value,
                last_order_ts,
                DENSE_RANK() OVER (ORDER BY lifetime_net_spend DESC, customer_id ASC) AS lifetime_spend_rank,
                NTILE(4) OVER (ORDER BY lifetime_net_spend ASC, customer_id ASC) AS spend_quartile,
                ? AS dwh_refreshed_at
            FROM base
            """,
            (loaded_at,),
        )

        conn.execute(
            """
            WITH daily AS (
                SELECT
                    order_date,
                    region,
                    category,
                    COUNT(order_id) AS order_count,
                    ROUND(SUM(amount), 2) AS gross_revenue,
                    ROUND(SUM(net_amount), 2) AS net_revenue
                FROM mart__vw_orders_enriched
                GROUP BY order_date, region, category
            )
            INSERT INTO mart__daily_region_revenue (
                order_date, region, category, order_count,
                gross_revenue, net_revenue, rolling_3day_net_revenue, dwh_refreshed_at
            )
            SELECT
                order_date,
                region,
                category,
                order_count,
                gross_revenue,
                net_revenue,
                ROUND(
                    SUM(net_revenue) OVER (
                        PARTITION BY region, category
                        ORDER BY order_date
                        ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
                    ),
                    2
                ) AS rolling_3day_net_revenue,
                ? AS dwh_refreshed_at
            FROM daily
            """,
            (loaded_at,),
        )

        conn.execute(
            """
            WITH prod_agg AS (
                SELECT
                    category,
                    product_id,
                    sku,
                    COUNT(order_id) AS order_count,
                    ROUND(SUM(net_amount), 2) AS total_revenue
                FROM mart__vw_orders_enriched
                GROUP BY category, product_id, sku
            )
            INSERT INTO mart__category_leaderboard (
                category, product_id, sku, order_count, total_revenue,
                category_rank, category_revenue_share, dwh_refreshed_at
            )
            SELECT
                category,
                product_id,
                sku,
                order_count,
                total_revenue,
                DENSE_RANK() OVER (
                    PARTITION BY category ORDER BY total_revenue DESC, product_id ASC
                ) AS category_rank,
                ROUND(
                    total_revenue * 1.0 / SUM(total_revenue) OVER (PARTITION BY category),
                    4
                ) AS category_revenue_share,
                ? AS dwh_refreshed_at
            FROM prod_agg
            """,
            (loaded_at,),
        )

        conn.commit()

        row_counts: dict[str, int] = {}
        for logical_name in sorted(audit.tables.keys()):
            sqlite_name = logical_name.replace(".", "__")
            row_counts[logical_name] = conn.execute(
                f"SELECT COUNT(*) FROM {sqlite_name}"
            ).fetchone()[0]

        scd2_historical = conn.execute(
            "SELECT COUNT(*) FROM dwh__dim_customer WHERE is_current = 0"
        ).fetchone()[0]
        top_customers = conn.execute(
            """
            SELECT customer_id, full_name, tier, total_orders, lifetime_net_spend, lifetime_spend_rank
            FROM mart__customer_360
            ORDER BY lifetime_spend_rank ASC
            LIMIT 3
            """
        ).fetchall()

        return {
            "mode": "mock_sqlite",
            "db_path": db_target,
            "quarantined_orders": quarantined_orders,
            "scd2_historical_rows": scd2_historical,
            "row_counts": row_counts,
            "top_customers": top_customers,
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Load synthetic test data into the local SQLite mock of the Synapse Warehouse."
    )
    parser.add_argument(
        "--db-path", default=str(DEFAULT_MOCK_DB_PATH), help="SQLite file path (or :memory:)"
    )
    parser.add_argument("--num-orders", type=int, default=500)
    parser.add_argument("--num-customers", type=int, default=100)
    parser.add_argument("--num-products", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    result = load_test_data(
        db_path=args.db_path,
        num_orders=args.num_orders,
        num_customers=args.num_customers,
        num_products=args.num_products,
        seed=args.seed,
    )
    print(f"[MOCK MODE] Test data loaded into SQLite warehouse mock: {result['db_path']}")
    print(f"  Quarantined dirty orders skipped : {result['quarantined_orders']}")
    print(f"  SCD2 historical customer rows    : {result['scd2_historical_rows']}")
    print("  Table row counts:")
    for table, count in result["row_counts"].items():
        print(f"    - {table:<28} : {count}")
    print("  Top 3 customers (mart.customer_360):")
    for row in result["top_customers"]:
        print(f"    {row}")


if __name__ == "__main__":
    main()
