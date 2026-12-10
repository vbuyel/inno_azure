"""Mock ADF Copy Pipeline runner with ForEach, parameters, Watermark Pattern, Retry, and SQL Logging."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
import time
import uuid

import pandas as pd

from ingestion.database.sql_store import IncrementalSqlStore
from ingestion.files.storage_client import (
    ensure_containers,
    get_blob_service_client,
    upload_parquet_dataframe,
)
from monitoring.logging_config import get_logger, log_context
from monitoring.notifications import AlertDispatcher, AlertSeverity

logger = get_logger(__name__)


@dataclass(frozen=True)
class PipelineParameters:
    """Parameters passed into the ADF Copy Pipeline (mirrors Terraform pipeline parameters)."""

    tables: tuple[str, ...] = ("orders", "customers", "products")
    source_container: str = "raw"
    sink_container: str = "bronze"
    watermark_column: str = "updated_at"
    pipeline_name: str = "pl_incremental_copy_to_bronze"
    max_retries: int = 3
    retry_delay_seconds: float = 0.05


@dataclass(frozen=True)
class TableCopyResult:
    """Outcome of copying a single table inside the ForEach activity."""

    table_name: str
    status: str
    rows_read: int
    rows_loaded: int
    watermark_before: str
    watermark_after: str
    attempt_count: int
    sink_blob: str | None = None
    error_message: str | None = None


@dataclass
class PipelineRunResult:
    """Aggregated outcome of a full pipeline run."""

    run_id: str
    pipeline_name: str
    mode: str
    table_results: list[TableCopyResult] = field(default_factory=list)

    @property
    def has_failures(self) -> bool:
        return any(item.status == "FAILED" for item in self.table_results)


SinkUploader = Callable[[str, str, pd.DataFrame], dict[str, object]]


def build_azurite_uploader(connection_string: str | None = None) -> SinkUploader:
    """Create a sink uploader backed by Azurite / Azure Blob Storage."""
    service_client = get_blob_service_client(connection_string=connection_string)
    ensure_containers(service_client)

    def _upload(container_name: str, blob_name: str, df: pd.DataFrame) -> dict[str, object]:
        return upload_parquet_dataframe(service_client, container_name, blob_name, df)

    return _upload


def build_local_parquet_uploader(output_dir: str | Path) -> SinkUploader:
    """Fallback local Parquet sink uploader when Azurite is unavailable."""
    base_dir = Path(output_dir)

    def _upload(container_name: str, blob_name: str, df: pd.DataFrame) -> dict[str, object]:
        target = base_dir / container_name / blob_name
        target.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(target, index=False)
        return {"container": container_name, "blob": blob_name, "path": str(target)}

    return _upload


def _execute_with_retry(
    operation: Callable[[], dict[str, object]],
    max_retries: int,
    retry_delay_seconds: float,
) -> tuple[dict[str, object], int]:
    """Execute operation with bounded retries and exponential backoff."""
    attempts = 0
    last_error: Exception | None = None
    total_allowed = max(1, max_retries)

    while attempts < total_allowed:
        attempts += 1
        try:
            return operation(), attempts
        except Exception as exc:  # noqa: BLE001 - intentional catch for retry policy
            last_error = exc
            if attempts < total_allowed and retry_delay_seconds > 0:
                time.sleep(retry_delay_seconds * (2 ** (attempts - 1)))

    assert last_error is not None
    raise _RetryExhaustedError(attempts=attempts, cause=last_error) from last_error


class _RetryExhaustedError(RuntimeError):
    """Internal error carrying the exact attempt count after all retries failed."""

    def __init__(self, attempts: int, cause: Exception) -> None:
        super().__init__(str(cause))
        self.attempts = attempts
        self.cause = cause


def _copy_single_table(
    store: IncrementalSqlStore,
    params: PipelineParameters,
    run_id: str,
    table_name: str,
    uploader: SinkUploader,
    alert_dispatcher: AlertDispatcher | None = None,
) -> TableCopyResult:
    """Execute incremental copy with watermark pattern, retry, and SQL logging for one table."""
    with log_context(run_id=run_id, pipeline_name=params.pipeline_name, table_name=table_name):
        watermark_before = store.get_watermark(table_name, params.watermark_column)
        log_id = store.start_log_entry(
            run_id=run_id,
            pipeline_name=params.pipeline_name,
            table_name=table_name,
            watermark_before=watermark_before,
        )
        logger.info(
            "Starting incremental copy for table '%s' (watermark=%s)",
            table_name,
            watermark_before,
        )

        try:
            df = store.fetch_incremental_rows(
                table_name=table_name,
                last_watermark=watermark_before,
                watermark_column=params.watermark_column,
            )
            rows_read = len(df)

            if rows_read == 0:
                store.finish_log_entry(
                    log_id,
                    status="SKIPPED",
                    rows_read=0,
                    rows_loaded=0,
                    watermark_after=watermark_before,
                    attempt_count=1,
                )
                logger.info("No new incremental rows for table '%s'; skipping", table_name)
                return TableCopyResult(
                    table_name=table_name,
                    status="SKIPPED",
                    rows_read=0,
                    rows_loaded=0,
                    watermark_before=watermark_before,
                    watermark_after=watermark_before,
                    attempt_count=1,
                )

            blob_name = f"{table_name}/{table_name}_{run_id}.parquet"
            _, attempt_count = _execute_with_retry(
                operation=lambda: uploader(params.sink_container, blob_name, df),
                max_retries=params.max_retries,
                retry_delay_seconds=params.retry_delay_seconds,
            )

            new_watermark = str(df[params.watermark_column].max())
            store.upsert_watermark(
                table_name=table_name,
                new_watermark=new_watermark,
                watermark_column=params.watermark_column,
            )
            store.finish_log_entry(
                log_id,
                status="SUCCESS",
                rows_read=rows_read,
                rows_loaded=rows_read,
                watermark_after=new_watermark,
                attempt_count=attempt_count,
            )
            logger.info(
                "Table '%s' copied successfully (rows=%d, attempts=%d, watermark=%s -> %s)",
                table_name,
                rows_read,
                attempt_count,
                watermark_before,
                new_watermark,
            )
            return TableCopyResult(
                table_name=table_name,
                status="SUCCESS",
                rows_read=rows_read,
                rows_loaded=rows_read,
                watermark_before=watermark_before,
                watermark_after=new_watermark,
                attempt_count=attempt_count,
                sink_blob=blob_name,
            )
        except _RetryExhaustedError as exc:
            rows_read_val = len(df) if "df" in locals() else 0
            store.finish_log_entry(
                log_id,
                status="FAILED",
                rows_read=rows_read_val,
                rows_loaded=0,
                watermark_after=watermark_before,
                attempt_count=exc.attempts,
                error_message=str(exc.cause),
            )
            logger.error(
                "Table '%s' failed after %d attempts: %s",
                table_name,
                exc.attempts,
                exc.cause,
            )
            if alert_dispatcher is not None:
                alert_dispatcher.notify_error(
                    title=f"Pipeline Copy Failed: {params.pipeline_name}.{table_name}",
                    message=f"Exhausted {exc.attempts} retries: {exc.cause}",
                    source=params.pipeline_name,
                    run_id=run_id,
                    severity=AlertSeverity.ERROR,
                    metadata={
                        "table_name": table_name,
                        "attempts": exc.attempts,
                        "watermark_preserved": watermark_before,
                        "rows_read": rows_read_val,
                    },
                )
            return TableCopyResult(
                table_name=table_name,
                status="FAILED",
                rows_read=rows_read_val,
                rows_loaded=0,
                watermark_before=watermark_before,
                watermark_after=watermark_before,
                attempt_count=exc.attempts,
                error_message=str(exc.cause),
            )
        except Exception as exc:  # noqa: BLE001 - ADF ForEach error-handling branch
            store.finish_log_entry(
                log_id,
                status="FAILED",
                rows_read=0,
                rows_loaded=0,
                watermark_after=watermark_before,
                attempt_count=1,
                error_message=str(exc),
            )
            logger.exception("Unexpected error copying table '%s': %s", table_name, exc)
            if alert_dispatcher is not None:
                alert_dispatcher.notify_error(
                    title=f"Pipeline Error: {params.pipeline_name}.{table_name}",
                    message=str(exc),
                    source=params.pipeline_name,
                    run_id=run_id,
                    severity=AlertSeverity.CRITICAL,
                    metadata={
                        "table_name": table_name,
                        "watermark_preserved": watermark_before,
                    },
                )
            return TableCopyResult(
                table_name=table_name,
                status="FAILED",
                rows_read=0,
                rows_loaded=0,
                watermark_before=watermark_before,
                watermark_after=watermark_before,
                attempt_count=1,
                error_message=str(exc),
            )


def run_copy_pipeline(
    store: IncrementalSqlStore,
    params: PipelineParameters,
    uploader: SinkUploader,
    run_id: str | None = None,
    alert_dispatcher: AlertDispatcher | None = None,
) -> PipelineRunResult:
    """Run parameterized ForEach Copy Pipeline across all configured tables."""
    effective_run_id = run_id or uuid.uuid4().hex[:12]
    result = PipelineRunResult(
        run_id=effective_run_id,
        pipeline_name=params.pipeline_name,
        mode="MOCK_ADF",
    )
    with log_context(run_id=effective_run_id, pipeline_name=params.pipeline_name):
        logger.info(
            "Pipeline '%s' started (run_id=%s, tables=%s)",
            params.pipeline_name,
            effective_run_id,
            list(params.tables),
        )
        for table_name in params.tables:
            table_result = _copy_single_table(
                store=store,
                params=params,
                run_id=effective_run_id,
                table_name=table_name,
                uploader=uploader,
                alert_dispatcher=alert_dispatcher,
            )
            result.table_results.append(table_result)
        logger.info(
            "Pipeline '%s' finished (run_id=%s, has_failures=%s)",
            params.pipeline_name,
            effective_run_id,
            result.has_failures,
        )
    return result


def main() -> None:
    """Demonstrate initial load, idempotent rerun, and delta incremental load in mock mode."""
    work_dir = Path(".mock_adf_runtime")
    db_path = work_dir / "adf_mock.db"
    if db_path.exists():
        db_path.unlink()

    store = IncrementalSqlStore(db_path)
    store.initialize_schema()
    store.seed_initial_data()

    params = PipelineParameters(
        tables=("orders", "customers", "products"),
        sink_container="bronze",
        max_retries=3,
        retry_delay_seconds=0.01,
    )
    uploader = build_local_parquet_uploader(work_dir / "adls_mock")

    print("[MOCK MODE] === Run 1: Initial Incremental Load ===")
    run1 = run_copy_pipeline(store, params, uploader, run_id="run001")
    for item in run1.table_results:
        print(
            f"  {item.table_name}: {item.status}, loaded={item.rows_loaded}, wm={item.watermark_before} -> {item.watermark_after}"
        )

    print("[MOCK MODE] === Run 2: Immediate Rerun (No New Data) ===")
    run2 = run_copy_pipeline(store, params, uploader, run_id="run002")
    for item in run2.table_results:
        print(
            f"  {item.table_name}: {item.status}, loaded={item.rows_loaded}, wm={item.watermark_before} -> {item.watermark_after}"
        )

    print("[MOCK MODE] === Inserting New Delta Records in SQL ===")
    store.append_incremental_changes()

    print("[MOCK MODE] === Run 3: Incremental Delta Load ===")
    run3 = run_copy_pipeline(store, params, uploader, run_id="run003")
    for item in run3.table_results:
        print(
            f"  {item.table_name}: {item.status}, loaded={item.rows_loaded}, wm={item.watermark_before} -> {item.watermark_after}"
        )

    print("[MOCK MODE] === Watermarks Table (etl_watermarks) ===")
    for row in store.get_all_watermarks():
        print(f"  {row}")

    print("[MOCK MODE] === Logging Table (etl_pipeline_logs) ===")
    for row in store.get_pipeline_logs():
        print(f"  {row}")


if __name__ == "__main__":
    main()
