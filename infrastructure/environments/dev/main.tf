data "azurerm_client_config" "current" {}

module "rg" {
  source   = "../../modules/resource-group"
  name     = "rg-inno-dev"
  location = var.location
}

module "identity" {
  source              = "../../modules/identity"
  name                = "id-inno-dev"
  resource_group_name = module.rg.name
  location            = module.rg.location
}

module "unauthorized_identity" {
  source              = "../../modules/identity"
  name                = "id-inno-dev-unauth"
  resource_group_name = module.rg.name
  location            = module.rg.location
}

module "storage" {
  source               = "../../modules/storage"
  resource_group_name  = module.rg.name
  location             = module.rg.location
  storage_account_name = var.storage_account_name
  is_hns_enabled       = true
  containers           = ["raw", "bronze", "silver", "gold"]

  rbac_assignments = {
    pipeline_contributor = {
      principal_id         = module.identity.principal_id
      role_definition_name = "Storage Blob Data Contributor"
    }
  }
}

module "key_vault" {
  source              = "../../modules/key-vault"
  name                = var.key_vault_name
  resource_group_name = module.rg.name
  location            = module.rg.location
  tenant_id           = data.azurerm_client_config.current.tenant_id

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
  source              = "../../modules/monitoring"
  name                = "log-inno-dev"
  resource_group_name = module.rg.name
  location            = module.rg.location
}

module "data_factory" {
  source               = "../../modules/data-factory"
  name                 = var.data_factory_name
  resource_group_name  = module.rg.name
  location             = module.rg.location
  managed_identity_id  = module.identity.id
  storage_dfs_endpoint = module.storage.primary_dfs_endpoint
}
