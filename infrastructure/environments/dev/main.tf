data "azurerm_client_config" "current" {}

locals {
  common_tags = merge(
    {
      environment = var.environment
      project     = "inno-azure"
      managed_by  = "terraform"
    },
    var.tags,
  )
}

module "rg" {
  source   = "../../modules/resource-group"
  name     = var.resource_group_name
  location = var.location
  tags     = local.common_tags
}

module "identity" {
  source              = "../../modules/identity"
  name                = "id-inno-${var.environment}"
  resource_group_name = module.rg.name
  location            = module.rg.location
  tags                = local.common_tags
}

module "unauthorized_identity" {
  source              = "../../modules/identity"
  name                = "id-inno-${var.environment}-unauth"
  resource_group_name = module.rg.name
  location            = module.rg.location
  tags                = local.common_tags
}

module "storage" {
  source                    = "../../modules/storage"
  resource_group_name       = module.rg.name
  location                  = module.rg.location
  storage_account_name      = var.storage_account_name
  account_replication_type  = var.account_replication_type
  is_hns_enabled            = true
  shared_access_key_enabled = var.shared_access_key_enabled
  containers                = ["raw", "bronze", "silver", "gold"]
  tags                      = local.common_tags

  rbac_assignments = {
    pipeline_contributor = {
      principal_id         = module.identity.principal_id
      role_definition_name = "Storage Blob Data Contributor"
    }
  }
}

module "key_vault" {
  source                     = "../../modules/key-vault"
  name                       = var.key_vault_name
  resource_group_name        = module.rg.name
  location                   = module.rg.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  soft_delete_retention_days = var.key_vault_soft_delete_days
  purge_protection_enabled   = var.key_vault_purge_protection
  tags                       = local.common_tags

  rbac_assignments = {
    pipeline_secrets_user = {
      principal_id         = module.identity.principal_id
      role_definition_name = "Key Vault Secrets User"
    }
    terraform_secrets_officer = {
      principal_id         = data.azurerm_client_config.current.object_id
      role_definition_name = "Key Vault Secrets Officer"
    }
  }

  secrets = {
    "test-secret" = var.test_secret_value
  }
}

module "monitoring" {
  source                  = "../../modules/monitoring"
  name                    = "log-inno-${var.environment}"
  resource_group_name     = module.rg.name
  location                = module.rg.location
  retention_in_days       = var.log_retention_days
  daily_quota_gb          = var.log_daily_quota_gb
  action_group_name       = "ag-inno-${var.environment}-alerts"
  action_group_short_name = "innodev"
  alert_email_receivers   = var.alert_email_receivers
  alert_webhook_url       = var.alert_webhook_url
  tags                    = local.common_tags
}

module "data_factory" {
  source               = "../../modules/data-factory"
  name                 = var.data_factory_name
  resource_group_name  = module.rg.name
  location             = module.rg.location
  managed_identity_id  = module.identity.id
  storage_dfs_endpoint = module.storage.primary_dfs_endpoint
  copy_retry_count     = var.adf_copy_retry_count
  tags                 = local.common_tags
}

module "cost_budget" {
  source            = "../../modules/cost-budget"
  name              = "budget-inno-${var.environment}"
  resource_group_id = module.rg.id
  amount            = var.monthly_budget_amount
  time_grain        = "Monthly"
  contact_emails    = var.budget_contact_emails
  contact_groups    = [module.monitoring.action_group_id]
}
