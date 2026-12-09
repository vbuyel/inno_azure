-- Q3: Daily regional net revenue with 3-day rolling sum and Day-over-Day growth
WITH daily_region AS (
    SELECT
        d.full_date                      AS order_date,
        f.region,
        COUNT(*)                         AS order_count,
        ROUND(SUM(f.net_amount), 2)      AS net_revenue
    FROM dwh.fact_orders AS f
    INNER JOIN dwh.dim_date AS d
        ON f.order_date_key = d.date_key
    WHERE f.status = 'completed'
    GROUP BY d.full_date, f.region
)
SELECT
    region,
    order_date,
    order_count,
    net_revenue,
    ROUND(
        SUM(net_revenue) OVER (
            PARTITION BY region
            ORDER BY order_date
            ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
        ),
        2
    ) AS rolling_3day_net_revenue,
    ROUND(
        net_revenue - LAG(net_revenue, 1) OVER (
            PARTITION BY region
            ORDER BY order_date
        ),
        2
    ) AS dod_net_revenue_delta
FROM daily_region
ORDER BY region ASC, order_date ASC;
