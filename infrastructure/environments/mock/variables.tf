variable "environment" {
  description = "Simulated environment profile (mock, dev, prod)"
  type        = string
  default     = "mock"

  validation {
    condition     = contains(["mock", "dev", "prod"], var.environment)
    error_message = "environment must be one of mock, dev, prod."
  }
}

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

  validation {
    condition     = var.adf_copy_retry_count >= 1 && var.adf_copy_retry_count <= 10
    error_message = "adf_copy_retry_count must be between 1 and 10."
  }
}

variable "account_replication_type" {
  description = "Mock storage replication tier"
  type        = string
  default     = "LRS"

  validation {
    condition     = contains(["LRS", "GRS", "RAGRS", "ZRS", "GZRS"], var.account_replication_type)
    error_message = "account_replication_type must be one of LRS, GRS, RAGRS, ZRS, GZRS."
  }
}

variable "log_retention_days" {
  description = "Mock Log Analytics retention period in days"
  type        = number
  default     = 30

  validation {
    condition     = var.log_retention_days >= 30 && var.log_retention_days <= 730
    error_message = "log_retention_days must be between 30 and 730."
  }
}

variable "monthly_budget_amount" {
  description = "Mock monthly Azure Consumption Budget limit in USD"
  type        = number
  default     = 50

  validation {
    condition     = var.monthly_budget_amount > 0
    error_message = "monthly_budget_amount must be greater than 0."
  }
}

variable "budget_contact_emails" {
  description = "Emails notified on mock budget threshold breach"
  type        = list(string)
  default     = ["finops-mock@example.com"]
}
