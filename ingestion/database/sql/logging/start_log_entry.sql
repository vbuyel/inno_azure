-- Insert a RUNNING pipeline log entry; params: (run_id, pipeline_name, table_name, watermark_before, started_at).
INSERT INTO etl_pipeline_logs (
    run_id, pipeline_name, table_name, status,
    watermark_before, started_at
)
VALUES (?, ?, ?, 'RUNNING', ?, ?)
