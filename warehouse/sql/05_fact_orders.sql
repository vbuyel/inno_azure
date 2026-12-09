-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: Orders Fact Table (dwh.fact_orders)
-- Design:
--   - HASH(customer_id) to co-locate customer aggregations & Customer 360.
--   - CLUSTERED COLUMNSTORE INDEX for analytical compression & scan speed.
--   - Monthly RANGE RIGHT partitioning on order_date_key (YYYYMMDD).
--   - Note: Synapse Dedicated SQL Pool does not enforce FOREIGN KEYs;
--     referential integrity to dim_customer/dim_product/dim_date is enforced
--     by the Silver -> DWH ETL pipeline.
-- ============================================================================

IF OBJECT_ID(N'dwh.fact_orders', N'U') IS NULL
CREATE TABLE dwh.fact_orders (
    order_id          NVARCHAR(64)    NOT NULL,
    customer_sk       BIGINT          NOT NULL,
    customer_id       INT             NOT NULL,
    product_sk        BIGINT          NOT NULL,
    product_id        INT             NOT NULL,
    order_date_key    INT             NOT NULL,
    order_ts          DATETIME2(3)    NOT NULL,
    currency          NVARCHAR(10)    NOT NULL,
    status            NVARCHAR(32)    NOT NULL,
    is_completed      BIT             NOT NULL,
    region            NVARCHAR(32)    NOT NULL,
    promo_code        NVARCHAR(32)    NULL,
    amount            DECIMAL(18, 2)  NOT NULL,
    discount_pct      DECIMAL(5, 4)   NOT NULL,
    net_amount        DECIMAL(18, 2)  NOT NULL,
    order_value_tier  NVARCHAR(32)    NOT NULL,
    source_updated_at DATETIME2(3)    NOT NULL,
    dwh_loaded_at     DATETIME2(3)    NOT NULL,
    CONSTRAINT PK_fact_orders PRIMARY KEY NONCLUSTERED (order_id) NOT ENFORCED
)
WITH (
    DISTRIBUTION = HASH(customer_id),
    CLUSTERED COLUMNSTORE INDEX,
    PARTITION (
        order_date_key RANGE RIGHT FOR VALUES (
            20260101, 20260201, 20260301, 20260401,
            20260501, 20260601, 20260701, 20260801,
            20260901, 20261001, 20261101, 20261201
        )
    )
);
