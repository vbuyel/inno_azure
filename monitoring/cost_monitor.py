"""Cost Budget evaluation and Azure resource consumption checker (with mock mode support)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any

from monitoring.logging_config import get_logger
from monitoring.notifications import AlertDispatcher, AlertSeverity

logger = get_logger(__name__)


@dataclass(frozen=True)
class ResourceUsageItem:
    """Single cloud resource consumption record."""

    resource_name: str
    service: str
    cost_usd: float
    unit: str = "USD"


@dataclass(frozen=True)
class CostBudgetConfig:
    """Mirrors Terraform `azurerm_consumption_budget_resource_group` settings."""

    budget_name: str
    environment: str
    monthly_limit_usd: float
    warning_threshold_pct: float = 50.0
    critical_threshold_pct: float = 80.0
    forecast_threshold_pct: float = 100.0


@dataclass
class CostConsumptionReport:
    """Result of evaluating actual & forecasted consumption against a Cost Budget."""

    mode: str
    budget: CostBudgetConfig
    items: list[ResourceUsageItem] = field(default_factory=list)
    actual_spend_usd: float = 0.0
    forecasted_spend_usd: float = 0.0
    actual_utilization_pct: float = 0.0
    forecast_utilization_pct: float = 0.0
    triggered_thresholds: list[str] = field(default_factory=list)
    status: str = "OK"

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "budget_name": self.budget.budget_name,
            "environment": self.budget.environment,
            "monthly_limit_usd": self.budget.monthly_limit_usd,
            "actual_spend_usd": round(self.actual_spend_usd, 2),
            "forecasted_spend_usd": round(self.forecasted_spend_usd, 2),
            "actual_utilization_pct": round(self.actual_utilization_pct, 2),
            "forecast_utilization_pct": round(self.forecast_utilization_pct, 2),
            "triggered_thresholds": list(self.triggered_thresholds),
            "status": self.status,
            "breakdown": [
                {
                    "resource_name": item.resource_name,
                    "service": item.service,
                    "cost_usd": round(item.cost_usd, 2),
                }
                for item in self.items
            ],
        }


def get_mock_consumption(
    environment: str = "dev",
) -> tuple[CostBudgetConfig, list[ResourceUsageItem]]:
    """Return realistic mock Azure resource consumption for dev or prod environments."""
    if environment == "prod":
        budget = CostBudgetConfig(
            budget_name="budget-inno-prod",
            environment="prod",
            monthly_limit_usd=500.0,
        )
        items = [
            ResourceUsageItem("stinnoazureprod001", "ADLS Gen2 Storage (GRS)", 68.40),
            ResourceUsageItem("adf-inno-prod-001", "Azure Data Factory Pipelines", 112.50),
            ResourceUsageItem("kv-inno-prod-001", "Azure Key Vault", 4.20),
            ResourceUsageItem("log-inno-prod", "Log Analytics Workspace (90d)", 84.90),
            ResourceUsageItem("synapse-inno-prod", "Analytics / Spark Compute", 145.00),
        ]
        return budget, items

    budget = CostBudgetConfig(
        budget_name="budget-inno-dev",
        environment="dev",
        monthly_limit_usd=50.0,
    )
    items = [
        ResourceUsageItem("stinnoazuredev001", "ADLS Gen2 Storage (LRS)", 4.85),
        ResourceUsageItem("adf-inno-dev-001", "Azure Data Factory Pipelines", 12.30),
        ResourceUsageItem("kv-inno-dev-001", "Azure Key Vault", 0.65),
        ResourceUsageItem("log-inno-dev", "Log Analytics Workspace (30d)", 8.70),
    ]
    return budget, items


def evaluate_cost_consumption(
    budget: CostBudgetConfig,
    items: list[ResourceUsageItem],
    *,
    day_of_month: int = 15,
    days_in_month: int = 30,
    mode: str = "MOCK_AZURE_COST",
    dispatcher: AlertDispatcher | None = None,
) -> CostConsumptionReport:
    """Evaluate actual and linearly forecasted spend against configured budget thresholds."""
    if budget.monthly_limit_usd <= 0:
        raise ValueError("monthly_limit_usd must be positive")
    effective_day = max(1, min(day_of_month, days_in_month))

    actual = sum(item.cost_usd for item in items)
    forecast = actual * (days_in_month / effective_day)
    actual_pct = (actual / budget.monthly_limit_usd) * 100.0
    forecast_pct = (forecast / budget.monthly_limit_usd) * 100.0

    triggered: list[str] = []
    severity: AlertSeverity | None = None
    status = "OK"

    if actual_pct >= budget.warning_threshold_pct:
        triggered.append(f"ACTUAL>={budget.warning_threshold_pct:.0f}%")
        status = "WARNING"
        severity = AlertSeverity.WARNING

    if actual_pct >= budget.critical_threshold_pct:
        triggered.append(f"ACTUAL>={budget.critical_threshold_pct:.0f}%")
        status = "CRITICAL"
        severity = AlertSeverity.CRITICAL

    if forecast_pct >= budget.forecast_threshold_pct:
        triggered.append(f"FORECAST>={budget.forecast_threshold_pct:.0f}%")
        if status == "OK":
            status = "WARNING"
            severity = AlertSeverity.WARNING
        else:
            severity = AlertSeverity.CRITICAL

    report = CostConsumptionReport(
        mode=mode,
        budget=budget,
        items=list(items),
        actual_spend_usd=actual,
        forecasted_spend_usd=forecast,
        actual_utilization_pct=actual_pct,
        forecast_utilization_pct=forecast_pct,
        triggered_thresholds=triggered,
        status=status,
    )

    logger.info(
        "[%s] Cost evaluation for %s (%s): actual=$%.2f (%.1f%%), forecast=$%.2f (%.1f%%), status=%s",
        mode,
        budget.budget_name,
        budget.environment,
        actual,
        actual_pct,
        forecast,
        forecast_pct,
        status,
        extra=report.to_dict(),
    )

    if triggered and dispatcher is not None and severity is not None:
        dispatcher.notify_error(
            title=f"Cost Budget Alert: {budget.budget_name} ({status})",
            message=(
                f"Actual spend ${actual:.2f} ({actual_pct:.1f}%) / "
                f"Forecast ${forecast:.2f} ({forecast_pct:.1f}%) "
                f"against ${budget.monthly_limit_usd:.2f} limit. "
                f"Thresholds: {', '.join(triggered)}"
            ),
            source="cost-budget-monitor",
            environment=budget.environment,
            severity=severity,
            metadata=report.to_dict(),
        )

    return report


def main() -> None:
    """CLI entrypoint to check mock dev & prod consumption against configured budgets."""
    from monitoring.logging_config import configure_logging
    from monitoring.notifications import MockNotificationChannel

    configure_logging(level="INFO", log_file="logs/platform.jsonl", enable_console=False)
    channel = MockNotificationChannel(output_file=".mock_monitoring/alerts.jsonl")
    dispatcher = AlertDispatcher(channels=[channel], min_severity=AlertSeverity.WARNING)

    for env in ("dev", "prod"):
        budget, items = get_mock_consumption(env)
        report = evaluate_cost_consumption(
            budget,
            items,
            day_of_month=18,
            days_in_month=30,
            mode="MOCK_AZURE_COST",
            dispatcher=dispatcher,
        )
        print(f"\n[MOCK MODE] === Cost Consumption Report ({env.upper()}) ===")
        print(json.dumps(report.to_dict(), indent=2))


if __name__ == "__main__":
    main()
