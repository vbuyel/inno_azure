-- Fetch incremental orders rows newer than watermark; params: (last_watermark).
SELECT * FROM orders WHERE updated_at > ? ORDER BY updated_at ASC, order_id ASC
