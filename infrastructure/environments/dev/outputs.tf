output "resource_group_name" {
  value = module.rg.name
}

output "identity_id" {
  value = module.identity.id
}

output "identity_principal_id" {
  value = module.identity.principal_id
}

output "identity_client_id" {
  value = module.identity.client_id
}

output "unauthorized_identity_principal_id" {
  value = module.unauthorized_identity.principal_id
}

output "unauthorized_identity_client_id" {
  value = module.unauthorized_identity.client_id
}

output "storage_account_primary_blob_endpoint" {
  value = module.storage.primary_blob_endpoint
}

output "storage_account_primary_dfs_endpoint" {
  value = module.storage.primary_dfs_endpoint
}

output "key_vault_id" {
  value = module.key_vault.id
}

output "key_vault_uri" {
  value = module.key_vault.vault_uri
}
