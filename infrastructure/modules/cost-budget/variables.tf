variable "name" {
  description = "Consumption budget name"
  type        = string
}

variable "resource_group_id" {
  description = "Target Resource Group ID for the cost budget"
  type        = string
}

variable "amount" {
  description = "Monthly budget limit in USD"
  type        = number

  validation {
    condition     = var.amount > 0
    error_message = "Budget amount must be greater than 0."
  }
}

variable "time_grain" {
  description = "Budget evaluation period (Monthly, Quarterly, Annually)"
  type        = string
  default     = "Monthly"

  validation {
    condition     = contains(["Monthly", "Quarterly", "Annually"], var.time_grain)
    error_message = "time_grain must be Monthly, Quarterly, or Annually."
  }
}

variable "start_date" {
  description = "Budget start date (first day of a month in RFC3339 format)"
  type        = string
  default     = "2026-01-01T00:00:00Z"
}

variable "end_date" {
  description = "Optional budget end date in RFC3339 format"
  type        = string
  default     = null
}

variable "contact_emails" {
  description = "Email addresses notified when budget thresholds are exceeded"
  type        = list(string)
  default     = ["finops-alerts@example.com"]
}

variable "contact_groups" {
  description = "Azure Monitor Action Group IDs notified on budget breach"
  type        = list(string)
  default     = []
}

variable "notifications" {
  description = "Budget alert threshold rules"
  type = list(object({
    threshold      = number
    operator       = string
    threshold_type = string
  }))
  default = [
    {
      threshold      = 50
      operator       = "GreaterThan"
      threshold_type = "Actual"
    },
    {
      threshold      = 80
      operator       = "GreaterThan"
      threshold_type = "Actual"
    },
    {
      threshold      = 100
      operator       = "GreaterThan"
      threshold_type = "Forecasted"
    },
  ]
}
