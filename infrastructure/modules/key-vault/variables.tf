variable "name" {
  description = "Key Vault name (globally unique, 3-24 alphanumeric/hyphen characters)"
  type        = string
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
