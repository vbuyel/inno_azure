"""Tests for Cost Budget evaluation and consumption threshold alerts."""

from __future__ import annotations

from pathlib import Path

from monitoring.cost_monitor import (
    CostBudgetConfig,
    ResourceUsageItem,
    evaluate_cost_consumption,
    get_mock_consumption,
)
from monitoring.notifications import AlertDispatcher, AlertSeverity, MockNotificationChannel


def test_cost_consumption_under_budget_returns_ok() -> None:
    budget = CostBudgetConfig(budget_name="budget-dev", environment="dev", monthly_limit_usd=100.0)
    items = [ResourceUsageItem("st-dev", "ADLS Gen2", 15.0)]
    channel = MockNotificationChannel(output_file=None)
    dispatcher = AlertDispatcher(channels=[channel], min_severity=AlertSeverity.WARNING)

    report = evaluate_cost_consumption(
        budget,
        items,
        day_of_month=15,
        days_in_month=30,
        dispatcher=dispatcher,
    )

    assert report.status == "OK"
    assert report.actual_spend_usd == 15.0
    assert report.forecasted_spend_usd == 30.0
    assert report.triggered_thresholds == []
    assert channel.sent_alerts == []


def test_cost_consumption_triggers_warning_critical_and_forecast_alerts(tmp_path: Path) -> None:
    budget, items = get_mock_consumption("prod")
    channel = MockNotificationChannel(output_file=tmp_path / "cost_alerts.jsonl")
    dispatcher = AlertDispatcher(channels=[channel], min_severity=AlertSeverity.WARNING)

    report = evaluate_cost_consumption(
        budget,
        items,
        day_of_month=18,
        days_in_month=30,
        dispatcher=dispatcher,
    )

    assert report.status == "CRITICAL"
    assert report.actual_spend_usd == 415.0
    assert report.actual_utilization_pct >= 80.0
    assert "ACTUAL>=50%" in report.triggered_thresholds
    assert "ACTUAL>=80%" in report.triggered_thresholds
    assert "FORECAST>=100%" in report.triggered_thresholds
    assert len(channel.sent_alerts) == 1
    assert channel.sent_alerts[0].severity == AlertSeverity.CRITICAL
