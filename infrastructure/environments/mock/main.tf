terraform {
  required_version = ">= 1.4.0"
}

locals {
  subscription_id    = "00000000-0000-0000-0000-000000000000"
  tenant_id          = "00000000-0000-0000-0000-000000000001"
  resource_id        = "/subscriptions/${local.subscription_id}/resourceGroups/${var.name}"
  storage_account_id = "${local.resource_id}/providers/Microsoft.Storage/storageAccounts/${var.storage_account_name}"
  key_vault_id       = "${local.resource_id}/providers/Microsoft.KeyVault/vaults/${var.key_vault_name}"
  data_factory_id    = "${local.resource_id}/providers/Microsoft.DataFactory/factories/${var.data_factory_name}"

  mock_identities = {
    pipeline_contributor = {
      principal_id         = terraform_data.managed_identity.output.principal_id
      role_definition_name = "Storage Blob Data Contributor"
      scope                = local.storage_account_id
    }
    analyst_reader = {
      principal_id         = "22222222-2222-2222-2222-222222222222"
      role_definition_name = "Storage Blob Data Reader"
      scope                = "${local.storage_account_id}/blobServices/default/containers/gold"
    }
    admin_owner = {
      principal_id         = "33333333-3333-3333-3333-333333333333"
      role_definition_name = "Storage Blob Data Owner"
      scope                = local.storage_account_id
    }
  }

  mock_kv_rbac = {
    pipeline_secrets_user = {
      principal_id         = terraform_data.managed_identity.output.principal_id
      role_definition_name = "Key Vault Secrets User"
      scope                = local.key_vault_id
    }
  }

  mock_lifecycle_rules = [
    {
      name         = "raw-lifecycle"
      prefix_match = ["raw/"]
      cool_days    = 30
      archive_days = 90
      delete_days  = 365
    },
    {
      name         = "bronze-lifecycle"
      prefix_match = ["bronze/"]
      cool_days    = 60
      archive_days = 180
      delete_days  = null
    },
    {
      name         = "silver-gold-lifecycle"
      prefix_match = ["silver/", "gold/"]
      cool_days    = 90
      archive_days = null
      delete_days  = null
    },
  ]
}

# Эмуляция azurerm_resource_group: смена location приводит к пересозданию ресурса (-/+),
# как и в реальном Azure.
resource "terraform_data" "resource_group" {
  input = {
    name     = var.name
    location = var.location
    id       = local.resource_id
  }

  triggers_replace = [
    var.name,
    var.location,
  ]
}

# Эмуляция azurerm_storage_account с Hierarchical Namespace (ADLS Gen2)
resource "terraform_data" "storage_account" {
  input = {
    id                    = local.storage_account_id
    name                  = var.storage_account_name
    resource_group_name   = terraform_data.resource_group.output.name
    location              = terraform_data.resource_group.output.location
    account_kind          = "StorageV2"
    account_tier          = "Standard"
    replication_type      = var.account_replication_type
    is_hns_enabled        = var.is_hns_enabled
    primary_blob_endpoint = "https://${var.storage_account_name}.blob.core.windows.net/"
    primary_dfs_endpoint  = "https://${var.storage_account_name}.dfs.core.windows.net/"
  }

  triggers_replace = [
    var.storage_account_name,
    var.location,
    var.is_hns_enabled,
  ]
}

# Эмуляция ADLS Gen2 контейнеров и POSIX ACL
resource "terraform_data" "storage_containers" {
  for_each = toset(var.containers)

  input = {
    name               = each.value
    storage_account_id = terraform_data.storage_account.output.id
    acl = [
      "user::rwx",
      "group::r-x",
      "other::---",
      "default:user::rwx",
      "default:group::r-x",
      "default:other::---",
    ]
  }
}

# Эмуляция RBAC role assignments
resource "terraform_data" "rbac_assignments" {
  for_each = local.mock_identities

  input = {
    principal_id         = each.value.principal_id
    role_definition_name = each.value.role_definition_name
    scope                = each.value.scope
  }
}

# Эмуляция azurerm_storage_management_policy
resource "terraform_data" "lifecycle_policy" {
  input = {
    storage_account_id = terraform_data.storage_account.output.id
    rules              = local.mock_lifecycle_rules
  }
}

# Эмуляция azurerm_user_assigned_identity (основная identity с правами)
resource "terraform_data" "managed_identity" {
  input = {
    id                  = "${local.resource_id}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-inno-mock"
    name                = "id-inno-mock"
    resource_group_name = terraform_data.resource_group.output.name
    location            = terraform_data.resource_group.output.location
    principal_id        = "11111111-1111-1111-1111-111111111111"
    client_id           = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
  }

  triggers_replace = [
    var.location,
  ]
}

# Эмуляция azurerm_user_assigned_identity без RBAC-прав (для воспроизведения 403 Forbidden)
resource "terraform_data" "unauthorized_identity" {
  input = {
    id                  = "${local.resource_id}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-inno-mock-unauth"
    name                = "id-inno-mock-unauth"
    resource_group_name = terraform_data.resource_group.output.name
    location            = terraform_data.resource_group.output.location
    principal_id        = "99999999-9999-9999-9999-999999999999"
    client_id           = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
  }

  triggers_replace = [
    var.location,
  ]
}

# Эмуляция azurerm_key_vault (с включённой RBAC-авторизацией)
resource "terraform_data" "key_vault" {
  input = {
    id                         = local.key_vault_id
    name                       = var.key_vault_name
    resource_group_name        = terraform_data.resource_group.output.name
    location                   = terraform_data.resource_group.output.location
    tenant_id                  = local.tenant_id
    sku_name                   = "standard"
    rbac_authorization_enabled = true
    vault_uri                  = "https://${var.key_vault_name}.vault.azure.net/"
  }

  triggers_replace = [
    var.key_vault_name,
    var.location,
  ]
}

