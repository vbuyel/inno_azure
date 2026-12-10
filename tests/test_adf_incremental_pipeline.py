"""Tests for ADF Terraform mock, SQL incremental load, watermark pattern, retry, error handling, and reruns."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import subprocess
import time

from azure.storage.blob import BlobServiceClient
import pandas as pd
import pytest

from ingestion.database.sql_store import DEFAULT_EPOCH_WATERMARK, IncrementalSqlStore
from ingestion.files.storage_client import (
    DEFAULT_AZURITE_CONNECTION_STRING,
    ensure_containers,
    list_blobs,
    read_parquet_blob,
)
from orchestration.adf_pipeline_runner import (
    PipelineParameters,
    build_azurite_uploader,
    build_local_parquet_uploader,
    run_copy_pipeline,
)


def _is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


@pytest.fixture(scope="module")
def azurite_client(tmp_path_factory: pytest.TempPathFactory) -> BlobServiceClient:
    """Start a local Azurite blob service if not already listening on 127.0.0.1:10000."""
    proc: subprocess.Popen[str] | None = None
    if not _is_port_open("127.0.0.1", 10000):
        azurite_dir = tmp_path_factory.mktemp("azurite_adf")
        proc = subprocess.Popen(
            [
                "azurite-blob",
                "--silent",
                "--location",
                str(azurite_dir),
                "--blobHost",
                "127.0.0.1",
                "--blobPort",
                "10000",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        for _ in range(30):
            if _is_port_open("127.0.0.1", 10000):
                break
            time.sleep(0.2)

    client = BlobServiceClient.from_connection_string(DEFAULT_AZURITE_CONNECTION_STRING)
    ensure_containers(client)
    yield client

    if proc is not None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_terraform_mock_adf_outputs() -> None:
    """Verify mock Terraform state exposes ADF, Linked Service, Datasets, and Copy Pipeline."""
    result = subprocess.run(
        ["terraform", "-chdir=infrastructure/environments/mock", "output", "-json"],
        capture_output=True,
        text=True,
        check=True,
    )
    outputs = json.loads(result.stdout)

    assert outputs["data_factory"]["value"]["name"] == "adf-inno-mock"
    assert outputs["adf_linked_service_storage"]["value"]["name"] == "ls_adls_inno"
    assert outputs["adf_linked_service_storage"]["value"]["use_managed_identity"] is True

    pipeline = outputs["adf_copy_pipeline"]["value"]
    assert pipeline["name"] == "pl_incremental_copy_to_bronze"
    assert pipeline["parameters"]["tables"] == ["orders", "customers", "products"]
    assert pipeline["parameters"]["max_retries"] == 3
    assert pipeline["activities"]["foreach"]["name"] == "ForEachTables"
    assert pipeline["activities"]["foreach"]["error_handling"]["on_failure"] == "LogCopyFailure"


def test_incremental_load_watermark_and_rerun_azurite(
    tmp_path: Path,
    azurite_client: BlobServiceClient,
) -> None:
    """Verify ForEach initial load, idempotent rerun, and delta incremental rerun against Azurite."""
    store = IncrementalSqlStore(tmp_path / "etl.db")
    store.initialize_schema()
    store.seed_initial_data()

    params = PipelineParameters(
        tables=("orders", "customers", "products"),
        sink_container="bronze",
        max_retries=3,
        retry_delay_seconds=0.0,
    )
    uploader = build_azurite_uploader(DEFAULT_AZURITE_CONNECTION_STRING)

    # Run 1: Initial load
    run1 = run_copy_pipeline(store, params, uploader, run_id="test_run_1")
    assert not run1.has_failures
    loaded_by_table = {r.table_name: r.rows_loaded for r in run1.table_results}
    assert loaded_by_table == {"orders": 3, "customers": 3, "products": 2}

    bronze_blobs = list_blobs(azurite_client, "bronze")
    assert "orders/orders_test_run_1.parquet" in bronze_blobs
    assert "customers/customers_test_run_1.parquet" in bronze_blobs
    assert "products/products_test_run_1.parquet" in bronze_blobs

    orders_df = read_parquet_blob(azurite_client, "bronze", "orders/orders_test_run_1.parquet")
    assert len(orders_df) == 3

    # Run 2: Immediate rerun with no new SQL rows -> idempotent SKIPPED
    run2 = run_copy_pipeline(store, params, uploader, run_id="test_run_2")
    assert all(r.status == "SKIPPED" and r.rows_loaded == 0 for r in run2.table_results)
    bronze_blobs_after_rerun = list_blobs(azurite_client, "bronze")
    assert not any("test_run_2" in b for b in bronze_blobs_after_rerun)

    # Insert delta rows -> Run 3 loads only delta
    store.append_incremental_changes()
    run3 = run_copy_pipeline(store, params, uploader, run_id="test_run_3")
    assert not run3.has_failures
    delta_loaded = {r.table_name: r.rows_loaded for r in run3.table_results}
    assert delta_loaded == {"orders": 2, "customers": 1, "products": 1}

    delta_orders_df = read_parquet_blob(
        azurite_client, "bronze", "orders/orders_test_run_3.parquet"
    )
    assert set(delta_orders_df["order_id"].tolist()) == {2, 4}

    watermarks = {w["table_name"]: w["last_watermark"] for w in store.get_all_watermarks()}
    assert watermarks["orders"] == "2026-12-02T12:05:00Z"
    assert watermarks["customers"] == "2026-12-02T12:10:00Z"
    assert watermarks["products"] == "2026-12-02T12:15:00Z"

    logs = store.get_pipeline_logs()
    assert len(logs) == 9
    assert [entry["status"] for entry in logs] == [
        "SUCCESS",
        "SUCCESS",
        "SUCCESS",
        "SKIPPED",
        "SKIPPED",
        "SKIPPED",
        "SUCCESS",
        "SUCCESS",
        "SUCCESS",
    ]


def test_retry_succeeds_after_transient_failures(tmp_path: Path) -> None:
    """Verify Copy activity retries transient failures and succeeds within max_retries."""
    store = IncrementalSqlStore(tmp_path / "retry.db")
    store.initialize_schema()
    store.seed_initial_data()

    local_uploader = build_local_parquet_uploader(tmp_path / "sink")
    attempts_seen: dict[str, int] = {}

    def flaky_uploader(container: str, blob: str, df: pd.DataFrame) -> dict[str, object]:
        table = blob.split("/")[0]
        attempts_seen[table] = attempts_seen.get(table, 0) + 1
        if table == "orders" and attempts_seen[table] < 3:
            raise ConnectionError("Simulated transient ADLS timeout")
        return local_uploader(container, blob, df)

    params = PipelineParameters(
        tables=("orders",),
        max_retries=3,
        retry_delay_seconds=0.0,
    )
    run = run_copy_pipeline(store, params, flaky_uploader, run_id="retry_run")

    assert not run.has_failures
    result = run.table_results[0]
    assert result.status == "SUCCESS"
    assert result.attempt_count == 3
    assert result.rows_loaded == 3

    logs = store.get_pipeline_logs(run_id="retry_run")
    assert len(logs) == 1
    assert logs[0]["attempt_count"] == 3
    assert logs[0]["status"] == "SUCCESS"


def test_error_handling_logs_failure_and_recovers_on_rerun(tmp_path: Path) -> None:
    """Verify persistent failure logs FAILED, keeps watermark unchanged, and recovers on rerun."""
    store = IncrementalSqlStore(tmp_path / "error.db")
    store.initialize_schema()
    store.seed_initial_data()

    local_uploader = build_local_parquet_uploader(tmp_path / "sink")

    def failing_customers_uploader(
        container: str, blob: str, df: pd.DataFrame
    ) -> dict[str, object]:
        if blob.startswith("customers/"):
            raise RuntimeError("Simulated 503 Service Unavailable")
        return local_uploader(container, blob, df)

    params = PipelineParameters(
        tables=("orders", "customers", "products"),
        max_retries=2,
        retry_delay_seconds=0.0,
    )
    failed_run = run_copy_pipeline(store, params, failing_customers_uploader, run_id="fail_run")

    assert failed_run.has_failures
    statuses = {r.table_name: r.status for r in failed_run.table_results}
    assert statuses == {"orders": "SUCCESS", "customers": "FAILED", "products": "SUCCESS"}

    # Failed table watermark remains at epoch default
    assert store.get_watermark("customers") == DEFAULT_EPOCH_WATERMARK

    failed_logs = [
        log
        for log in store.get_pipeline_logs(run_id="fail_run")
        if log["table_name"] == "customers"
    ]
    assert len(failed_logs) == 1
    assert failed_logs[0]["status"] == "FAILED"
    assert failed_logs[0]["attempt_count"] == 2
    assert "503 Service Unavailable" in str(failed_logs[0]["error_message"])

    # Rerun after storage recovers: orders & products are SKIPPED, customers recovers & loads 3 rows
    recovery_run = run_copy_pipeline(store, params, local_uploader, run_id="recover_run")
    assert not recovery_run.has_failures
    recovery_summary = {r.table_name: (r.status, r.rows_loaded) for r in recovery_run.table_results}
    assert recovery_summary == {
        "orders": ("SKIPPED", 0),
        "customers": ("SUCCESS", 3),
        "products": ("SKIPPED", 0),
    }
