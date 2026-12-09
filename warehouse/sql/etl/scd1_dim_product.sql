-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: SCD Type 1 (dwh.dim_product)
-- Semantics:
--   - New product_id -> INSERT new row with generated IDENTITY product_sk.
--   - Changed attributes (sku, category, unit_price) -> UPDATE in-place,
--     preserving product_sk (no history retained).
--   - Unchanged rows -> skipped (idempotent).
-- ============================================================================

MERGE INTO dwh.dim_product AS tgt
USING (
    SELECT
        product_id,
        sku,
        category,
        unit_price,
        updated_at AS source_updated_at
    FROM (
        SELECT
            product_id,
            LTRIM(RTRIM(sku))            AS sku,
            LOWER(LTRIM(RTRIM(category))) AS category,
            unit_price,
            updated_at,
            ROW_NUMBER() OVER (
                PARTITION BY product_id
                ORDER BY updated_at DESC, _ingested_at DESC
            ) AS rn
        FROM stg.products
    ) AS dedup
    WHERE rn = 1
) AS src
    ON tgt.product_id = src.product_id
WHEN MATCHED AND (
    tgt.sku <> src.sku
    OR tgt.category <> src.category
    OR tgt.unit_price <> src.unit_price
) THEN
    UPDATE SET
        tgt.sku               = src.sku,
        tgt.category          = src.category,
        tgt.unit_price        = src.unit_price,
        tgt.source_updated_at = src.source_updated_at,
        tgt.dwh_loaded_at     = SYSUTCDATETIME()
WHEN NOT MATCHED BY TARGET THEN
    INSERT (
        product_id,
        sku,
        category,
        unit_price,
        source_updated_at,
        dwh_loaded_at
    )
    VALUES (
        src.product_id,
        src.sku,
        src.category,
        src.unit_price,
        src.source_updated_at,
        SYSUTCDATETIME()
    );
