# inno_azure

Azure data platform project using Terraform (ADLS Gen2 with Hierarchical Namespace, Medallion containers `raw` / `bronze` / `silver` / `gold`, RBAC, POSIX ACLs, lifecycle policies) and Python SDK tooling tested locally against Azurite.

```text
inno_azure/
├── AGENTS.md
├── requirements.txt
├── infrastructure/
│   ├── modules/
│   │   ├── resource-group/
│   │   ├── storage/          # ADLS Gen2 (is_hns_enabled=true), containers, RBAC, ACL, lifecycle
│   │   ├── identity/         # User-Assigned Managed Identity
│   │   ├── key-vault/        # Azure Key Vault (RBAC-enabled) + secrets
│   │   ├── data-factory/     # ADF, ADLS Gen2 Linked Service, Datasets, ForEach Copy Pipeline
│   │   └── monitoring/
│   └── environments/
│       ├── dev/
│       ├── mock/             # Local terraform_data mock (no Azure subscription needed)
│       └── prod/
├── scripts/
│   └── mock-az.sh            # Local Azure CLI mock (RG, token, Key Vault)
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
│   ├── bronze/
│   ├── silver/
│   └── gold/
├── orchestration/
│   └── adf_pipeline_runner.py        # Mock ADF Copy Pipeline (ForEach, Watermark, Retry, Logging)
├── warehouse/
├── tests/
│   ├── test_adf_incremental_pipeline.py
│   ├── test_sql_queries.py
│   ├── test_storage_azurite.py
│   └── test_identity_keyvault.py
├── monitoring/
├── .github/workflows/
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
uv venv .venv
uv pip install -r requirements.txt --python .venv/bin/python
npm install -g azurite
```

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

## SQL Queries

All SQL statements live in `ingestion/database/sql/<domain>/*.sql` (grouped into `schema/`, `source/`, `incremental/`, `watermark/`, and `logging/`) and are loaded via `load_sql()` in [sql_loader.py](ingestion/database/sql_loader.py). Schema DDL scripts under `schema/` are executed in sorted filename order.
