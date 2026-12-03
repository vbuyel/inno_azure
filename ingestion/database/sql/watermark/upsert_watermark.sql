-- Insert or update watermark for a table; params: (table_name, watermark_column, last_watermark, updated_at).
INSERT INTO etl_watermarks (table_name, watermark_column, last_watermark, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(table_name) DO UPDATE SET
    watermark_column = excluded.watermark_column,
    last_watermark = excluded.last_watermark,
    updated_at = excluded.updated_at
