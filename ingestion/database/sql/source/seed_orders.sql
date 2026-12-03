-- Idempotently seed initial orders rows; params: (order_id, customer_id, amount, status, updated_at).
INSERT OR IGNORE INTO orders (order_id, customer_id, amount, status, updated_at) VALUES (?, ?, ?, ?, ?)
