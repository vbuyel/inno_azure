resource "azurerm_storage_account" "this" {
  name                      = var.storage_account_name
  resource_group_name       = var.resource_group_name
  location                  = var.location
  account_tier              = "Standard"
  account_replication_type  = var.account_replication_type
  account_kind              = "StorageV2"
  is_hns_enabled            = var.is_hns_enabled
  min_tls_version           = "TLS1_2"
  shared_access_key_enabled = var.shared_access_key_enabled
  tags                      = var.tags
}

resource "azurerm_storage_data_lake_gen2_filesystem" "this" {
  for_each           = toset(var.containers)
  name               = each.value
  storage_account_id = azurerm_storage_account.this.id

  dynamic "ace" {
    for_each = var.default_container_aces
    content {
      scope       = ace.value.scope
      type        = ace.value.type
      id          = ace.value.id
      permissions = ace.value.permissions
    }
  }
}

resource "azurerm_role_assignment" "storage_roles" {
  for_each = var.rbac_assignments

  scope = each.value.container_name != null ? (
    "${azurerm_storage_account.this.id}/blobServices/default/containers/${each.value.container_name}"
  ) : azurerm_storage_account.this.id
  role_definition_name = each.value.role_definition_name
  principal_id         = each.value.principal_id
}

resource "azurerm_storage_management_policy" "this" {
  count              = length(var.lifecycle_rules) > 0 ? 1 : 0
  storage_account_id = azurerm_storage_account.this.id

  dynamic "rule" {
    for_each = var.lifecycle_rules
    content {
      name    = rule.value.name
      enabled = true

      filters {
        prefix_match = rule.value.prefix_match
        blob_types   = ["blockBlob"]
      }

      actions {
        base_blob {
          tier_to_cool_after_days_since_modification_greater_than    = rule.value.tier_to_cool_after_days_since_modification
          tier_to_archive_after_days_since_modification_greater_than = rule.value.tier_to_archive_after_days_since_modification
          delete_after_days_since_modification_greater_than          = rule.value.delete_after_days_since_modification
        }
        snapshot {
          delete_after_days_since_creation_greater_than = rule.value.snapshot_delete_after_days_since_creation
        }
      }
    }
  }
}
