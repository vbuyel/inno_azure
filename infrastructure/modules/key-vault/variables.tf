variable "name" {
  description = "Key Vault name (globally unique, 3-24 alphanumeric/hyphen characters)"
  type        = string

  validation {
    condition     = can(regex("^[a-zA-Z][a-zA-Z0-9-]{1,22}[a-zA-Z0-9]$", var.name))
    error_message = "Key Vault name must be 3-24 alphanumeric/hyphen characters starting with a letter."
  }
}

variable "soft_delete_retention_days" {
  description = "Soft-delete retention period in days (7-90)"
  type        = number
  default     = 7

  validation {
    condition     = var.soft_delete_retention_days >= 7 && var.soft_delete_retention_days <= 90
    error_message = "soft_delete_retention_days must be between 7 and 90."
  }
}

variable "purge_protection_enabled" {
  description = "Enable Key Vault purge protection (recommended true for prod)"
  type        = bool
  default     = false
}

variable "tags" {
  description = "Resource tags"
  type        = map(string)
  default     = {}
}

variable "resource_group_name" {
  type = string
}

variable "location" {
  type    = string
  default = "westeurope"
}

variable "tenant_id" {
  description = "Microsoft Entra ID tenant ID"
  type        = string
}

variable "sku_name" {
  type    = string
  default = "standard"
}

variable "rbac_authorization_enabled" {
  description = "Use Azure RBAC instead of legacy vault access policies"
  type        = bool
  default     = true
}

variable "rbac_assignments" {
  description = "Map of RBAC role assignments on the Key Vault"
  type = map(object({
    principal_id         = string
    role_definition_name = string
  }))
  default = {}
}

variable "secrets" {
  description = "Map of Key Vault secret names to values"
  type        = map(string)
  default     = {}
  sensitive   = true
}
