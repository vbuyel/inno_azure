# inno_azure

Azure data platform project using Terraform (ADLS Gen2 with Hierarchical Namespace, Medallion containers `raw` / `bronze` / `silver` / `gold`, RBAC, POSIX ACLs, lifecycle policies) and Python SDK tooling tested locally against Azurite.

```text
inno_azure/
├── AGENTS.md
├── docker-compose.spark.yml          # Local Spark cluster (Master, Worker, History Server, Delta Lake)
├── pyproject.toml                    # Pytest & Ruff (lint + format) configuration
├── requirements.txt
├── docker/
│   └── spark/
│       ├── Dockerfile                # Apache Spark 3.5.5 + Java 17 + Python 3 + Delta Lake 3.3.3 JARs
│       └── spark-defaults.conf       # Cluster defaults (Delta extensions, eventLog, History Server)
├── infrastructure/
│   ├── modules/
│   │   ├── resource-group/
│   │   ├── storage/          # ADLS Gen2 (is_hns_enabled=true), containers, RBAC, ACL, lifecycle
│   │   ├── identity/         # User-Assigned Managed Identity
│   │   ├── key-vault/        # Azure Key Vault (RBAC-enabled) + secrets
│   │   ├── data-factory/     # ADF, ADLS Gen2 Linked Service, Datasets, ForEach Copy Pipeline
│   │   ├── monitoring/       # Log Analytics Workspace + Azure Monitor Action Group
│   │   └── cost-budget/      # Azure Consumption Budget (50%/80% Actual, 100% Forecasted)
│   └── environments/
│       ├── dev/              # Dev configuration + dev.tfvars (LRS, 30d logs, $50/mo budget)
│       ├── mock/             # Local terraform_data mock + dev/prod tfvars (no Azure subscription needed)
│       └── prod/             # Prod configuration + prod.tfvars (GRS, 90d logs, $500/mo budget, RBAC-only)
├── scripts/
│   ├── mock-az.sh            # Local Azure CLI mock (RG, token, Key Vault, consumption budget)
│   ├── spark-cluster.sh      # Docker Compose Spark cluster CLI (up/down/status/shell/submit/smoke)
│   └── validate-terraform.sh # Automated terraform fmt, validate (dev/prod/mock) & mock plan check
├── ingestion/
│   ├── api/
│   ├── database/
│   │   ├── sql/                      # Domain-grouped SQL queries
│   │   │   ├── schema/               # DDL scripts executed in filename order
│   │   │   ├── source/               # Idempotent seed & CDC upsert statements
│   │   │   ├── incremental/          # Per-table delta queries (> watermark)
│   │   │   ├── watermark/            # Watermark read/upsert/list queries
│   │   │   └── logging/              # Pipeline execution log queries
│   │   ├── sql_loader.py             # Cached loader & path-safe SQL script resolver
│   │   └── sql_store.py              # SQLite source tables, etl_watermarks, etl_pipeline_logs
│   └── files/
│       ├── generate_data.py          # Synthetic CSV & Parquet generator
│       ├── storage_client.py         # Azure Storage Python SDK upload/read helpers
│       ├── keyvault_client.py        # DefaultAzureCredential, Key Vault SDK/mock & 403 diagnosis
│       ├── access_control.py         # Scoped SAS probes & RBAC/ACL policy evaluator
│       ├── pipeline_demo.py          # End-to-end Azurite/Azure demo
│       └── adls_keyvault_auth_demo.py # Managed Identity, CLI auth, ADLS R/W, Key Vault & 403 demo
├── processing/
│   ├── __init__.py
│   ├── spark_session.py              # Local SparkSession factory (Java 17/21 + Delta Lake + Spark UI)
│   ├── io_formats.py                 # Synthetic CSV, JSON, Parquet generator & typed PySpark readers
│   ├── transformations.py            # Transformations, complex joins (anti/semi/AS-OF/null-safe), windows
│   ├── medallion.py                  # End-to-end idempotent Bronze -> Silver -> Gold orchestrator
│   ├── pipeline_demo.py              # CLI runner for all 14 PySpark & Delta Lake tasks
│   ├── bronze/
│   │   ├── __init__.py
│   │   └── ingest_bronze.py          # Idempotent Delta Bronze ingestion (replaceWhere by _batch_id)
│   ├── silver/
│   │   ├── __init__.py
│   │   └── transform_silver.py       # Deduplication, Delta MERGE (CDC), Schema Evolution
│   ├── gold/
│   │   ├── __init__.py
│   │   └── aggregate_gold.py         # Gold marts (customer_360, daily_region_revenue, category_leaderboard)
│   └── performance/
│       ├── __init__.py
│       ├── spark_ui_inspector.py     # Live Spark UI REST API telemetry & physical plan inspector
│       ├── data_skew.py              # Skew reproduction + Salting, AQE Skew Join, Broadcast fixes
│       ├── join_benchmark.py         # BroadcastHashJoin vs SortMergeJoin vs ShuffledHashJoin benchmark
│       └── small_files.py            # Small files reproduction + Delta OPTIMIZE & VACUUM
├── orchestration/
│   ├── adf_pipeline_runner.py        # Mock ADF Copy Pipeline (ForEach, Watermark, Retry, Logging, Alerts)
│   └── recovery_demo.py              # Pipeline failure injection, alerting & idempotent recovery demo
├── warehouse/
│   ├── __init__.py
│   ├── ddl_loader.py                 # Path-safe ordered loader for Synapse T-SQL DDL, ETL & analytics
│   ├── mock_validator.py             # Local mock Synapse DDL policy audit + SQLite transpiler
│   ├── load_test_data.py             # Synthetic test data loader (Staging -> Star Schema SCD2 -> Gold Marts)
│   ├── scd.py                        # Star Schema integrity, SCD Type 1 (dim_product), SCD Type 2 (dim_customer)
│   ├── benchmark.py                  # EXPLAIN QUERY PLAN inspector & Before/After index benchmark
│   ├── warehouse_demo.py             # Unified local mock CLI demo (Tasks 1-10)
│   ├── ARCHITECTURE_COMPARISON.md    # Local DWH (SQLite) vs Azure Synapse Dedicated SQL Pool vs Microsoft Fabric
│   └── sql/
│       ├── 00_schemas.sql            # stg, dwh, mart schemas
│       ├── 01_staging_tables.sql     # stg.orders/customers/products (ROUND_ROBIN, HEAP)
│       ├── 02_dim_date.sql           # dwh.dim_date (REPLICATE, CLUSTERED INDEX)
│       ├── 03_dim_customer.sql       # dwh.dim_customer SCD Type 2 (REPLICATE, CCI)
│       ├── 04_dim_product.sql        # dwh.dim_product (REPLICATE, CCI)
│       ├── 05_fact_orders.sql        # dwh.fact_orders (HASH, CCI, monthly RANGE RIGHT PARTITION)
│       ├── 06_gold_marts.sql         # mart.customer_360, daily_region_revenue, category_leaderboard
│       ├── 07_views_and_stats.sql    # Semantic views + Synapse optimizer statistics
│       ├── 08_indexes.sql            # Secondary / covering indexes (Synapse NONCLUSTERED / SQLite B-Tree)
│       ├── etl/                      # Synapse T-SQL SCD Type 1 (MERGE) & SCD Type 2 (expire + insert)
│       └── analytics/                # 5 analytical SQL queries (revenue share, LTV, rolling 3d, SCD2, top-N)
├── tests/
│   ├── test_adf_incremental_pipeline.py
│   ├── test_cost_monitor.py          # Cost Budget evaluation & threshold alert tests
│   ├── test_data_quality.py          # Automated Data Quality validation tests
│   ├── test_monitoring_and_alerts.py # Centralized JSON logging & alert channel tests
│   ├── test_pipeline_recovery.py     # Pipeline failure injection & recovery tests
│   ├── test_spark_docker_env.py      # Docker Compose Spark cluster config & helper tests
│   ├── test_spark_processing.py      # Automated pytest suite for all 14 PySpark & Delta Lake tasks
│   ├── test_sql_queries.py
│   ├── test_warehouse_ddl.py         # Synapse T-SQL DDL policy & local SQLite mock tests
│   ├── test_storage_azurite.py
│   └── test_identity_keyvault.py
├── monitoring/
│   ├── logging_config.py             # Centralized structured JSON logging + correlation context
│   ├── notifications.py              # Error/alert dispatcher (Mock JSONL & Webhook channels)
│   ├── data_quality.py               # Data Quality validator & orders dataset gate
│   └── cost_monitor.py               # Cost Budget & consumption evaluator (mock dev/prod)
├── .github/workflows/
│   ├── terraform.yml                 # Terraform fmt, validate (dev/prod/mock) & plan CI
│   └── python-ci.yml                 # Ruff lint/format + Pytest CI
└── README.md
```