# Эмуляция RBAC role assignments на Key Vault
resource "terraform_data" "key_vault_rbac" {
  for_each = local.mock_kv_rbac

  input = {
    principal_id         = each.value.principal_id
    role_definition_name = each.value.role_definition_name
    scope                = each.value.scope
  }
}

# Эмуляция azurerm_key_vault_secret
resource "terraform_data" "key_vault_secrets" {
  for_each = {
    "test-secret" = var.test_secret_value
  }

  input = {
    id           = "${local.key_vault_id}/secrets/${each.key}"
    name         = each.key
    key_vault_id = terraform_data.key_vault.output.id
    value_sha256 = sha256(each.value)
  }
}

# Эмуляция azurerm_data_factory
resource "terraform_data" "data_factory" {
  input = {
    id                  = local.data_factory_id
    name                = var.data_factory_name
    resource_group_name = terraform_data.resource_group.output.name
    location            = terraform_data.resource_group.output.location
    identity = {
      type         = "UserAssigned"
      identity_ids = [terraform_data.managed_identity.output.id]
    }
  }

  triggers_replace = [
    var.data_factory_name,
    var.location,
  ]
}

# Эмуляция azurerm_data_factory_linked_service_data_lake_storage_gen2
resource "terraform_data" "adf_linked_service_storage" {
  input = {
    id                   = "${local.data_factory_id}/linkedservices/ls_adls_inno"
    name                 = "ls_adls_inno"
    data_factory_id      = terraform_data.data_factory.output.id
    url                  = terraform_data.storage_account.output.primary_dfs_endpoint
    use_managed_identity = true
  }
}

# Эмуляция параметризованных датасетов ADF (source CSV / sink Parquet)
resource "terraform_data" "adf_datasets" {
  for_each = {
    source_raw = {
      name   = "ds_adls_raw_csv"
      format = "DelimitedText"
      parameters = {
        container   = "raw"
        folder_path = "incoming"
        file_name   = "data.csv"
      }
    }
    sink_bronze = {
      name   = "ds_adls_bronze_parquet"
      format = "Parquet"
      parameters = {
        container   = "bronze"
        folder_path = "tables"
        file_name   = "part-000.parquet"
      }
    }
  }

  input = {
    id                  = "${local.data_factory_id}/datasets/${each.value.name}"
    name                = each.value.name
    data_factory_id     = terraform_data.data_factory.output.id
    linked_service_name = terraform_data.adf_linked_service_storage.output.name
    format              = each.value.format
    parameters          = each.value.parameters
  }
}

# Эмуляция azurerm_data_factory_pipeline (ForEach + Copy + Retry + Error Handling)
resource "terraform_data" "adf_copy_pipeline" {
  input = {
    id              = "${local.data_factory_id}/pipelines/pl_incremental_copy_to_bronze"
    name            = "pl_incremental_copy_to_bronze"
    data_factory_id = terraform_data.data_factory.output.id
    parameters = {
      tables           = var.adf_tables
      source_container = "raw"
      sink_container   = "bronze"
      watermark_table  = "etl_watermarks"
      logging_table    = "etl_pipeline_logs"
      max_retries      = var.adf_copy_retry_count
    }
    activities = {
      foreach = {
        name          = "ForEachTables"
        items         = "@json(pipeline().parameters.tables)"
        is_sequential = false
        batch_count   = 4
        copy_activity = {
          name                   = "CopyTableToBronze"
          retry                  = var.adf_copy_retry_count
          retry_interval_seconds = 30
          source_dataset         = terraform_data.adf_datasets["source_raw"].output.name
          sink_dataset           = terraform_data.adf_datasets["sink_bronze"].output.name
        }
        error_handling = {
          on_success = "LogCopySuccess"
          on_failure = "LogCopyFailure"
        }
      }
    }
  }
}

# Эмуляция azurerm_log_analytics_workspace (централизованное логирование)
resource "terraform_data" "log_analytics" {
  input = {
    id                  = "${local.resource_id}/providers/Microsoft.OperationalInsights/workspaces/log-inno-${var.environment}"
    name                = "log-inno-${var.environment}"
    resource_group_name = terraform_data.resource_group.output.name
    location            = terraform_data.resource_group.output.location
    sku                 = "PerGB2018"
    retention_in_days   = var.log_retention_days
  }
}

# Эмуляция azurerm_monitor_action_group (уведомления об ошибках и бюджете)
resource "terraform_data" "alert_action_group" {
  input = {
    id                  = "${local.resource_id}/providers/Microsoft.Insights/actionGroups/ag-inno-${var.environment}-alerts"
    name                = "ag-inno-${var.environment}-alerts"
    resource_group_name = terraform_data.resource_group.output.name
    contact_emails      = var.budget_contact_emails
  }
}

# Эмуляция azurerm_consumption_budget_resource_group (Cost Budget)
resource "terraform_data" "cost_budget" {
  input = {
    id                = "${local.resource_id}/providers/Microsoft.Consumption/budgets/budget-inno-${var.environment}"
    name              = "budget-inno-${var.environment}"
    resource_group_id = terraform_data.resource_group.output.id
    amount            = var.monthly_budget_amount
    time_grain        = "Monthly"
    contact_emails    = var.budget_contact_emails
    contact_groups    = [terraform_data.alert_action_group.output.id]
    notifications = [
      { threshold = 50, operator = "GreaterThan", threshold_type = "Actual" },
      { threshold = 80, operator = "GreaterThan", threshold_type = "Actual" },
      { threshold = 100, operator = "GreaterThan", threshold_type = "Forecasted" },
    ]
  }
}
