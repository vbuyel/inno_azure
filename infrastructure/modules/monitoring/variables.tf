variable "name" {
  description = "Log Analytics workspace name"
  type        = string
}

variable "resource_group_name" {
  description = "Resource group name"
  type        = string
}

variable "location" {
  description = "Azure region"
  type        = string
  default     = "westeurope"
}

variable "sku" {
  description = "Log Analytics workspace SKU"
  type        = string
  default     = "PerGB2018"
}

variable "retention_in_days" {
  description = "Log retention in days (30-730)"
  type        = number
  default     = 30

  validation {
    condition     = var.retention_in_days >= 30 && var.retention_in_days <= 730
    error_message = "retention_in_days must be between 30 and 730."
  }
}

variable "daily_quota_gb" {
  description = "Daily ingestion cap in GB (-1 for unlimited)"
  type        = number
  default     = 1
}

variable "action_group_name" {
  description = "Azure Monitor Action Group name for error notifications"
  type        = string
  default     = "ag-inno-alerts"
}

variable "action_group_short_name" {
  description = "Short name for Azure Monitor Action Group (max 12 chars)"
  type        = string
  default     = "innoalerts"

  validation {
    condition     = length(var.action_group_short_name) >= 1 && length(var.action_group_short_name) <= 12
    error_message = "action_group_short_name must be 1 to 12 characters."
  }
}

variable "alert_email_receivers" {
  description = "Email receivers for error & budget alerts"
  type = list(object({
    name          = string
    email_address = string
  }))
  default = []
}

variable "alert_webhook_url" {
  description = "Optional webhook URL (Slack/Teams/PagerDuty) for error notifications"
  type        = string
  default     = null
}

variable "tags" {
  description = "Resource tags"
  type        = map(string)
  default     = {}
}