## Quick Start (Terraform)

```bash
cd infrastructure/environments/dev
terraform init
terraform plan -var="subscription_id=<SUBSCRIPTION_ID>" -var="storage_account_name=<UNIQUE_NAME>"
terraform apply -var="subscription_id=<SUBSCRIPTION_ID>" -var="storage_account_name=<UNIQUE_NAME>"
```

Provisioned storage & security features:
- `azurerm_user_assigned_identity` (`id-inno-dev` with `Storage Blob Data Contributor` + `Key Vault Secrets User`, and `id-inno-dev-unauth` without permissions for 403 testing)
- `azurerm_storage_account` with `account_kind = "StorageV2"` and `is_hns_enabled = true` (Hierarchical Namespace / ADLS Gen2)
- `azurerm_storage_data_lake_gen2_filesystem` containers: `raw`, `bronze`, `silver`, `gold` with default POSIX ACLs (`ace` blocks)
- `azurerm_role_assignment` for RBAC (`Storage Blob Data Contributor`, `Key Vault Secrets User`, etc.)
- `azurerm_key_vault` with `rbac_authorization_enabled = true` and `azurerm_key_vault_secret` (`test-secret`)
- `azurerm_storage_management_policy` lifecycle rules (`raw/` cool 30d / archive 90d / delete 365d; `bronze/` cool 60d / archive 180d; `silver/` & `gold/` cool 90d)

