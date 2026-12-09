-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: SCD Type 2 (dwh.dim_customer)
-- Semantics:
--   - Tracks historical changes to full_name, tier, city, country, tag_count, is_vip
--     via SHA2_256 row_hash.
--   - Step 1 (Expire): When active row's row_hash differs from staged latest row,
--     set is_current = 0 and effective_to = src.updated_at.
--   - Step 2 (Insert): Insert new active version (is_current = 1,
--     effective_from = src.updated_at, effective_to = '9999-12-31T23:59:59')
--     for both brand-new customers and expired customers.
--   - Unchanged rows (matching row_hash) -> no-op (idempotent).
-- ============================================================================

-- Step 1: Expire currently active records whose tracked attributes changed
UPDATE tgt
SET
    tgt.effective_to  = src.updated_at,
    tgt.is_current    = 0,
    tgt.dwh_loaded_at = SYSUTCDATETIME()
FROM dwh.dim_customer AS tgt
INNER JOIN (
    SELECT
        customer_id,
        updated_at,
        CONVERT(CHAR(64), HASHBYTES('SHA2_256', CONCAT_WS('|',
            COALESCE(full_name, N''),
            COALESCE(tier, N''),
            COALESCE(city, N''),
            COALESCE(country, N''),
            CAST(COALESCE(tag_count, 0) AS NVARCHAR(16)),
            CAST(is_vip AS NVARCHAR(2))
        )), 2) AS row_hash
    FROM (
        SELECT
            customer_id,
            LTRIM(RTRIM(full_name))       AS full_name,
            LOWER(LTRIM(RTRIM(tier)))     AS tier,
            LTRIM(RTRIM(city))            AS city,
            UPPER(LTRIM(RTRIM(country)))  AS country,
            COALESCE(tag_count, 0)        AS tag_count,
            is_vip,
            updated_at,
            ROW_NUMBER() OVER (
                PARTITION BY customer_id
                ORDER BY updated_at DESC, _ingested_at DESC
            ) AS rn
        FROM stg.customers
    ) AS dedup
    WHERE rn = 1
) AS src
    ON tgt.customer_id = src.customer_id
   AND tgt.is_current = 1
   AND tgt.row_hash <> src.row_hash;

-- Step 2: Insert new active versions (brand-new customers + newly expired customers)
INSERT INTO dwh.dim_customer (
    customer_id,
    full_name,
    tier,
    city,
    country,
    tag_count,
    is_vip,
    effective_from,
    effective_to,
    is_current,
    row_hash,
    source_updated_at,
    dwh_loaded_at
)
SELECT
    src.customer_id,
    src.full_name,
    src.tier,
    src.city,
    src.country,
    src.tag_count,
    src.is_vip,
    src.updated_at                                      AS effective_from,
    CAST('9999-12-31T23:59:59.000' AS DATETIME2(3))     AS effective_to,
    1                                                   AS is_current,
    src.row_hash,
    src.updated_at                                      AS source_updated_at,
    SYSUTCDATETIME()                                    AS dwh_loaded_at
FROM (
    SELECT
        customer_id,
        full_name,
        tier,
        city,
        country,
        tag_count,
        is_vip,
        updated_at,
        CONVERT(CHAR(64), HASHBYTES('SHA2_256', CONCAT_WS('|',
            COALESCE(full_name, N''),
            COALESCE(tier, N''),
            COALESCE(city, N''),
            COALESCE(country, N''),
            CAST(COALESCE(tag_count, 0) AS NVARCHAR(16)),
            CAST(is_vip AS NVARCHAR(2))
        )), 2) AS row_hash
    FROM (
        SELECT
            customer_id,
            LTRIM(RTRIM(full_name))       AS full_name,
            LOWER(LTRIM(RTRIM(tier)))     AS tier,
            LTRIM(RTRIM(city))            AS city,
            UPPER(LTRIM(RTRIM(country)))  AS country,
            COALESCE(tag_count, 0)        AS tag_count,
            is_vip,
            updated_at,
            ROW_NUMBER() OVER (
                PARTITION BY customer_id
                ORDER BY updated_at DESC, _ingested_at DESC
            ) AS rn
        FROM stg.customers
    ) AS dedup
    WHERE rn = 1
) AS src
LEFT JOIN dwh.dim_customer AS active_tgt
    ON active_tgt.customer_id = src.customer_id
   AND active_tgt.is_current = 1
WHERE active_tgt.customer_id IS NULL;
