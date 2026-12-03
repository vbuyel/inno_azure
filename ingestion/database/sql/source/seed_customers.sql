-- Idempotently seed initial customers rows; params: (customer_id, full_name, country, tier, updated_at).
INSERT OR IGNORE INTO customers (customer_id, full_name, country, tier, updated_at) VALUES (?, ?, ?, ?, ?)
