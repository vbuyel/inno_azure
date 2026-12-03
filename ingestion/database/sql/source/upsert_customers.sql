-- Upsert incremental customers changes; params: (customer_id, full_name, country, tier, updated_at).
INSERT OR REPLACE INTO customers (customer_id, full_name, country, tier, updated_at) VALUES (?, ?, ?, ?, ?)
