-- Fetch pipeline log entries for a run_id; params: (run_id).
SELECT * FROM etl_pipeline_logs WHERE run_id = ? ORDER BY log_id ASC
