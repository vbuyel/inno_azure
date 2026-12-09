-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: Product Dimension (dwh.dim_product)
-- Design: Type 1 conformed dimension; REPLICATE + CLUSTERED COLUMNSTORE INDEX.
-- ============================================================================

IF OBJECT_ID(N'dwh.dim_product', N'U') IS NULL
CREATE TABLE dwh.dim_product (
    product_sk        BIGINT IDENTITY(1, 1) NOT NULL,
    product_id        INT                   NOT NULL,
    sku               NVARCHAR(64)          NOT NULL,
    category          NVARCHAR(64)          NOT NULL,
    unit_price        DECIMAL(18, 2)        NOT NULL,
    source_updated_at DATETIME2(3)          NOT NULL,
    dwh_loaded_at     DATETIME2(3)          NOT NULL,
    CONSTRAINT PK_dim_product PRIMARY KEY NONCLUSTERED (product_sk) NOT ENFORCED
)
WITH (
    DISTRIBUTION = REPLICATE,
    CLUSTERED COLUMNSTORE INDEX
);
