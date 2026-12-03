-- Idempotently seed initial products rows; params: (product_id, sku, category, price, updated_at).
INSERT OR IGNORE INTO products (product_id, sku, category, price, updated_at) VALUES (?, ?, ?, ?, ?)
