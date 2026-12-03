output "id" {
  value = azurerm_data_factory.this.id
}

output "name" {
  value = azurerm_data_factory.this.name
}

output "linked_service_name" {
  value = azurerm_data_factory_linked_service_data_lake_storage_gen2.adls.name
}

output "pipeline_name" {
  value = azurerm_data_factory_pipeline.incremental_copy.name
}
