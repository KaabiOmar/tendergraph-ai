variable "name_prefix" {
  type = string
}

variable "account_id" {
  type = string
}

variable "noncurrent_retention_days" {
  description = "Durée de conservation des anciennes versions des sauvegardes"
  type        = number
  default     = 14
}
