variable "name" {
  description = "Mock Resource Group name"
  type        = string
  default     = "rg-inno-mock"
}

variable "location" {
  description = "Mock Azure region"
  type        = string
  default     = "westeurope"
}

variable "storage_account_name" {
  description = "Mock Storage Account name"
  type        = string
  default     = "stinnoazuremock"
}

variable "key_vault_name" {
  description = "Mock Key Vault name"
  type        = string
  default     = "kv-inno-mock"
}

variable "test_secret_value" {
  description = "Mock Key Vault test secret value"
  type        = string
  sensitive   = true
  default     = "inno-azure-mock-secret-value"
}

variable "is_hns_enabled" {
  description = "Mock Hierarchical Namespace (ADLS Gen2) flag"
  type        = bool
  default     = true
}

variable "containers" {
  description = "Mock containers to provision"
  type        = list(string)
  default     = ["raw", "bronze", "silver", "gold"]
}

variable "data_factory_name" {
  description = "Mock Azure Data Factory name"
  type        = string
  default     = "adf-inno-mock"
}

variable "adf_tables" {
  description = "Default tables for mock ADF ForEach Copy Pipeline"
  type        = list(string)
  default     = ["orders", "customers", "products"]
}

variable "adf_copy_retry_count" {
  description = "Retry count for mock ADF Copy activity"
  type        = number
  default     = 3
}
