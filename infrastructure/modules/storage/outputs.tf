output "id" {
  value = azurerm_storage_account.this.id
}

output "name" {
  value = azurerm_storage_account.this.name
}

output "primary_blob_endpoint" {
  value = azurerm_storage_account.this.primary_blob_endpoint
}

output "primary_dfs_endpoint" {
  value = azurerm_storage_account.this.primary_dfs_endpoint
}

output "is_hns_enabled" {
  value = azurerm_storage_account.this.is_hns_enabled
}

output "containers" {
  value = keys(azurerm_storage_data_lake_gen2_filesystem.this)
}
