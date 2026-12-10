variable "environment" {
  description = "Target deployment environment"
  type        = string
  default     = "dev"

  validation {
    condition     = var.environment == "dev"
    error_message = "This environment directory is restricted to 'dev'."
  }
}

variable "subscription_id" {
  description = "Azure Subscription ID"
  type        = string
}

variable "resource_group_name" {
  description = "Resource Group name for dev"
  type        = string
  default     = "rg-inno-dev"
}

variable "location" {
  description = "Azure region"
  type        = string
  default     = "westeurope"
}

variable "storage_account_name" {
  description = "Globally unique Storage Account name"
  type        = string
}

variable "account_replication_type" {
  description = "Storage replication tier (LRS for dev cost efficiency)"
  type        = string
  default     = "LRS"
}

variable "shared_access_key_enabled" {
  description = "Allow shared key access in dev for local troubleshooting"
  type        = bool
  default     = true
}

variable "key_vault_name" {
  description = "Globally unique Key Vault name"
  type        = string
}

variable "key_vault_soft_delete_days" {
  description = "Key Vault soft-delete retention days"
  type        = number
  default     = 7
}

variable "key_vault_purge_protection" {
  description = "Key Vault purge protection (false in dev for easy teardown)"
  type        = bool
  default     = false
}

variable "test_secret_value" {
  description = "Initial test secret value stored in Key Vault"
  type        = string
  sensitive   = true
  default     = "inno-azure-dev-secret-value"
}

variable "data_factory_name" {
  description = "Globally unique Azure Data Factory name"
  type        = string
  default     = "adf-inno-dev"
}

variable "adf_copy_retry_count" {
  description = "Retry count for ADF Copy activities in dev"
  type        = number
  default     = 2
}

variable "log_retention_days" {
  description = "Log Analytics retention period in days"
  type        = number
  default     = 30
}

variable "log_daily_quota_gb" {
  description = "Log Analytics daily ingestion quota in GB"
  type        = number
  default     = 1
}

variable "monthly_budget_amount" {
  description = "Monthly cost budget limit in USD for dev"
  type        = number
  default     = 50
}

variable "budget_contact_emails" {
  description = "Emails notified when dev cost budget thresholds are exceeded"
  type        = list(string)
  default     = ["dev-finops@example.com"]
}

variable "alert_email_receivers" {
  description = "Email receivers for Azure Monitor Action Group"
  type = list(object({
    name          = string
    email_address = string
  }))
  default = [
    {
      name          = "dev-oncall"
      email_address = "dev-alerts@example.com"
    }
  ]
}

variable "alert_webhook_url" {
  description = "Optional webhook URL for pipeline error notifications"
  type        = string
  default     = null
}

variable "tags" {
  description = "Additional environment tags"
  type        = map(string)
  default     = {}
}
