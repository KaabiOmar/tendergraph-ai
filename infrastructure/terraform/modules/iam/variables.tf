variable "name_prefix" {
  type = string
}

variable "account_id" {
  type = string
}

variable "region" {
  type = string
}

variable "backup_bucket_arn" {
  type = string
}

variable "github_repository" {
  description = "« propriétaire/dépôt » autorisé à déployer par OIDC ; null : pas de rôle GitHub"
  type        = string
  default     = null
}
