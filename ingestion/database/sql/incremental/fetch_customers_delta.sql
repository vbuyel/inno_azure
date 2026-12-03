-- Fetch incremental customers rows newer than watermark; params: (last_watermark).
SELECT * FROM customers WHERE updated_at > ? ORDER BY updated_at ASC, customer_id ASC
