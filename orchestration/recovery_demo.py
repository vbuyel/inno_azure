"""CLI demo verifying pipeline failure injection, error notification, and clean recovery (Mock Mode)."""

from __future__ import annotations

from pathlib import Path
import shutil

import pandas as pd

from ingestion.database.sql_store import IncrementalSqlStore
from monitoring.data_quality import validate_orders_dataset
from monitoring.logging_config import configure_logging
from monitoring.notifications import AlertDispatcher, AlertSeverity, MockNotificationChannel
from orchestration.adf_pipeline_runner import (
    PipelineParameters,
    build_local_parquet_uploader,
    run_copy_pipeline,
)


def main() -> None:
    work_dir = Path(".mock_adf_runtime/recovery_demo")
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    log_file = work_dir / "platform.jsonl"
    alerts_file = work_dir / "alerts.jsonl"
    configure_logging(level="INFO", log_file=log_file, environment="mock", enable_console=False)

    alert_channel = MockNotificationChannel(output_file=alerts_file)
    dispatcher = AlertDispatcher(channels=[alert_channel], min_severity=AlertSeverity.ERROR)

    store = IncrementalSqlStore(work_dir / "recovery.db")
    store.initialize_schema()
    store.seed_initial_data()

    params = PipelineParameters(
        tables=("orders", "customers", "products"),
        sink_container="bronze",
        max_retries=3,
        retry_delay_seconds=0.01,
    )
    healthy_uploader = build_local_parquet_uploader(work_dir / "adls")

    print("[MOCK MODE] === Step 1: Initial Healthy Pipeline Run ===")
    run1 = run_copy_pipeline(
        store, params, healthy_uploader, run_id="demo_run1", alert_dispatcher=dispatcher
    )
    for item in run1.table_results:
        print(
            f"  {item.table_name}: {item.status} (rows={item.rows_loaded}, wm={item.watermark_after})"
        )

    print("\n[MOCK MODE] === Step 2: Append Delta & Inject Outage on 'orders' ===")
    store.append_incremental_changes()

    def failing_orders_uploader(
        container: str, blob_name: str, df: pd.DataFrame
    ) -> dict[str, object]:
        if blob_name.startswith("orders/"):
            raise ConnectionError("Simulated ADLS Gen2 503 outage for orders")
        return healthy_uploader(container, blob_name, df)

    run2 = run_copy_pipeline(
        store, params, failing_orders_uploader, run_id="demo_run2", alert_dispatcher=dispatcher
    )
    for item in run2.table_results:
        print(
            f"  {item.table_name}: {item.status} "
            f"(attempts={item.attempt_count}, wm={item.watermark_before} -> {item.watermark_after})"
        )
    print(f"  Dispatched error notifications: {len(alert_channel.sent_alerts)}")

    print("\n[MOCK MODE] === Step 3: Resolve Outage & Run Recovery Pipeline ===")
    run3 = run_copy_pipeline(
        store, params, healthy_uploader, run_id="demo_run3", alert_dispatcher=dispatcher
    )
    for item in run3.table_results:
        print(
            f"  {item.table_name}: {item.status} "
            f"(rows={item.rows_loaded}, wm={item.watermark_before} -> {item.watermark_after})"
        )

    orders_files = sorted((work_dir / "adls" / "bronze" / "orders").glob("*.parquet"))
    combined_orders = pd.concat([pd.read_parquet(f) for f in orders_files], ignore_index=True)
    latest_orders = (
        combined_orders.sort_values("updated_at")
        .drop_duplicates(subset=["order_id"], keep="last")
        .reset_index(drop=True)
    )
    dq_report = validate_orders_dataset(latest_orders)
    print(
        f"\n[MOCK MODE] === Step 4: Post-Recovery Data Quality Gate ===\n"
        f"  dataset={dq_report.dataset_name}, rows={dq_report.row_count}, "
        f"passed={dq_report.passed} ({len(dq_report.checks)} checks)"
    )
    print(f"  Centralized JSON log: {log_file}")
    print(f"  Dispatched alerts log: {alerts_file}")


if __name__ == "__main__":
    main()
