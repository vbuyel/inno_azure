-- Upsert incremental products changes; params: (product_id, sku, category, price, updated_at).
INSERT OR REPLACE INTO products (product_id, sku, category, price, updated_at) VALUES (?, ?, ?, ?, ?)
