-- Create watermark tracking table (etl_watermarks); no parameters.
CREATE TABLE IF NOT EXISTS etl_watermarks (
    table_name TEXT PRIMARY KEY,
    watermark_column TEXT NOT NULL,
    last_watermark TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
