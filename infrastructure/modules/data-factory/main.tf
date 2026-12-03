resource "azurerm_data_factory" "this" {
  name                = var.name
  location            = var.location
  resource_group_name = var.resource_group_name

  identity {
    type         = "UserAssigned"
    identity_ids = [var.managed_identity_id]
  }

  tags = var.tags
}

resource "azurerm_data_factory_linked_service_data_lake_storage_gen2" "adls" {
  name                 = var.linked_service_name
  data_factory_id      = azurerm_data_factory.this.id
  url                  = var.storage_dfs_endpoint
  use_managed_identity = true
}

resource "azurerm_data_factory_dataset_delimited_text" "source_raw" {
  name                = "ds_adls_raw_csv"
  data_factory_id     = azurerm_data_factory.this.id
  linked_service_name = azurerm_data_factory_linked_service_data_lake_storage_gen2.adls.name

  azure_blob_fs_location {
    file_system = "@dataset().container"
    path        = "@dataset().folder_path"
    filename    = "@dataset().file_name"
  }

  column_delimiter    = ","
  row_delimiter       = "\n"
  first_row_as_header = true

  parameters = {
    container   = "raw"
    folder_path = "incoming"
    file_name   = "data.csv"
  }
}

resource "azurerm_data_factory_dataset_parquet" "sink_bronze" {
  name                = "ds_adls_bronze_parquet"
  data_factory_id     = azurerm_data_factory.this.id
  linked_service_name = azurerm_data_factory_linked_service_data_lake_storage_gen2.adls.name

  azure_blob_fs_location {
    file_system = "@dataset().container"
    path        = "@dataset().folder_path"
    filename    = "@dataset().file_name"
  }

  compression_codec = "snappy"

  parameters = {
    container   = "bronze"
    folder_path = "tables"
    file_name   = "part-000.parquet"
  }
}

resource "azurerm_data_factory_pipeline" "incremental_copy" {
  name            = var.pipeline_name
  data_factory_id = azurerm_data_factory.this.id

  parameters = {
    tables           = jsonencode(var.default_tables)
    source_container = "raw"
    sink_container   = "bronze"
    watermark_table  = "etl_watermarks"
    logging_table    = "etl_pipeline_logs"
    max_retries      = tostring(var.copy_retry_count)
  }

  activities_json = jsonencode([
    {
      name = "ForEachTables"
      type = "ForEach"
      typeProperties = {
        isSequential = false
        batchCount   = 4
        items = {
          value = "@json(pipeline().parameters.tables)"
          type  = "Expression"
        }
        activities = [
          {
            name = "CopyTableToBronze"
            type = "Copy"
            policy = {
              timeout                = "0.02:00:00"
              retry                  = var.copy_retry_count
              retryIntervalInSeconds = var.copy_retry_interval_seconds
              secureOutput           = false
              secureInput            = false
            }
            typeProperties = {
              source = {
                type = "DelimitedTextSource"
              }
              sink = {
                type = "ParquetSink"
              }
            }
            inputs = [
              {
                referenceName = azurerm_data_factory_dataset_delimited_text.source_raw.name
                type          = "DatasetReference"
                parameters = {
                  container   = "@pipeline().parameters.source_container"
                  folder_path = "@item()"
                  file_name   = "@concat(item(), '.csv')"
                }
              }
            ]
            outputs = [
              {
                referenceName = azurerm_data_factory_dataset_parquet.sink_bronze.name
                type          = "DatasetReference"
                parameters = {
                  container   = "@pipeline().parameters.sink_container"
                  folder_path = "@item()"
                  file_name   = "@concat(item(), '_', pipeline().RunId, '.parquet')"
                }
              }
            ]
          },
          {
            name = "LogCopySuccess"
            type = "SetVariable"
            dependsOn = [
              {
                activity             = "CopyTableToBronze"
                dependencyConditions = ["Succeeded"]
              }
            ]
            typeProperties = {
              variableName = "last_success_table"
              value        = "@string(item())"
            }
          },
          {
            name = "LogCopyFailure"
            type = "SetVariable"
            dependsOn = [
              {
                activity             = "CopyTableToBronze"
                dependencyConditions = ["Failed"]
              }
            ]
            typeProperties = {
              variableName = "last_failed_table"
              value        = "@concat(string(item()), ': ', activity('CopyTableToBronze').error.message)"
            }
          }
        ]
      }
    }
  ])

  variables = {
    last_success_table = ""
    last_failed_table  = ""
  }
}
