variable "subscription_id" {
  type = string
}

variable "storage_account_name" {
  type = string
}

variable "key_vault_name" {
  description = "Globally unique Key Vault name"
  type        = string
}

variable "test_secret_value" {
  description = "Initial test secret value stored in Key Vault"
  type        = string
  sensitive   = true
  default     = "inno-azure-dev-secret-value"
}

variable "location" {
  type    = string
  default = "westeurope"
}

variable "data_factory_name" {
  description = "Globally unique Azure Data Factory name"
  type        = string
  default     = "adf-inno-dev"
}
