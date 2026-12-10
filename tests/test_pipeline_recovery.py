"""End-to-end tests verifying pipeline failure handling, alerting, and idempotent recovery."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from ingestion.database.sql_store import IncrementalSqlStore
from monitoring.data_quality import validate_orders_dataset
from monitoring.logging_config import configure_logging
from monitoring.notifications import AlertDispatcher, AlertSeverity, MockNotificationChannel
from orchestration.adf_pipeline_runner import (
    PipelineParameters,
    build_local_parquet_uploader,
    run_copy_pipeline,
)

pytestmark = pytest.mark.recovery


def test_pipeline_recovers_cleanly_after_partial_failure(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "recovery.jsonl"
    alerts_file = tmp_path / "alerts" / "recovery_alerts.jsonl"
    configure_logging(level="INFO", log_file=log_file, environment="mock", enable_console=False)

    alert_channel = MockNotificationChannel(output_file=alerts_file)
    dispatcher = AlertDispatcher(channels=[alert_channel], min_severity=AlertSeverity.ERROR)

    store = IncrementalSqlStore(tmp_path / "recovery.db")
    store.initialize_schema()
    store.seed_initial_data()

    params = PipelineParameters(
        tables=("orders", "customers", "products"),
        sink_container="bronze",
        max_retries=3,
        retry_delay_seconds=0.0,
    )
    base_uploader = build_local_parquet_uploader(tmp_path / "adls")

    # 1. Initial successful load
    run1 = run_copy_pipeline(
        store, params, base_uploader, run_id="rec001", alert_dispatcher=dispatcher
    )
    assert not run1.has_failures
    orders_wm_after_run1 = store.get_watermark("orders")

    # 2. New delta records arrive in SQL
    store.append_incremental_changes()

    # 3. Inject permanent failure on `orders` and 1 transient failure on `customers`
    customers_attempts = {"count": 0}

    def faulty_uploader(container: str, blob_name: str, df: pd.DataFrame) -> dict[str, object]:
        if blob_name.startswith("orders/"):
            raise ConnectionError("Simulated ADLS Gen2 outage for orders")
        if blob_name.startswith("customers/"):
            customers_attempts["count"] += 1
            if customers_attempts["count"] == 1:
                raise TimeoutError("Simulated transient timeout for customers")
        return base_uploader(container, blob_name, df)

    run2 = run_copy_pipeline(
        store, params, faulty_uploader, run_id="rec002", alert_dispatcher=dispatcher
    )
    assert run2.has_failures is True

    by_table_run2 = {item.table_name: item for item in run2.table_results}
    assert by_table_run2["orders"].status == "FAILED"
    assert by_table_run2["orders"].attempt_count == 3
    # Critical invariant: watermark MUST NOT advance on failure
    assert store.get_watermark("orders") == orders_wm_after_run1

    # Transient failure recovered automatically via retry
    assert by_table_run2["customers"].status == "SUCCESS"
    assert by_table_run2["customers"].attempt_count == 2
    assert by_table_run2["products"].status == "SUCCESS"

    # Error notification was dispatched for the failed table
    assert len(alert_channel.sent_alerts) == 1
    assert "orders" in alert_channel.sent_alerts[0].title

    # 4. Outage resolved -> Recovery rerun
    run3 = run_copy_pipeline(
        store, params, base_uploader, run_id="rec003", alert_dispatcher=dispatcher
    )
    assert run3.has_failures is False

    by_table_run3 = {item.table_name: item for item in run3.table_results}
    # `orders` recovers all missed delta rows and advances watermark
    assert by_table_run3["orders"].status == "SUCCESS"
    assert by_table_run3["orders"].rows_loaded > 0
    assert store.get_watermark("orders") > orders_wm_after_run1

    # Already-succeeded tables are skipped idempotently (no duplicates!)
    assert by_table_run3["customers"].status == "SKIPPED"
    assert by_table_run3["products"].status == "SKIPPED"

    # 5. Verify combined Bronze Parquet files for `orders` pass Data Quality with 0 duplicates
    orders_files = sorted((tmp_path / "adls" / "bronze" / "orders").glob("*.parquet"))
    assert len(orders_files) == 2
    combined_orders = pd.concat([pd.read_parquet(f) for f in orders_files], ignore_index=True)
    # Deduplicate by order_id keeping latest updated_at (Silver/Gold contract)
    latest_orders = (
        combined_orders.sort_values("updated_at")
        .drop_duplicates(subset=["order_id"], keep="last")
        .reset_index(drop=True)
    )
    dq_report = validate_orders_dataset(latest_orders)
    assert dq_report.passed is True

    # 6. Verify centralized JSON log captured the full lifecycle
    log_records = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert any(r["level"] == "ERROR" and r.get("table_name") == "orders" for r in log_records)
    assert any(
        r["run_id"] == "rec003" and "copied successfully" in r["message"] for r in log_records
    )
