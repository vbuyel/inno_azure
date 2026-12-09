"""Spark UI REST API inspector and physical plan / event-log reporter."""

from __future__ import annotations

import json
from pathlib import Path
import urllib.error
import urllib.request

from pyspark.sql import DataFrame, SparkSession


def _fetch_json(url: str, timeout: float = 5.0) -> object:
    """Fetch and decode JSON from the local Spark UI REST API."""
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def inspect_spark_ui(
    spark: SparkSession,
    sample_df: DataFrame | None = None,
    report_path: Path | None = None,
) -> dict[str, object]:
    """Query live Spark UI REST API (/api/v1) for jobs, stages, SQL, and executor metrics."""
    sc = spark.sparkContext
    ui_url = sc.uiWebUrl
    app_id = sc.applicationId

    if not ui_url:
        raise RuntimeError("Spark UI is not enabled (sparkContext.uiWebUrl is None)")

    base_url = ui_url.rstrip("/")
    apps = _fetch_json(f"{base_url}/api/v1/applications")
    jobs = _fetch_json(f"{base_url}/api/v1/applications/{app_id}/jobs")
    stages = _fetch_json(f"{base_url}/api/v1/applications/{app_id}/stages")
    executors = _fetch_json(f"{base_url}/api/v1/applications/{app_id}/executors")

    sql_executions: list[dict[str, object]] = []
    try:
        sql_payload = _fetch_json(f"{base_url}/api/v1/applications/{app_id}/sql")
        if isinstance(sql_payload, list):
            sql_executions = sql_payload
    except urllib.error.HTTPError:
        sql_executions = []

    succeeded_jobs = sum(1 for j in jobs if str(j.get("status", "")).upper() == "SUCCEEDED")
    failed_jobs = sum(1 for j in jobs if str(j.get("status", "")).upper() == "FAILED")

    total_tasks = sum(int(s.get("numTasks", 0)) for s in stages)
    total_input_bytes = sum(int(s.get("inputBytes", 0)) for s in stages)
    total_shuffle_read_bytes = sum(int(s.get("shuffleReadBytes", 0)) for s in stages)
    total_shuffle_write_bytes = sum(int(s.get("shuffleWriteBytes", 0)) for s in stages)
    total_memory_spilled = sum(int(s.get("memoryBytesSpilled", 0)) for s in stages)
    total_disk_spilled = sum(int(s.get("diskBytesSpilled", 0)) for s in stages)

    event_log_files: list[str] = []
    try:
        if spark.conf.get("spark.eventLog.enabled", "false").lower() == "true":
            raw_dir = spark.conf.get("spark.eventLog.dir", "")
            if raw_dir.startswith("file:"):
                event_dir = Path(raw_dir.replace("file://", "", 1))
                if event_dir.is_dir():
                    event_log_files = sorted(p.name for p in event_dir.iterdir() if p.is_file())
    except Exception:
        event_log_files = []

    physical_plan = ""
    if sample_df is not None:
        physical_plan = sample_df._jdf.queryExecution().executedPlan().toString()

    report: dict[str, object] = {
        "ui_url": ui_url,
        "app_id": app_id,
        "app_name": sc.appName,
        "applications_count": len(apps) if isinstance(apps, list) else 0,
        "jobs_total": len(jobs),
        "jobs_succeeded": succeeded_jobs,
        "jobs_failed": failed_jobs,
        "stages_total": len(stages),
        "total_tasks": total_tasks,
        "total_input_bytes": total_input_bytes,
        "total_shuffle_read_bytes": total_shuffle_read_bytes,
        "total_shuffle_write_bytes": total_shuffle_write_bytes,
        "total_memory_bytes_spilled": total_memory_spilled,
        "total_disk_bytes_spilled": total_disk_spilled,
        "sql_executions_count": len(sql_executions),
        "executors_count": len(executors),
        "event_log_files": event_log_files,
        "sample_physical_plan": physical_plan,
    }

    if report_path is not None:
        report_path = Path(report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report
