-- ============================================================================
-- Azure Synapse Dedicated SQL Pool & Local Mock: Secondary / Covering Indexes
-- Notes:
--   - In Synapse Dedicated SQL Pool, CCI handles large analytical scans;
--     NONCLUSTERED indexes accelerate selective point lookups & range filters.
--   - In the local SQLite row-store mock, these transpile to composite B-Tree
--     covering indexes to eliminate full table scans and temp B-Tree sorts.
-- ============================================================================

CREATE NONCLUSTERED INDEX ix_fact_orders_status_date_region
    ON dwh.fact_orders (status, order_date_key, region, product_sk, net_amount, amount);

CREATE NONCLUSTERED INDEX ix_fact_orders_customer_sk_net
    ON dwh.fact_orders (customer_sk, is_completed, net_amount, order_ts);

CREATE NONCLUSTERED INDEX ix_fact_orders_customer_id_net
    ON dwh.fact_orders (customer_id, customer_sk, is_completed, net_amount, order_ts);

CREATE NONCLUSTERED INDEX ix_fact_orders_product_sk_net
    ON dwh.fact_orders (product_sk, net_amount, promo_code);

CREATE NONCLUSTERED INDEX ix_dim_customer_current_lookup
    ON dwh.dim_customer (is_current, customer_id, tier, full_name, country);

CREATE NONCLUSTERED INDEX ix_dim_product_category_sku
    ON dwh.dim_product (category, product_sk, product_id, sku);