## Mock Mode (Local Testing without Azure Subscription)

When no active Azure subscription or network access to Azure API is available (see [AGENTS.md](AGENTS.md)), use the local mock environment:

### Terraform Mock (`terraform_data`)

```bash
cd infrastructure/environments/mock
terraform init
terraform apply -auto-approve
terraform output
terraform destroy -auto-approve
```

### Azure CLI Mock (`scripts/mock-az.sh`)

```bash
./scripts/mock-az.sh account show
./scripts/mock-az.sh account get-access-token --resource https://vault.azure.net
./scripts/mock-az.sh group create --name rg-inno-mock-cli --location westeurope
./scripts/mock-az.sh group show --name rg-inno-mock-cli
./scripts/mock-az.sh group delete --name rg-inno-mock-cli --yes
./scripts/mock-az.sh keyvault create --name kv-inno-mock --resource-group rg-inno-mock --location westeurope
./scripts/mock-az.sh keyvault secret set --vault-name kv-inno-mock --name test-secret --value inno-mock-secret
./scripts/mock-az.sh keyvault secret show --vault-name kv-inno-mock --name test-secret
```

## Local Python & Azurite Testing

### Setup

```bash
uv venv .venv --python 3.12
uv pip install -r requirements.txt --python .venv/bin/python
npm install -g azurite
```

> **Note:** Local PySpark 3.5 + Delta Lake 3.x requires Python 3.12 and Java 17 or 21 (auto-detected from Homebrew `openjdk@17` / `openjdk@21` by `resolve_java_home()` in [spark_session.py](processing/spark_session.py)).

### Local Spark Cluster (Docker Compose: Master + Worker + History Server)

To run a full containerized Apache Spark 3.5.5 + Delta Lake 3.3.3 standalone cluster locally (with Spark Master, Worker, and Spark History Server):

```bash
# Build image (with pre-baked Delta Lake 3.3.3 JARs) and start all services
./scripts/spark-cluster.sh up

# Run a Delta Lake read/write smoke test against spark://spark-master:7077
./scripts/spark-cluster.sh smoke

# Open an interactive PySpark shell connected to the cluster
./scripts/spark-cluster.sh shell

# Submit a Spark job to the cluster
./scripts/spark-cluster.sh submit processing/pipeline_demo.py

# Check status or stop the cluster
./scripts/spark-cluster.sh status
./scripts/spark-cluster.sh down
```

Cluster Web UIs & endpoints:
- **Spark Master UI:** `http://localhost:8080` (RPC: `spark://spark-master:7077`)
- **Spark Worker UI:** `http://localhost:8081`
- **Spark Application UI:** `http://localhost:4040` (while a job is running)
- **Spark History Server:** `http://localhost:18080`

