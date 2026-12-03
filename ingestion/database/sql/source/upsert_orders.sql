-- Upsert incremental orders changes; params: (order_id, customer_id, amount, status, updated_at).
INSERT OR REPLACE INTO orders (order_id, customer_id, amount, status, updated_at) VALUES (?, ?, ?, ?, ?)
