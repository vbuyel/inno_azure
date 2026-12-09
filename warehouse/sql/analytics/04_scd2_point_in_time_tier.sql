-- Q4: SCD Type 2 Point-in-Time attribution vs Current Tier revenue comparison
SELECT
    c_hist.tier                                              AS tier_at_order_time,
    c_curr.tier                                              AS current_tier,
    COUNT(*)                                                 AS order_count,
    ROUND(SUM(f.net_amount), 2)                              AS net_revenue,
    SUM(CASE WHEN c_hist.tier <> c_curr.tier THEN 1 ELSE 0 END) AS orders_before_upgrade
FROM dwh.fact_orders AS f
INNER JOIN dwh.dim_customer AS c_hist
    ON f.customer_sk = c_hist.customer_sk
INNER JOIN dwh.dim_customer AS c_curr
    ON f.customer_id = c_curr.customer_id
   AND c_curr.is_current = 1
GROUP BY c_hist.tier, c_curr.tier
ORDER BY tier_at_order_time ASC, current_tier ASC;
