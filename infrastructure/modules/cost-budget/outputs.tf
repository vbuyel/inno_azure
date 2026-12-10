output "id" {
  description = "Consumption budget resource ID"
  value       = azurerm_consumption_budget_resource_group.this.id
}

output "name" {
  description = "Consumption budget name"
  value       = azurerm_consumption_budget_resource_group.this.name
}

output "amount" {
  description = "Configured budget limit"
  value       = azurerm_consumption_budget_resource_group.this.amount
}

output "time_grain" {
  description = "Budget evaluation time grain"
  value       = azurerm_consumption_budget_resource_group.this.time_grain
}