`create_spark_session()` in [spark_session.py](processing/spark_session.py) automatically uses `SPARK_MASTER`, `SPARK_EVENT_LOG_DIR`, and `SPARK_WAREHOUSE_DIR` inside the containers while defaulting to `local[*]` for direct host runs.

### Run Local PySpark & Delta Lake Suite (14 Tasks)

```bash
# Run all 14 PySpark & Delta Lake tasks end-to-end
.venv/bin/python -m processing.pipeline_demo

# Keep Spark UI alive on http://127.0.0.1:4040 for manual inspection
.venv/bin/python -m processing.pipeline_demo --keep-ui-seconds 60

# Run only the PySpark & Delta Lake automated test suite
.venv/bin/python -m pytest -v tests/test_spark_processing.py
```

Implemented PySpark & Delta Lake capabilities in `processing/`:
1. **Local Spark Environment:** `SparkSession` configured with Delta Lake extensions (`DeltaSparkSessionExtension`, `DeltaCatalog`), Spark UI (`4040`), event logging, and local `.spark_ivy` JAR caching.
2. **CSV / JSON / Parquet I/O:** Typed `StructType` readers for CSV (`orders`), nested NDJSON with `StructType` + `ArrayType` (`customers`), and Parquet (`products`).
3. **PySpark Transformations:** String/timestamp normalization, null handling, value tiering, valid/quarantine splitting, JSON flattening, and region/category pivot aggregations.
4. **Complex Joins:** 3-way enrichment join, `left_anti` (customers without orders), `left_semi` (high-value customers), non-equi temporal AS-OF price history join, and null-safe `eqNullSafe` promo join.
5. **Window Functions:** `row_number`, `rank`, `dense_rank`, `lag`, `lead`, unbounded running sum, 3-order moving average, `ntile(4)`, `percent_rank`, and category revenue share.
6. **Bronze / Silver / Gold Medallion:** Multi-layer Delta Lake architecture under `processing/bronze/`, `processing/silver/`, and `processing/gold/`.
7. **Delta MERGE (CDC):** Upsert, delete, and stale-update protection (`src.updated_at >= tgt.updated_at`) with operation metrics from Delta history.
8. **Schema Evolution:** Verified schema enforcement failure on incompatible append, `mergeSchema=true` append with `NULL` backfill, and `autoMerge.enabled=true` on Delta `MERGE`.
9. **Duplicates Scenario:** Demonstrates Delta `MERGE` failure on duplicate source keys and deterministic window `row_number()` deduplication with audit table output.
10. **Spark UI Inspection:** Live Spark UI REST API (`/api/v1`) telemetry collector capturing jobs, stages, tasks, shuffle read/write bytes, spill, SQL executions, and physical plans.
11. **Data Skew & Fixes:** Reproduces an 85% hot-key join skew and validates Salting + dimension explosion, AQE Skew Join, and Broadcast Hash Join with identical output checksums.
12. **Join Performance Benchmark:** Benchmarks `BroadcastHashJoin`, `SortMergeJoin`, and `ShuffledHashJoin` with physical plan verification and exchange counts.
13. **Small Files Problem:** Generates a fragmented Delta table, compacts via `DeltaTable.optimize().executeCompaction()`, reclaims unreferenced files via `VACUUM`, and compares file counts/read latencies.
14. **Idempotent Job Re-execution:** Verifies identical repeated runs (`replaceWhere` in Bronze, `MERGE` in Silver, atomic overwrite in Gold) and clean recovery after a simulated mid-pipeline failure.

### Run Azurite & Pipeline Demo

```bash
# Terminal 1: start Azurite Blob service
azurite-blob --silent --location .azurite --blobHost 127.0.0.1 --blobPort 10000

# Terminal 2: generate CSV/Parquet, upload to raw/bronze, and read back via SDK
.venv/bin/python -m ingestion.files.pipeline_demo

# Or run the Managed Identity + DefaultAzureCredential + Key Vault + 403 demo
.venv/bin/python -m ingestion.files.adls_keyvault_auth_demo

# Or run the Mock ADF Incremental Load + Watermark + Retry + Logging demo
.venv/bin/python -m orchestration.adf_pipeline_runner
```

### Run Automated Tests (starts Azurite automatically)

```bash
.venv/bin/python -m pytest -v tests/
```

