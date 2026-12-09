-- Q1: Completed revenue, order count, and regional revenue share by region & product category
WITH region_cat AS (
    SELECT
        f.region,
        p.category,
        COUNT(*)                         AS order_count,
        ROUND(SUM(f.amount), 2)          AS gross_revenue,
        ROUND(SUM(f.net_amount), 2)      AS net_revenue,
        ROUND(AVG(f.net_amount), 2)      AS avg_order_value
    FROM dwh.fact_orders AS f
    INNER JOIN dwh.dim_product AS p
        ON f.product_sk = p.product_sk
    WHERE f.status = 'completed'
      AND f.order_date_key BETWEEN 20260101 AND 20260131
    GROUP BY f.region, p.category
)
SELECT
    region,
    category,
    order_count,
    gross_revenue,
    net_revenue,
    avg_order_value,
    ROUND(
        net_revenue * 1.0 / SUM(net_revenue) OVER (PARTITION BY region),
        4
    ) AS region_revenue_share
FROM region_cat
ORDER BY region ASC, net_revenue DESC;
