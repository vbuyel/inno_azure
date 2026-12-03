variable "name" {
  description = "Azure Data Factory name (globally unique)"
  type        = string
}

variable "resource_group_name" {
  description = "Resource group name"
  type        = string
}

variable "location" {
  description = "Azure region"
  type        = string
}

variable "managed_identity_id" {
  description = "User-Assigned Managed Identity resource ID"
  type        = string
}

variable "storage_dfs_endpoint" {
  description = "ADLS Gen2 primary DFS endpoint URL"
  type        = string
}

variable "linked_service_name" {
  description = "ADF Linked Service name for ADLS Gen2"
  type        = string
  default     = "ls_adls_inno"
}

variable "pipeline_name" {
  description = "ADF Copy Pipeline name"
  type        = string
  default     = "pl_incremental_copy_to_bronze"
}

variable "default_tables" {
  description = "Default list of tables for ForEach copy pipeline"
  type        = list(string)
  default     = ["orders", "customers", "products"]
}

variable "copy_retry_count" {
  description = "Number of retries on Copy activity failure"
  type        = number
  default     = 3
}

variable "copy_retry_interval_seconds" {
  description = "Retry interval in seconds for Copy activity"
  type        = number
  default     = 30
}

variable "tags" {
  description = "Resource tags"
  type        = map(string)
  default     = {}
}
