-- Fetch incremental products rows newer than watermark; params: (last_watermark).
SELECT * FROM products WHERE updated_at > ? ORDER BY updated_at ASC, product_id ASC
