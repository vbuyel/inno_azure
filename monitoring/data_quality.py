"""Data Quality validation suite for Bronze/Silver/Gold/Warehouse datasets."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from monitoring.logging_config import get_logger
from monitoring.notifications import AlertDispatcher, AlertSeverity

logger = get_logger(__name__)


@dataclass(frozen=True)
class DataQualityCheckResult:
    """Outcome of an individual data quality rule evaluation."""

    rule_name: str
    passed: bool
    details: str
    failed_rows: int = 0
    metric_value: float | int | None = None


@dataclass
class DataQualityReport:
    """Aggregated Data Quality report for a dataset."""

    dataset_name: str
    row_count: int
    checks: list[DataQualityCheckResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failed_checks(self) -> list[DataQualityCheckResult]:
        return [check for check in self.checks if not check.passed]

    def summary(self) -> dict[str, Any]:
        return {
            "dataset_name": self.dataset_name,
            "row_count": self.row_count,
            "passed": self.passed,
            "total_checks": len(self.checks),
            "failed_count": len(self.failed_checks),
            "checks": [
                {
                    "rule_name": c.rule_name,
                    "passed": c.passed,
                    "failed_rows": c.failed_rows,
                    "details": c.details,
                }
                for c in self.checks
            ],
        }


class DataQualityValidator:
    """Declarative Data Quality validator for pandas DataFrames."""

    def __init__(self, df: pd.DataFrame, dataset_name: str) -> None:
        self.df = df
        self.dataset_name = dataset_name
        self._checks: list[DataQualityCheckResult] = []

    def expect_required_columns(self, required_columns: Iterable[str]) -> DataQualityValidator:
        required = list(required_columns)
        missing = [col for col in required if col not in self.df.columns]
        self._checks.append(
            DataQualityCheckResult(
                rule_name="required_columns",
                passed=len(missing) == 0,
                failed_rows=0 if not missing else len(self.df),
                details="All required columns present"
                if not missing
                else f"Missing columns: {missing}",
            )
        )
        return self

    def expect_row_count_between(
        self,
        min_rows: int = 1,
        max_rows: int | None = None,
    ) -> DataQualityValidator:
        count = len(self.df)
        passed = count >= min_rows and (max_rows is None or count <= max_rows)
        bounds = f"[{min_rows}, {max_rows if max_rows is not None else 'inf'}]"
        self._checks.append(
            DataQualityCheckResult(
                rule_name="row_count_between",
                passed=passed,
                metric_value=count,
                details=f"Row count {count} within {bounds}"
                if passed
                else f"Row count {count} outside expected bounds {bounds}",
            )
        )
        return self

    def expect_not_null(self, columns: Iterable[str]) -> DataQualityValidator:
        for col in columns:
            if col not in self.df.columns:
                self._checks.append(
                    DataQualityCheckResult(
                        rule_name=f"not_null:{col}",
                        passed=False,
                        failed_rows=len(self.df),
                        details=f"Column '{col}' missing from dataset",
                    )
                )
                continue
            null_count = int(self.df[col].isna().sum())
            self._checks.append(
                DataQualityCheckResult(
                    rule_name=f"not_null:{col}",
                    passed=null_count == 0,
                    failed_rows=null_count,
                    metric_value=null_count,
                    details=f"Column '{col}' has {null_count} null values",
                )
            )
        return self

    def expect_unique(self, columns: list[str] | str) -> DataQualityValidator:
        cols = [columns] if isinstance(columns, str) else list(columns)
        label = "+".join(cols)
        missing = [c for c in cols if c not in self.df.columns]
        if missing:
            self._checks.append(
                DataQualityCheckResult(
                    rule_name=f"unique:{label}",
                    passed=False,
                    failed_rows=len(self.df),
                    details=f"Missing columns for uniqueness check: {missing}",
                )
            )
            return self
        dup_count = int(self.df.duplicated(subset=cols, keep=False).sum())
        self._checks.append(
            DataQualityCheckResult(
                rule_name=f"unique:{label}",
                passed=dup_count == 0,
                failed_rows=dup_count,
                metric_value=dup_count,
                details=f"Key ({label}) has {dup_count} duplicate rows",
            )
        )
        return self

    def expect_values_between(
        self,
        column: str,
        min_value: float | None = None,
        max_value: float | None = None,
    ) -> DataQualityValidator:
        if column not in self.df.columns:
            self._checks.append(
                DataQualityCheckResult(
                    rule_name=f"range:{column}",
                    passed=False,
                    failed_rows=len(self.df),
                    details=f"Column '{column}' missing from dataset",
                )
            )
            return self
        series = pd.to_numeric(self.df[column], errors="coerce")
        invalid_mask = series.isna()
        if min_value is not None:
            invalid_mask = invalid_mask | (series < min_value)
        if max_value is not None:
            invalid_mask = invalid_mask | (series > max_value)
        invalid_count = int(invalid_mask.sum())
        self._checks.append(
            DataQualityCheckResult(
                rule_name=f"range:{column}",
                passed=invalid_count == 0,
                failed_rows=invalid_count,
                metric_value=invalid_count,
                details=f"Column '{column}' has {invalid_count} out-of-range values [{min_value}, {max_value}]",
            )
        )
        return self

    def expect_values_in_set(self, column: str, allowed_values: set[Any]) -> DataQualityValidator:
        if column not in self.df.columns:
            self._checks.append(
                DataQualityCheckResult(
                    rule_name=f"allowed_set:{column}",
                    passed=False,
                    failed_rows=len(self.df),
                    details=f"Column '{column}' missing from dataset",
                )
            )
            return self
        invalid_count = int((~self.df[column].isin(allowed_values)).sum())
        self._checks.append(
            DataQualityCheckResult(
                rule_name=f"allowed_set:{column}",
                passed=invalid_count == 0,
                failed_rows=invalid_count,
                metric_value=invalid_count,
                details=f"Column '{column}' has {invalid_count} values outside {sorted(allowed_values)}",
            )
        )
        return self

    def expect_referential_integrity(
        self,
        column: str,
        reference_values: Iterable[Any],
        reference_name: str,
    ) -> DataQualityValidator:
        if column not in self.df.columns:
            self._checks.append(
                DataQualityCheckResult(
                    rule_name=f"fk:{column}->{reference_name}",
                    passed=False,
                    failed_rows=len(self.df),
                    details=f"Column '{column}' missing from dataset",
                )
            )
            return self
        ref_set = set(reference_values)
        orphan_count = int((~self.df[column].isin(ref_set)).sum())
        self._checks.append(
            DataQualityCheckResult(
                rule_name=f"fk:{column}->{reference_name}",
                passed=orphan_count == 0,
                failed_rows=orphan_count,
                metric_value=orphan_count,
                details=f"Found {orphan_count} orphan keys in '{column}' not in {reference_name}",
            )
        )
        return self

    def build_report(
        self,
        dispatcher: AlertDispatcher | None = None,
        run_id: str | None = None,
    ) -> DataQualityReport:
        report = DataQualityReport(
            dataset_name=self.dataset_name,
            row_count=len(self.df),
            checks=list(self._checks),
        )
        if report.passed:
            logger.info(
                "Data quality passed for %s (%d checks, %d rows)",
                self.dataset_name,
                len(report.checks),
                report.row_count,
                extra={"dataset": self.dataset_name, "checks": len(report.checks)},
            )
        else:
            failed_names = [c.rule_name for c in report.failed_checks]
            logger.error(
                "Data quality FAILED for %s: %s",
                self.dataset_name,
                ", ".join(failed_names),
                extra={"dataset": self.dataset_name, "failed_rules": failed_names},
            )
            if dispatcher is not None:
                dispatcher.notify_error(
                    title=f"Data Quality Failure: {self.dataset_name}",
                    message=f"Failed {len(report.failed_checks)}/{len(report.checks)} rules: {', '.join(failed_names)}",
                    source="data-quality",
                    run_id=run_id,
                    severity=AlertSeverity.ERROR,
                    metadata=report.summary(),
                )
        return report


def validate_orders_dataset(
    orders_df: pd.DataFrame,
    customers_df: pd.DataFrame | None = None,
    products_df: pd.DataFrame | None = None,
    dispatcher: AlertDispatcher | None = None,
    run_id: str | None = None,
) -> DataQualityReport:
    """Standard Data Quality gate for the `orders` dataset across ingestion/warehouse layers."""
    allowed_statuses = {
        "completed",
        "pending",
        "shipped",
        "cancelled",
        "COMPLETED",
        "PENDING",
        "SHIPPED",
        "CANCELLED",
    }
    validator = (
        DataQualityValidator(orders_df, dataset_name="orders")
        .expect_required_columns(["order_id", "customer_id", "amount", "status", "updated_at"])
        .expect_row_count_between(min_rows=1)
        .expect_not_null(["order_id", "customer_id", "amount", "status", "updated_at"])
        .expect_unique("order_id")
        .expect_values_between("amount", min_value=0.01)
        .expect_values_in_set("status", allowed_statuses)
    )
    if customers_df is not None and "customer_id" in customers_df.columns:
        validator.expect_referential_integrity(
            "customer_id", customers_df["customer_id"], "customers.customer_id"
        )
    if (
        products_df is not None
        and "product_id" in orders_df.columns
        and "product_id" in products_df.columns
    ):
        validator.expect_referential_integrity(
            "product_id", products_df["product_id"], "products.product_id"
        )
    return validator.build_report(dispatcher=dispatcher, run_id=run_id)
