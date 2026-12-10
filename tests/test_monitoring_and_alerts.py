"""Tests for centralized JSON logging and error notification channels."""

from __future__ import annotations

import json
from pathlib import Path

from monitoring.logging_config import configure_logging, get_logger, log_context
from monitoring.notifications import (
    AlertDispatcher,
    AlertPayload,
    AlertSeverity,
    MockNotificationChannel,
    WebhookNotificationChannel,
)


def test_centralized_json_logging_includes_context_and_writes_jsonl(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "platform.jsonl"
    configure_logging(
        level="INFO",
        log_file=log_path,
        environment="test",
        enable_console=False,
    )
    logger = get_logger("tests.logging")

    with log_context(run_id="run-xyz", pipeline_name="pl_test", stage="silver"):
        logger.info("Processed batch", extra={"rows": 42})

    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["level"] == "INFO"
    assert record["environment"] == "test"
    assert record["run_id"] == "run-xyz"
    assert record["pipeline_name"] == "pl_test"
    assert record["stage"] == "silver"
    assert record["message"] == "Processed batch"
    assert record["extra"]["rows"] == 42


def test_alert_dispatcher_filters_severity_and_persists_mock_alerts(tmp_path: Path) -> None:
    alerts_file = tmp_path / "alerts.jsonl"
    mock_channel = MockNotificationChannel(output_file=alerts_file)
    webhook_channel = WebhookNotificationChannel(
        webhook_url="https://hooks.example.test/services/mock",
        dry_run=True,
    )
    dispatcher = AlertDispatcher(
        channels=[mock_channel, webhook_channel],
        min_severity=AlertSeverity.ERROR,
    )

    suppressed = dispatcher.notify(
        AlertPayload(title="Info ping", message="Ignored", severity=AlertSeverity.WARNING)
    )
    assert suppressed == []
    assert len(mock_channel.sent_alerts) == 0

    deliveries = dispatcher.notify_error(
        title="Copy Activity Failed",
        message="Transient storage timeout",
        source="adf-pipeline",
        run_id="run-err-1",
        severity=AlertSeverity.ERROR,
        metadata={"table": "orders"},
    )
    assert len(deliveries) == 2
    assert all(item["delivered"] is True for item in deliveries)
    assert webhook_channel.last_payload is not None
    assert "[ERROR] Copy Activity Failed" in webhook_channel.last_payload["text"]

    saved = [json.loads(line) for line in alerts_file.read_text(encoding="utf-8").splitlines()]
    assert len(saved) == 1
    assert saved[0]["title"] == "Copy Activity Failed"
    assert saved[0]["metadata"]["table"] == "orders"
