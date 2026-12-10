variable "environment" {
  description = "Target deployment environment"
  type        = string
  default     = "prod"

  validation {
    condition     = var.environment == "prod"
    error_message = "This environment directory is restricted to 'prod'."
  }
}

variable "subscription_id" {
  description = "Azure Subscription ID"
  type        = string
}

variable "resource_group_name" {
  description = "Resource Group name for prod"
  type        = string
  default     = "rg-inno-prod"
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
  description = "Geo-redundant storage replication tier for prod"
  type        = string
  default     = "GRS"
}

variable "shared_access_key_enabled" {
  description = "Disable shared key access in prod (enforce Entra ID / RBAC)"
  type        = bool
  default     = false
}

variable "key_vault_name" {
  description = "Globally unique Key Vault name"
  type        = string
}

variable "key_vault_soft_delete_days" {
  description = "Key Vault soft-delete retention days (90d for prod)"
  type        = number
  default     = 90
}

variable "key_vault_purge_protection" {
  description = "Key Vault purge protection (true for prod compliance)"
  type        = bool
  default     = true
}

variable "data_factory_name" {
  description = "Globally unique Azure Data Factory name"
  type        = string
  default     = "adf-inno-prod"
}

variable "adf_copy_retry_count" {
  description = "Higher retry count for ADF Copy activities in prod"
  type        = number
  default     = 5
}

variable "adf_copy_retry_interval_seconds" {
  description = "Retry backoff interval in seconds for ADF Copy activities"
  type        = number
  default     = 60
}

variable "log_retention_days" {
  description = "Log Analytics retention period in days (90d for prod)"
  type        = number
  default     = 90
}

variable "log_daily_quota_gb" {
  description = "Log Analytics daily ingestion quota in GB"
  type        = number
  default     = 10
}

variable "monthly_budget_amount" {
  description = "Monthly cost budget limit in USD for prod"
  type        = number
  default     = 500
}

variable "budget_contact_emails" {
  description = "Emails notified when prod cost budget thresholds are exceeded"
  type        = list(string)
  default     = ["prod-finops@example.com", "platform-leads@example.com"]
}

variable "alert_email_receivers" {
  description = "Email receivers for Azure Monitor Action Group"
  type = list(object({
    name          = string
    email_address = string
  }))
  default = [
    {
      name          = "prod-oncall"
      email_address = "prod-oncall@example.com"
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
