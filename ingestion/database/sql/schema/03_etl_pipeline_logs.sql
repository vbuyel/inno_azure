-- Create pipeline execution logging table (etl_pipeline_logs); no parameters.
CREATE TABLE IF NOT EXISTS etl_pipeline_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    pipeline_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    status TEXT NOT NULL,
    rows_read INTEGER NOT NULL DEFAULT 0,
    rows_loaded INTEGER NOT NULL DEFAULT 0,
    watermark_before TEXT,
    watermark_after TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 1,
    error_message TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
