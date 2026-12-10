"""Automated Data Quality tests for source and pipeline datasets."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from ingestion.database.sql_store import DEFAULT_EPOCH_WATERMARK, IncrementalSqlStore
from monitoring.data_quality import DataQualityValidator, validate_orders_dataset
from monitoring.notifications import AlertDispatcher, AlertSeverity, MockNotificationChannel

pytestmark = pytest.mark.data_quality


def _load_seed_tables(tmp_path: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    store = IncrementalSqlStore(tmp_path / "dq_seed.db")
    store.initialize_schema()
    store.seed_initial_data()
    orders = store.fetch_incremental_rows("orders", DEFAULT_EPOCH_WATERMARK)
    customers = store.fetch_incremental_rows("customers", DEFAULT_EPOCH_WATERMARK)
    products = store.fetch_incremental_rows("products", DEFAULT_EPOCH_WATERMARK)
    return orders, customers, products


def test_seeded_orders_pass_all_data_quality_rules(tmp_path: Path) -> None:
    orders, customers, products = _load_seed_tables(tmp_path)

    report = validate_orders_dataset(orders, customers_df=customers, products_df=products)

    assert report.passed is True
    assert report.row_count == len(orders)
    assert report.failed_checks == []


def test_dq_detects_nulls_duplicates_invalid_range_and_broken_fk(tmp_path: Path) -> None:
    orders, customers, products = _load_seed_tables(tmp_path)
    channel = MockNotificationChannel(output_file=tmp_path / "dq_alerts.jsonl")
    dispatcher = AlertDispatcher(channels=[channel], min_severity=AlertSeverity.WARNING)

    corrupted = pd.concat([orders, orders.iloc[[0]]], ignore_index=True)
    corrupted.loc[0, "amount"] = -15.0
    corrupted.loc[1, "status"] = "UNKNOWN_STATUS"
    corrupted.loc[2, "customer_id"] = 999999
    corrupted.loc[3, "updated_at"] = None

    report = validate_orders_dataset(
        corrupted,
        customers_df=customers,
        products_df=products,
        dispatcher=dispatcher,
        run_id="dq-test-001",
    )

    assert report.passed is False
    failed_rules = {check.rule_name for check in report.failed_checks}
    assert "unique:order_id" in failed_rules
    assert "range:amount" in failed_rules
    assert "allowed_set:status" in failed_rules
    assert "fk:customer_id->customers.customer_id" in failed_rules
    assert "not_null:updated_at" in failed_rules

    assert len(channel.sent_alerts) == 1
    assert channel.sent_alerts[0].severity == AlertSeverity.ERROR
    assert channel.sent_alerts[0].run_id == "dq-test-001"


def test_dq_detects_missing_columns_and_empty_dataframe() -> None:
    empty_df = pd.DataFrame(columns=["order_id"])

    report = (
        DataQualityValidator(empty_df, dataset_name="empty_orders")
        .expect_required_columns(["order_id", "amount"])
        .expect_row_count_between(min_rows=1)
        .build_report()
    )

    assert report.passed is False
    failed_rules = {check.rule_name for check in report.failed_checks}
    assert failed_rules == {"required_columns", "row_count_between"}
