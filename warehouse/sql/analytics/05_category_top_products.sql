-- Q5: Top-3 products per category by net revenue with promo usage rate
WITH product_metrics AS (
    SELECT
        p.category,
        p.product_id,
        p.sku,
        COUNT(*)                                                         AS order_count,
        ROUND(SUM(f.net_amount), 2)                                      AS total_net_revenue,
        ROUND(
            100.0 * SUM(CASE WHEN f.promo_code IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*),
            2
        ) AS promo_usage_pct
    FROM dwh.fact_orders AS f
    INNER JOIN dwh.dim_product AS p
        ON f.product_sk = p.product_sk
    GROUP BY p.category, p.product_id, p.sku
),
ranked AS (
    SELECT
        category,
        product_id,
        sku,
        order_count,
        total_net_revenue,
        promo_usage_pct,
        DENSE_RANK() OVER (
            PARTITION BY category
            ORDER BY total_net_revenue DESC, product_id ASC
        ) AS category_rank
    FROM product_metrics
)
SELECT
    category,
    category_rank,
    product_id,
    sku,
    order_count,
    total_net_revenue,
    promo_usage_pct
FROM ranked
WHERE category_rank <= 3
ORDER BY category ASC, category_rank ASC, product_id ASC;