## SQL Queries & Warehouse DDL

- **Ingestion SQL (`ingestion/database/sql/<domain>/*.sql`):** Grouped into `schema/`, `source/`, `incremental/`, `watermark/`, and `logging/`, loaded via `load_sql()` in [sql_loader.py](ingestion/database/sql_loader.py).
- **Warehouse DDL (`warehouse/sql/*.sql`):** Azure Synapse Dedicated SQL Pool T-SQL Star Schema (`stg`, `dwh`, `mart`), SCD Type 2 `dwh.dim_customer`, partitioned `HASH(customer_id)` `dwh.fact_orders`, Gold marts aligned with `processing/gold/aggregate_gold.py`, semantic views, and optimizer statistics.

Run local Synapse DDL policy, test data loader, SCD1/SCD2, execution plans, & before/after index benchmark (no Azure Synapse workspace required):

```bash
.venv/bin/python -m warehouse.warehouse_demo
.venv/bin/python -m warehouse.benchmark
.venv/bin/python -m pytest -v tests/test_warehouse_ddl.py
```

Architectural comparison (Local DWH vs Azure Synapse vs Microsoft Fabric): [ARCHITECTURE_COMPARISON.md](warehouse/ARCHITECTURE_COMPARISON.md).

## CI/CD, Observability, Data Quality, Cost Budget & Recovery

### Terraform Modularity, Dev/Prod Configs & Validation

- **Modules (`infrastructure/modules/`):** `resource-group`, `identity`, `storage`, `key-vault`, `data-factory`, `monitoring` (Log Analytics + Azure Monitor Action Group), and `cost-budget` (`azurerm_consumption_budget_resource_group`).
- **Environments:**
  - `dev` (`dev.tfvars`): `LRS` replication, 30-day log retention, 1 GB/day quota, `\$50/month` budget, `adf_copy_retry_count = 2`, Key Vault soft-delete 7d.
  - `prod` (`prod.tfvars`): `GRS` replication, 90-day log retention, 10 GB/day quota, `\$500/month` budget, `adf_copy_retry_count = 5`, `shared_access_key_enabled = false`, Key Vault purge protection + 90d soft-delete.
  - `mock` (`dev.tfvars` / `prod.tfvars`): Local `terraform_data` mirror for offline `plan`/`apply`/`destroy` verification.
- **Validation & CI:** Run `./scripts/validate-terraform.sh` locally; `.github/workflows/terraform.yml` runs `terraform fmt -check`, `terraform validate` (`dev`/`prod`/`mock`), `terraform plan` on `mock` (`dev` & `prod` profiles), and conditional Azure `plan`.

### Python Tests, Linting & Formatting

```bash
# Lint & format checks (Ruff, configured in pyproject.toml)
.venv/bin/ruff check .
.venv/bin/ruff format --check .

# Run automated Pytest suite (unit, data quality, monitoring, cost, recovery)
.venv/bin/pytest -v \
  --ignore=tests/test_spark_docker_env.py \
  --ignore=tests/test_storage_azurite.py \
  --ignore=tests/test_spark_processing.py
```

Automated in `.github/workflows/python-ci.yml`.

### Centralized Logging, Error Notifications, Data Quality & Cost Budget

```bash
# Check mock Azure consumption against Dev ($50) and Prod ($500) Cost Budgets
.venv/bin/python -m monitoring.cost_monitor
./scripts/mock-az.sh consumption budget show -g rg-inno-dev

# Run pipeline failure injection, error notification & clean recovery demo (mock mode)
.venv/bin/python -m orchestration.recovery_demo
```

- **Centralized Logging ([logging_config.py](monitoring/logging_config.py)):** Structured JSON logs with `run_id`, `pipeline_name`, and `table_name` correlation written to rotating `logs/platform.jsonl`.
- **Error Notifications ([notifications.py](monitoring/notifications.py)):** `AlertDispatcher` with severity filtering, `WebhookNotificationChannel`, and local `MockNotificationChannel` (`.mock_monitoring/alerts.jsonl`) wired into `adf_pipeline_runner.py`, `data_quality.py`, and `cost_monitor.py`.
- **Data Quality ([data_quality.py](monitoring/data_quality.py)):** Schema, row count, not-null, uniqueness, value range, allowed-set, and referential integrity checks (`tests/test_data_quality.py`).
