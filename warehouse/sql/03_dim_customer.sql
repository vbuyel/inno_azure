-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: Customer Dimension (dwh.dim_customer)
-- Design: SCD Type 2 tracking full_name, tier, city, country, tag_count, is_vip.
--         REPLICATE + CLUSTERED COLUMNSTORE INDEX for fast star-join lookups.
-- ============================================================================

IF OBJECT_ID(N'dwh.dim_customer', N'U') IS NULL
CREATE TABLE dwh.dim_customer (
    customer_sk       BIGINT IDENTITY(1, 1) NOT NULL,
    customer_id       INT                   NOT NULL,
    full_name         NVARCHAR(200)         NOT NULL,
    tier              NVARCHAR(32)          NOT NULL,
    city              NVARCHAR(100)         NULL,
    country           NVARCHAR(10)          NOT NULL,
    tag_count         INT                   NOT NULL,
    is_vip            BIT                   NOT NULL,
    effective_from    DATETIME2(3)          NOT NULL,
    effective_to      DATETIME2(3)          NOT NULL,
    is_current        BIT                   NOT NULL,
    row_hash          CHAR(64)              NOT NULL,
    source_updated_at DATETIME2(3)          NOT NULL,
    dwh_loaded_at     DATETIME2(3)          NOT NULL,
    CONSTRAINT PK_dim_customer PRIMARY KEY NONCLUSTERED (customer_sk) NOT ENFORCED
)
WITH (
    DISTRIBUTION = REPLICATE,
    CLUSTERED COLUMNSTORE INDEX
);
