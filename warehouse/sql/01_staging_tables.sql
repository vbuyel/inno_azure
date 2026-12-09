-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: Staging Tables (stg)
-- Design: ROUND_ROBIN + HEAP for fastest COPY INTO / PolyBase bulk loads.
-- ============================================================================

IF OBJECT_ID(N'stg.orders', N'U') IS NULL
CREATE TABLE stg.orders (
    order_id          NVARCHAR(64)    NOT NULL,
    customer_id       INT             NOT NULL,
    product_id        INT             NOT NULL,
    amount            DECIMAL(18, 2)  NOT NULL,
    discount_pct      DECIMAL(5, 4)   NULL,
    currency          NVARCHAR(10)    NULL,
    status            NVARCHAR(32)    NOT NULL,
    region            NVARCHAR(32)    NOT NULL,
    promo_code        NVARCHAR(32)    NULL,
    order_ts          DATETIME2(3)    NOT NULL,
    updated_at        DATETIME2(3)    NOT NULL,
    _batch_id         NVARCHAR(64)    NOT NULL,
    _ingested_at      DATETIME2(3)    NOT NULL
)
WITH (
    DISTRIBUTION = ROUND_ROBIN,
    HEAP
);

IF OBJECT_ID(N'stg.customers', N'U') IS NULL
CREATE TABLE stg.customers (
    customer_id       INT             NOT NULL,
    full_name         NVARCHAR(200)   NULL,
    tier              NVARCHAR(32)    NULL,
    city              NVARCHAR(100)   NULL,
    country           NVARCHAR(10)    NULL,
    tag_count         INT             NULL,
    is_vip            BIT             NOT NULL,
    updated_at        DATETIME2(3)    NOT NULL,
    _batch_id         NVARCHAR(64)    NOT NULL,
    _ingested_at      DATETIME2(3)    NOT NULL
)
WITH (
    DISTRIBUTION = ROUND_ROBIN,
    HEAP
);

IF OBJECT_ID(N'stg.products', N'U') IS NULL
CREATE TABLE stg.products (
    product_id        INT             NOT NULL,
    sku               NVARCHAR(64)    NOT NULL,
    category          NVARCHAR(64)    NOT NULL,
    unit_price        DECIMAL(18, 2)  NOT NULL,
    updated_at        DATETIME2(3)    NOT NULL,
    _batch_id         NVARCHAR(64)    NOT NULL,
    _ingested_at      DATETIME2(3)    NOT NULL
)
WITH (
    DISTRIBUTION = ROUND_ROBIN,
    HEAP
);
