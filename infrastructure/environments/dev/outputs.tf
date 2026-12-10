output "resource_group_id" {
  value = module.rg.id
}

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

output "data_factory_id" {
  value = module.data_factory.id
}

output "data_factory_name" {
  value = module.data_factory.name
}

output "adf_linked_service_name" {
  value = module.data_factory.linked_service_name
}

output "adf_pipeline_name" {
  value = module.data_factory.pipeline_name
}

output "log_analytics_workspace_id" {
  value = module.monitoring.id
}

output "alert_action_group_id" {
  value = module.monitoring.action_group_id
}

output "cost_budget_id" {
  value = module.cost_budget.id
}

output "cost_budget_amount" {
  value = module.cost_budget.amount
}
