output "id" {
  description = "Mock Resource Group ID"
  value       = terraform_data.resource_group.output.id
}

output "location" {
  description = "Mock Resource Group location"
  value       = terraform_data.resource_group.output.location
}

output "name" {
  description = "Mock Resource Group name"
  value       = terraform_data.resource_group.output.name
}

output "storage_account_id" {
  description = "Mock Storage Account ID"
  value       = terraform_data.storage_account.output.id
}

output "storage_account_name" {
  description = "Mock Storage Account name"
  value       = terraform_data.storage_account.output.name
}

output "is_hns_enabled" {
  description = "Mock Hierarchical Namespace enabled"
  value       = terraform_data.storage_account.output.is_hns_enabled
}

output "containers" {
  description = "Mock Storage containers"
  value       = keys(terraform_data.storage_containers)
}

output "rbac_assignments" {
  description = "Mock RBAC assignments"
  value       = { for k, v in terraform_data.rbac_assignments : k => v.output }
}

output "lifecycle_rules" {
  description = "Mock lifecycle policy rules"
  value       = terraform_data.lifecycle_policy.output.rules
}

output "managed_identity" {
  description = "Mock User-Assigned Managed Identity (authorized)"
  value       = terraform_data.managed_identity.output
}

output "unauthorized_identity" {
  description = "Mock User-Assigned Managed Identity (without RBAC permissions)"
  value       = terraform_data.unauthorized_identity.output
}

output "key_vault" {
  description = "Mock Key Vault"
  value       = terraform_data.key_vault.output
}

output "key_vault_rbac" {
  description = "Mock Key Vault RBAC assignments"
  value       = { for k, v in terraform_data.key_vault_rbac : k => v.output }
}

output "key_vault_secret_names" {
  description = "Mock Key Vault secret names"
  value       = keys(terraform_data.key_vault_secrets)
}

output "data_factory" {
  description = "Mock Azure Data Factory"
  value       = terraform_data.data_factory.output
}

output "adf_linked_service_storage" {
  description = "Mock ADF Linked Service for ADLS Gen2"
  value       = terraform_data.adf_linked_service_storage.output
}

output "adf_datasets" {
  description = "Mock ADF parameterized datasets"
  value       = { for k, v in terraform_data.adf_datasets : k => v.output }
}

output "adf_copy_pipeline" {
  description = "Mock ADF Copy Pipeline with ForEach, parameters, retry, and error handling"
  value       = terraform_data.adf_copy_pipeline.output
}

output "log_analytics" {
  description = "Mock Log Analytics Workspace for centralized logging"
  value       = terraform_data.log_analytics.output
}

output "alert_action_group" {
  description = "Mock Azure Monitor Action Group for error and budget notifications"
  value       = terraform_data.alert_action_group.output
}

output "cost_budget" {
  description = "Mock Azure Consumption Budget configuration"
  value       = terraform_data.cost_budget.output
}
