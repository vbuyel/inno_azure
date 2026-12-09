-- Q2: Customer Lifetime Value (LTV), ranking, and spend quartile across current customers
WITH customer_orders AS (
    SELECT
        customer_id,
        COUNT(*)                                            AS total_orders,
        SUM(CASE WHEN is_completed = 1 THEN 1 ELSE 0 END)   AS completed_orders,
        ROUND(SUM(net_amount), 2)                           AS lifetime_net_spend,
        ROUND(AVG(net_amount), 2)                           AS avg_order_value,
        MAX(order_ts)                                       AS last_order_ts
    FROM dwh.fact_orders
    GROUP BY customer_id
),
joined AS (
    SELECT
        c.customer_id,
        c.full_name,
        c.tier,
        c.country,
        COALESCE(o.total_orders, 0)         AS total_orders,
        COALESCE(o.completed_orders, 0)     AS completed_orders,
        COALESCE(o.lifetime_net_spend, 0.0) AS lifetime_net_spend,
        COALESCE(o.avg_order_value, 0.0)    AS avg_order_value,
        o.last_order_ts
    FROM dwh.dim_customer AS c
    LEFT JOIN customer_orders AS o
        ON c.customer_id = o.customer_id
    WHERE c.is_current = 1
)
SELECT
    customer_id,
    full_name,
    tier,
    country,
    total_orders,
    completed_orders,
    lifetime_net_spend,
    avg_order_value,
    last_order_ts,
    DENSE_RANK() OVER (ORDER BY lifetime_net_spend DESC, customer_id ASC) AS ltv_rank,
    NTILE(4) OVER (ORDER BY lifetime_net_spend ASC, customer_id ASC)      AS spend_quartile
FROM joined
ORDER BY ltv_rank ASC, customer_id ASC;
