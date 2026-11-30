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
