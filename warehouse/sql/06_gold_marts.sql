-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: Gold Data Marts (mart)
-- Schema-aligned with PySpark Delta Gold tables in processing/gold/aggregate_gold.py:
--   1. mart.customer_360
--   2. mart.daily_region_revenue
--   3. mart.category_leaderboard
-- ============================================================================

IF OBJECT_ID(N'mart.customer_360', N'U') IS NULL
CREATE TABLE mart.customer_360 (
    customer_id          INT             NOT NULL,
    full_name            NVARCHAR(200)   NOT NULL,
    tier                 NVARCHAR(32)    NOT NULL,
    city                 NVARCHAR(100)   NULL,
    country              NVARCHAR(10)    NOT NULL,
    is_vip               BIT             NOT NULL,
    total_orders         INT             NOT NULL,
    completed_orders     INT             NOT NULL,
    lifetime_net_spend   DECIMAL(18, 2)  NOT NULL,
    avg_order_value      DECIMAL(18, 2)  NOT NULL,
    last_order_ts        DATETIME2(3)    NULL,
    lifetime_spend_rank  INT             NOT NULL,
    spend_quartile       TINYINT         NOT NULL,
    dwh_refreshed_at     DATETIME2(3)    NOT NULL,
    CONSTRAINT PK_mart_customer_360 PRIMARY KEY NONCLUSTERED (customer_id) NOT ENFORCED
)
WITH (
    DISTRIBUTION = HASH(customer_id),
    CLUSTERED COLUMNSTORE INDEX
);

IF OBJECT_ID(N'mart.daily_region_revenue', N'U') IS NULL
CREATE TABLE mart.daily_region_revenue (
    order_date               DATE            NOT NULL,
    region                   NVARCHAR(32)    NOT NULL,
    category                 NVARCHAR(64)    NOT NULL,
    order_count              INT             NOT NULL,
    gross_revenue            DECIMAL(18, 2)  NOT NULL,
    net_revenue              DECIMAL(18, 2)  NOT NULL,
    rolling_3day_net_revenue DECIMAL(18, 2)  NOT NULL,
    dwh_refreshed_at         DATETIME2(3)    NOT NULL,
    CONSTRAINT PK_mart_daily_region_revenue PRIMARY KEY NONCLUSTERED (order_date, region, category) NOT ENFORCED
)
WITH (
    DISTRIBUTION = ROUND_ROBIN,
    CLUSTERED COLUMNSTORE INDEX
);

IF OBJECT_ID(N'mart.category_leaderboard', N'U') IS NULL
CREATE TABLE mart.category_leaderboard (
    category                 NVARCHAR(64)    NOT NULL,
    product_id               INT             NOT NULL,
    sku                      NVARCHAR(64)    NOT NULL,
    order_count              INT             NOT NULL,
    total_revenue            DECIMAL(18, 2)  NOT NULL,
    category_rank            INT             NOT NULL,
    category_revenue_share   DECIMAL(7, 4)   NOT NULL,
    dwh_refreshed_at         DATETIME2(3)    NOT NULL,
    CONSTRAINT PK_mart_category_leaderboard PRIMARY KEY NONCLUSTERED (category, product_id) NOT ENFORCED
)
WITH (
    DISTRIBUTION = REPLICATE,
    CLUSTERED COLUMNSTORE INDEX
);
