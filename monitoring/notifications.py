"""Error and operational alert notification system (Webhook, Email, and local Mock channel)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
import json
from pathlib import Path
from typing import Any, Protocol
from urllib import request as urllib_request

from monitoring.logging_config import get_logger

logger = get_logger(__name__)


class AlertSeverity(StrEnum):
    """Alert severity levels ordered from lowest to highest."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


_SEVERITY_RANK: dict[AlertSeverity, int] = {
    AlertSeverity.INFO: 10,
    AlertSeverity.WARNING: 20,
    AlertSeverity.ERROR: 30,
    AlertSeverity.CRITICAL: 40,
}


@dataclass(frozen=True)
class AlertPayload:
    """Structured error/incident notification payload."""

    title: str
    message: str
    severity: AlertSeverity = AlertSeverity.ERROR
    source: str = "inno-azure"
    environment: str = "mock"
    run_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["severity"] = self.severity.value
        return data


class NotificationChannel(Protocol):
    """Interface implemented by all notification channels."""

    name: str

    def send(self, alert: AlertPayload) -> dict[str, Any]:
        """Deliver alert and return delivery metadata."""
        ...


class MockNotificationChannel:
    """Local mock alert channel persisting alerts to JSONL and memory (no external network)."""

    def __init__(
        self,
        name: str = "mock-alerts",
        output_file: str | Path | None = ".mock_monitoring/alerts.jsonl",
    ) -> None:
        self.name = name
        self.output_file = Path(output_file) if output_file is not None else None
        self.sent_alerts: list[AlertPayload] = []

    def send(self, alert: AlertPayload) -> dict[str, Any]:
        self.sent_alerts.append(alert)
        if self.output_file is not None:
            self.output_file.parent.mkdir(parents=True, exist_ok=True)
            with self.output_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(alert.to_dict(), default=str, ensure_ascii=False) + "\n")
        return {
            "channel": self.name,
            "mode": "MOCK",
            "delivered": True,
            "output_file": str(self.output_file) if self.output_file else None,
        }


class WebhookNotificationChannel:
    """Webhook channel compatible with Slack, Microsoft Teams, or Azure Logic Apps."""

    def __init__(
        self,
        webhook_url: str,
        name: str = "webhook",
        timeout_seconds: float = 5.0,
        dry_run: bool = False,
    ) -> None:
        self.name = name
        self.webhook_url = webhook_url
        self.timeout_seconds = timeout_seconds
        self.dry_run = dry_run
        self.last_payload: dict[str, Any] | None = None

    def format_body(self, alert: AlertPayload) -> dict[str, Any]:
        return {
            "text": f"[{alert.severity.value}] {alert.title} ({alert.environment}): {alert.message}",
            "alert": alert.to_dict(),
        }

    def send(self, alert: AlertPayload) -> dict[str, Any]:
        body = self.format_body(alert)
        self.last_payload = body
        if self.dry_run:
            return {
                "channel": self.name,
                "mode": "DRY_RUN",
                "delivered": True,
                "url": self.webhook_url,
            }

        encoded = json.dumps(body, default=str).encode("utf-8")
        req = urllib_request.Request(
            self.webhook_url,
            data=encoded,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib_request.urlopen(req, timeout=self.timeout_seconds) as resp:  # noqa: S310
            return {
                "channel": self.name,
                "mode": "LIVE",
                "delivered": 200 <= resp.status < 300,
                "status_code": resp.status,
            }


class AlertDispatcher:
    """Routes alerts across configured channels with severity filtering and centralized logging."""

    def __init__(
        self,
        channels: list[NotificationChannel] | None = None,
        min_severity: AlertSeverity = AlertSeverity.WARNING,
    ) -> None:
        self.channels: list[NotificationChannel] = (
            channels if channels is not None else [MockNotificationChannel()]
        )
        self.min_severity = min_severity
        self.history: list[AlertPayload] = []

    def notify(self, alert: AlertPayload) -> list[dict[str, Any]]:
        """Dispatch alert to all channels if severity meets threshold."""
        if _SEVERITY_RANK[alert.severity] < _SEVERITY_RANK[self.min_severity]:
            logger.debug(
                "Alert suppressed by min_severity threshold",
                extra={"alert_title": alert.title, "severity": alert.severity.value},
            )
            return []

        self.history.append(alert)
        results: list[dict[str, Any]] = []
        for channel in self.channels:
            try:
                delivery = channel.send(alert)
                results.append(delivery)
            except Exception as exc:  # noqa: BLE001 - isolate channel delivery failure
                logger.exception(
                    "Failed to deliver alert on channel %s",
                    channel.name,
                    extra={"alert_title": alert.title, "error": str(exc)},
                )
                results.append(
                    {
                        "channel": channel.name,
                        "delivered": False,
                        "error": str(exc),
                    }
                )

        logger.warning(
            "Error/Alert notification dispatched: %s",
            alert.title,
            extra={
                "severity": alert.severity.value,
                "source": alert.source,
                "run_id": alert.run_id,
                "deliveries": results,
            },
        )
        return results

    def notify_error(
        self,
        title: str,
        message: str,
        *,
        source: str = "inno-azure",
        environment: str = "mock",
        run_id: str | None = None,
        severity: AlertSeverity = AlertSeverity.ERROR,
        metadata: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Convenience helper for emitting an ERROR/CRITICAL notification."""
        payload = AlertPayload(
            title=title,
            message=message,
            severity=severity,
            source=source,
            environment=environment,
            run_id=run_id,
            metadata=metadata or {},
        )
        return self.notify(payload)
