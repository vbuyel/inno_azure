variable "resource_group_name" {
  description = "Name of the Resource Group"
  type        = string
}

variable "location" {
  description = "Azure region"
  type        = string
  default     = "westeurope"
}

variable "storage_account_name" {
  description = "Globally unique Storage Account name (3-24 lowercase alphanumeric)"
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]{3,24}$", var.storage_account_name))
    error_message = "storage_account_name must be 3 to 24 lowercase alphanumeric characters."
  }
}

variable "account_replication_type" {
  description = "Storage account replication type (LRS, GRS, RAGRS, ZRS, GZRS)"
  type        = string
  default     = "LRS"

  validation {
    condition     = contains(["LRS", "GRS", "RAGRS", "ZRS", "GZRS"], var.account_replication_type)
    error_message = "account_replication_type must be one of LRS, GRS, RAGRS, ZRS, GZRS."
  }
}

variable "tags" {
  description = "Resource tags"
  type        = map(string)
  default     = {}
}

variable "is_hns_enabled" {
  description = "Enable Hierarchical Namespace (ADLS Gen2)"
  type        = bool
  default     = true
}

variable "shared_access_key_enabled" {
  description = "Enable Shared Key authorization on the Storage Account"
  type        = bool
  default     = true
}

variable "containers" {
  description = "ADLS Gen2 filesystems / containers to create"
  type        = list(string)
  default     = ["raw", "bronze", "silver", "gold"]
}

variable "default_container_aces" {
  description = "Default POSIX ACL entries applied to each ADLS Gen2 container root"
  type = list(object({
    scope       = optional(string, "access")
    type        = string
    id          = optional(string)
    permissions = string
  }))
  default = [
    {
      scope       = "access"
      type        = "user"
      permissions = "rwx"
    },
    {
      scope       = "access"
      type        = "group"
      permissions = "r-x"
    },
    {
      scope       = "access"
      type        = "other"
      permissions = "---"
    },
    {
      scope       = "default"
      type        = "user"
      permissions = "rwx"
    },
    {
      scope       = "default"
      type        = "group"
      permissions = "r-x"
    },
    {
      scope       = "default"
      type        = "other"
      permissions = "---"
    },
  ]
}

variable "rbac_assignments" {
  description = "Map of RBAC role assignments on the storage account or specific containers"
  type = map(object({
    principal_id         = string
    role_definition_name = string
    container_name       = optional(string)
  }))
  default = {}
}

variable "lifecycle_rules" {
  description = "Lifecycle management rules for medallion layers"
  type = list(object({
    name                                          = string
    prefix_match                                  = list(string)
    tier_to_cool_after_days_since_modification    = optional(number)
    tier_to_archive_after_days_since_modification = optional(number)
    delete_after_days_since_modification          = optional(number)
    snapshot_delete_after_days_since_creation     = optional(number, 90)
  }))
  default = [
    {
      name                                          = "raw-lifecycle"
      prefix_match                                  = ["raw/"]
      tier_to_cool_after_days_since_modification    = 30
      tier_to_archive_after_days_since_modification = 90
      delete_after_days_since_modification          = 365
    },
    {
      name                                          = "bronze-lifecycle"
      prefix_match                                  = ["bronze/"]
      tier_to_cool_after_days_since_modification    = 60
      tier_to_archive_after_days_since_modification = 180
    },
    {
      name                                       = "silver-gold-lifecycle"
      prefix_match                               = ["silver/", "gold/"]
      tier_to_cool_after_days_since_modification = 90
    },
  ]
}
