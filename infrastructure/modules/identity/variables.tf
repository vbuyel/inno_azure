variable "name" {
  description = "User-Assigned Managed Identity name"
  type        = string
}

variable "resource_group_name" {
  description = "Resource Group name"
  type        = string
}

variable "location" {
  description = "Azure region"
  type        = string
  default     = "westeurope"
}

variable "tags" {
  description = "Resource tags"
  type        = map(string)
  default     = {}
}
