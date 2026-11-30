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
