-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: Semantic Views & Optimizer Statistics
-- ============================================================================

CREATE OR ALTER VIEW dwh.vw_dim_customer_current AS
SELECT
    customer_sk,
    customer_id,
    full_name,
    tier,
    city,
    country,
    tag_count,
    is_vip,
    effective_from,
    source_updated_at
FROM dwh.dim_customer
WHERE is_current = 1;

CREATE OR ALTER VIEW mart.vw_orders_enriched AS
SELECT
    f.order_id,
    f.order_date_key,
    d.full_date           AS order_date,
    d.year_num            AS order_year,
    d.month_num           AS order_month,
    f.customer_id,
    c.full_name           AS customer_name,
    c.tier                AS customer_tier,
    c.country             AS customer_country,
    c.is_vip,
    f.product_id,
    p.sku,
    p.category,
    p.unit_price          AS catalog_unit_price,
    f.amount,
    f.discount_pct,
    f.net_amount,
    f.order_value_tier,
    f.status,
    f.is_completed,
    f.region,
    f.promo_code,
    f.order_ts
FROM dwh.fact_orders AS f
INNER JOIN dwh.dim_date AS d
    ON f.order_date_key = d.date_key
INNER JOIN dwh.dim_customer AS c
    ON f.customer_sk = c.customer_sk
INNER JOIN dwh.dim_product AS p
    ON f.product_sk = p.product_sk;

-- Manual statistics on join/filter columns (recommended for Synapse Dedicated SQL Pool)
CREATE STATISTICS stat_fact_orders_customer_sk ON dwh.fact_orders (customer_sk);
CREATE STATISTICS stat_fact_orders_product_sk  ON dwh.fact_orders (product_sk);
CREATE STATISTICS stat_fact_orders_date_key    ON dwh.fact_orders (order_date_key);
CREATE STATISTICS stat_fact_orders_region      ON dwh.fact_orders (region);
CREATE STATISTICS stat_dim_customer_id         ON dwh.dim_customer (customer_id);
CREATE STATISTICS stat_dim_customer_is_current ON dwh.dim_customer (is_current);
CREATE STATISTICS stat_dim_product_category    ON dwh.dim_product (category);
