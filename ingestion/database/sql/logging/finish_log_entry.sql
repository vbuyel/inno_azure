-- Update pipeline log entry with final metrics; params: (status, rows_read, rows_loaded, watermark_after, attempt_count, error_message, finished_at, log_id).
UPDATE etl_pipeline_logs
SET status = ?,
    rows_read = ?,
    rows_loaded = ?,
    watermark_after = ?,
    attempt_count = ?,
    error_message = ?,
    finished_at = ?
WHERE log_id = ?
