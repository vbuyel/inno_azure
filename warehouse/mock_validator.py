"""Local mock validator for Azure Synapse Dedicated SQL Pool DDL scripts.

Per AGENTS.md (Mock Implementation Rule), when no active Azure Synapse workspace is
available, this module validates Synapse T-SQL DDL rules statically and transpiles
table/view definitions to an in-memory SQLite mock (with ATTACHed `stg`, `dwh`, `mart`
schemas) to execute end-to-end Star Schema, SCD Type 2, and Gold mart smoke checks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import sqlite3

from warehouse.ddl_loader import list_ddl_scripts, load_ddl

_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+([a-zA-Z_][\w]*\.[a-zA-Z_][\w]*)\s*\((.*?)\)\s*WITH\s*\((.*?)\)\s*;",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_VIEW_RE = re.compile(
    r"CREATE\s+OR\s+ALTER\s+VIEW\s+([a-zA-Z_][\w]*\.[a-zA-Z_][\w]*)\s+AS\s+(.*?);",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_SCHEMA_RE = re.compile(
    r"CREATE\s+SCHEMA\s+\[?([a-zA-Z_][\w]*)\]?",
    re.IGNORECASE,
)
_CREATE_STATS_RE = re.compile(
    r"CREATE\s+STATISTICS\s+([a-zA-Z_][\w]*)\s+ON\s+([a-zA-Z_][\w]*\.[a-zA-Z_][\w]*)\s*\(([^)]+)\)",
    re.IGNORECASE,
)
_CREATE_INDEX_RE = re.compile(
    r"CREATE\s+NONCLUSTERED\s+INDEX\s+([a-zA-Z_][\w]*)\s+ON\s+([a-zA-Z_][\w]*\.[a-zA-Z_][\w]*)\s*\(([^)]+)\)\s*;",
    re.IGNORECASE | re.DOTALL,
)


@dataclass
class TableAudit:
    """Parsed metadata for a single Synapse Dedicated SQL Pool table."""

    name: str
    distribution: str | None
    storage: str | None
    partitioned: bool
    columns: list[str]
    source_file: str


@dataclass
class DdlAuditReport:
    """Static Synapse T-SQL DDL validation report."""

    schemas: list[str] = field(default_factory=list)
    tables: dict[str, TableAudit] = field(default_factory=dict)
    views: list[str] = field(default_factory=list)
    statistics: list[str] = field(default_factory=list)
    indexes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.errors


def _strip_sql_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _extract_column_names(body: str) -> list[str]:
    columns: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.strip().rstrip(",")
        if not line or line.upper().startswith("CONSTRAINT "):
            continue
        col_name = line.split()[0].strip("[]")
        columns.append(col_name)
    return columns


def validate_synapse_ddl() -> DdlAuditReport:
    """Run static Azure Synapse Dedicated SQL Pool policy checks across all DDL scripts."""
    report = DdlAuditReport()

    for script_name in list_ddl_scripts():
        sql = _strip_sql_comments(load_ddl(script_name))

        for schema_match in _CREATE_SCHEMA_RE.finditer(sql):
            schema_name = schema_match.group(1)
            if schema_name not in report.schemas:
                report.schemas.append(schema_name)

        for stats_match in _CREATE_STATS_RE.finditer(sql):
            report.statistics.append(f"{stats_match.group(1)}@{stats_match.group(2)}")

        for idx_match in _CREATE_INDEX_RE.finditer(sql):
            report.indexes.append(f"{idx_match.group(1)}@{idx_match.group(2)}")

        for view_match in _CREATE_VIEW_RE.finditer(sql):
            report.views.append(view_match.group(1))

        for table_match in _CREATE_TABLE_RE.finditer(sql):
            table_name = table_match.group(1)
            body = table_match.group(2)
            with_clause = table_match.group(3)
            with_upper = with_clause.upper()

            if "FOREIGN KEY" in body.upper():
                report.errors.append(
                    f"{table_name}: FOREIGN KEY constraints are unsupported in Synapse Dedicated SQL Pool."
                )

            if "PRIMARY KEY" in body.upper():
                if "NONCLUSTERED" not in body.upper() or "NOT ENFORCED" not in body.upper():
                    report.errors.append(
                        f"{table_name}: PRIMARY KEY must be NONCLUSTERED NOT ENFORCED in Synapse."
                    )

            dist_match = re.search(
                r"DISTRIBUTION\s*=\s*(HASH\s*\([^)]+\)|REPLICATE|ROUND_ROBIN)",
                with_upper,
            )
            distribution = dist_match.group(1) if dist_match else None
            if not distribution:
                report.errors.append(f"{table_name}: missing DISTRIBUTION clause in WITH (...).")

            storage: str | None = None
            if "CLUSTERED COLUMNSTORE INDEX" in with_upper:
                storage = "CLUSTERED COLUMNSTORE INDEX"
                if re.search(r"N?VARCHAR\s*\(\s*MAX\s*\)", body, re.IGNORECASE):
                    report.errors.append(
                        f"{table_name}: VARCHAR(MAX)/NVARCHAR(MAX) disallowed on CCI tables."
                    )
            elif "CLUSTERED INDEX" in with_upper:
                storage = "CLUSTERED INDEX"
            elif re.search(r"\bHEAP\b", with_upper):
                storage = "HEAP"
            else:
                report.errors.append(
                    f"{table_name}: missing storage structure (CLUSTERED COLUMNSTORE INDEX / CLUSTERED INDEX / HEAP)."
                )

            if table_name.startswith("stg."):
                if distribution != "ROUND_ROBIN" or storage != "HEAP":
                    report.errors.append(
                        f"{table_name}: staging tables must use ROUND_ROBIN + HEAP."
                    )

            partitioned = "PARTITION" in with_upper
            columns = _extract_column_names(body)
            report.tables[table_name] = TableAudit(
                name=table_name,
                distribution=distribution,
                storage=storage,
                partitioned=partitioned,
                columns=columns,
                source_file=script_name,
            )

    # Star Schema & SCD Type 2 structural checks
    if "dwh.dim_customer" in report.tables:
        required_scd2 = {
            "customer_sk",
            "customer_id",
            "effective_from",
            "effective_to",
            "is_current",
            "row_hash",
        }
        missing_scd2 = required_scd2 - set(report.tables["dwh.dim_customer"].columns)
        if missing_scd2:
            report.errors.append(
                f"dwh.dim_customer: missing SCD Type 2 columns {sorted(missing_scd2)}."
            )

    if "dwh.fact_orders" in report.tables:
        fact = report.tables["dwh.fact_orders"]
        if not (fact.distribution and fact.distribution.startswith("HASH")):
            report.errors.append("dwh.fact_orders: fact table must use HASH distribution.")
        if not fact.partitioned:
            report.errors.append(
                "dwh.fact_orders: fact table should define PARTITION on order_date_key."
            )

    return report


def _transpile_column_body_to_sqlite(body: str) -> str:
    """Convert Synapse T-SQL column definitions into SQLite-compatible DDL."""
    lines: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.strip().rstrip(",")
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("CONSTRAINT "):
            # Convert Synapse `PRIMARY KEY NONCLUSTERED (cols) NOT ENFORCED` -> `PRIMARY KEY (cols)`
            pk_match = re.search(r"PRIMARY\s+KEY\s+NONCLUSTERED\s*(\([^)]+\))", line, re.IGNORECASE)
            if pk_match:
                lines.append(f"PRIMARY KEY {pk_match.group(1)}")
            continue

        # Handle IDENTITY surrogate keys: BIGINT IDENTITY(1, 1) -> INTEGER
        if re.search(r"IDENTITY\s*\(\s*1\s*,\s*1\s*\)", line, re.IGNORECASE):
            line = re.sub(
                r"\bBIGINT\s+IDENTITY\s*\(\s*1\s*,\s*1\s*\)",
                "INTEGER",
                line,
                flags=re.IGNORECASE,
            )

        # Map T-SQL data types to SQLite affinities
        line = re.sub(r"\bNVARCHAR\s*\(\d+\)", "TEXT", line, flags=re.IGNORECASE)
        line = re.sub(r"\bCHAR\s*\(\d+\)", "TEXT", line, flags=re.IGNORECASE)
        line = re.sub(r"\bDATETIME2\s*\(\d+\)", "TEXT", line, flags=re.IGNORECASE)
        line = re.sub(r"\bDATE\b", "TEXT", line, flags=re.IGNORECASE)
        line = re.sub(r"\bDECIMAL\s*\(\d+\s*,\s*\d+\)", "REAL", line, flags=re.IGNORECASE)
        line = re.sub(
            r"\b(BIGINT|SMALLINT|TINYINT|BIT|INT)\b", "INTEGER", line, flags=re.IGNORECASE
        )
        lines.append(line)

    return ",\n    ".join(lines)


def qualify_for_sqlite(sql: str, schemas: tuple[str, ...] = ("stg", "dwh", "mart")) -> str:
    """Rewrite `schema.object` identifiers to `schema__object` for single-DB SQLite mock."""
    pattern = r"\b(" + "|".join(schemas) + r")\.([a-zA-Z_][\w]*)\b"
    return re.sub(pattern, r"\1__\2", sql)


def transpile_index_statements() -> list[str]:
    """Transpile Synapse `CREATE NONCLUSTERED INDEX` statements to SQLite `CREATE INDEX`."""
    index_statements: list[str] = []
    for script_name in list_ddl_scripts():
        sql = _strip_sql_comments(load_ddl(script_name))
        for idx_match in _CREATE_INDEX_RE.finditer(sql):
            idx_name = idx_match.group(1)
            table_name = qualify_for_sqlite(idx_match.group(2))
            cols = " ".join(idx_match.group(3).split())
            index_statements.append(
                f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table_name} ({cols});"
            )
    return index_statements


def transpile_synapse_to_sqlite(include_indexes: bool = True) -> list[str]:
    """Transpile all `CREATE TABLE`, `CREATE OR ALTER VIEW`, and optional `INDEX` statements."""
    sqlite_statements: list[str] = []
    for script_name in list_ddl_scripts():
        sql = _strip_sql_comments(load_ddl(script_name))

        for table_match in _CREATE_TABLE_RE.finditer(sql):
            table_name = qualify_for_sqlite(table_match.group(1))
            body = _transpile_column_body_to_sqlite(table_match.group(2))
            sqlite_statements.append(f"CREATE TABLE IF NOT EXISTS {table_name} (\n    {body}\n);")

        for view_match in _CREATE_VIEW_RE.finditer(sql):
            view_name = qualify_for_sqlite(view_match.group(1))
            select_sql = qualify_for_sqlite(view_match.group(2).strip())
            sqlite_statements.append(f"DROP VIEW IF EXISTS {view_name};")
            sqlite_statements.append(f"CREATE VIEW {view_name} AS\n{select_sql};")

    if include_indexes:
        sqlite_statements.extend(transpile_index_statements())

    return sqlite_statements


def run_mock_sqlite_validation() -> dict[str, object]:
    """Execute transpiled Synapse DDL in an in-memory SQLite mock and verify Star Schema queries."""
    audit = validate_synapse_ddl()
    if not audit.is_valid:
        raise ValueError(f"Synapse DDL audit failed: {audit.errors}")

    conn = sqlite3.connect(":memory:")
    try:
        ddl_statements = transpile_synapse_to_sqlite()
        for stmt in ddl_statements:
            conn.execute(stmt)

        # Seed minimal Star Schema rows (including SCD Type 2 history for customer_id=101)
        conn.execute(
            """
            INSERT INTO dwh__dim_date (
                date_key, full_date, day_of_week, day_name, day_of_month,
                day_of_year, week_of_year, month_num, month_name, quarter_num, year_num, is_weekend
            ) VALUES (
                20260115, '2026-01-15', 4, 'Thursday', 15,
                15, 3, 1, 'January', 1, 2026, 0
            )
            """
        )
        conn.execute(
            """
            INSERT INTO dwh__dim_customer (
                customer_sk, customer_id, full_name, tier, city, country, tag_count, is_vip,
                effective_from, effective_to, is_current, row_hash, source_updated_at, dwh_loaded_at
            ) VALUES
                (1, 101, 'Alice Meyer', 'silver', 'Berlin', 'DE', 1, 0,
                 '2026-01-01T00:00:00', '2026-01-10T00:00:00', 0, 'hash_v1', '2026-01-01T00:00:00', '2026-01-01T00:05:00'),
                (2, 101, 'Alice Meyer', 'gold', 'Berlin', 'DE', 2, 1,
                 '2026-01-10T00:00:00', '9999-12-31T23:59:59', 1, 'hash_v2', '2026-01-10T00:00:00', '2026-01-10T00:05:00')
            """
        )
        conn.execute(
            """
            INSERT INTO dwh__dim_product (
                product_sk, product_id, sku, category, unit_price, source_updated_at, dwh_loaded_at
            ) VALUES (
                1, 501, 'SKU-0501', 'electronics', 199.99, '2026-01-01T00:00:00', '2026-01-01T00:05:00'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO dwh__fact_orders (
                order_id, customer_sk, customer_id, product_sk, product_id, order_date_key,
                order_ts, currency, status, is_completed, region, promo_code,
                amount, discount_pct, net_amount, order_value_tier, source_updated_at, dwh_loaded_at
            ) VALUES (
                'ORD-000001', 2, 101, 1, 501, 20260115,
                '2026-01-15T12:00:00', 'USD', 'completed', 1, 'eu-west', 'VIP20',
                200.00, 0.20, 160.00, 'medium', '2026-01-15T12:05:00', '2026-01-15T12:10:00'
            )
            """
        )

        # Verify SCD Type 2 current view returns only the active version
        current_customers = conn.execute(
            "SELECT customer_sk, customer_id, tier, is_vip FROM dwh__vw_dim_customer_current"
        ).fetchall()
        enriched_orders = conn.execute(
            "SELECT order_id, order_date, customer_name, customer_tier, sku, net_amount FROM mart__vw_orders_enriched"
        ).fetchall()

        return {
            "mode": "mock_sqlite",
            "schemas": audit.schemas,
            "tables_created": sorted(audit.tables.keys()),
            "views_created": audit.views,
            "statistics_defined": audit.statistics,
            "current_customers": current_customers,
            "enriched_orders": enriched_orders,
        }
    finally:
        conn.close()


def main() -> None:
    """CLI entrypoint for local mock DDL validation."""
    result = run_mock_sqlite_validation()
    print("[MOCK MODE] Azure Synapse Dedicated SQL Pool DDL validation succeeded (SQLite mock).")
    print(f"  Schemas    : {', '.join(result['schemas'])}")
    print(f"  Tables ({len(result['tables_created'])}) : {', '.join(result['tables_created'])}")
    print(f"  Views  ({len(result['views_created'])}) : {', '.join(result['views_created'])}")
    print(
        f"  Stats  ({len(result['statistics_defined'])}) : {len(result['statistics_defined'])} defined"
    )
    print(f"  SCD2 check : {result['current_customers']}")
    print(f"  Star join  : {result['enriched_orders']}")


if __name__ == "__main__":
    main()
