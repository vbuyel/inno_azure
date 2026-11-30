terraform {
  required_version = ">= 1.4.0"
}

locals {
  subscription_id    = "00000000-0000-0000-0000-000000000000"
  resource_id        = "/subscriptions/${local.subscription_id}/resourceGroups/${var.name}"
  storage_account_id = "${local.resource_id}/providers/Microsoft.Storage/storageAccounts/${var.storage_account_name}"

  mock_identities = {
    pipeline_contributor = {
      principal_id         = "11111111-1111-1111-1111-111111111111"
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
    replication_type      = "LRS"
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
