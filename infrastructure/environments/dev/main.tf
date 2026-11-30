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

module "monitoring" {
  source              = "../../modules/monitoring"
  name                = "log-inno-dev"
  resource_group_name = module.rg.name
  location            = module.rg.location
}
