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

variable "parameter_path" {
  description = "Chemin SSM Parameter Store des secrets de l'application (ex. /tendergraph/dev)"
  type        = string
}

variable "app_log_group_name" {
  description = "Log group CloudWatch des conteneurs (créé par le module monitoring)"
  type        = string
}

variable "github_immutable_repository" {
  description = "Préfixe immuable du sub OIDC (« propriétaire@id/dépôt@id »), si le dépôt l'utilise : gh api repos/<dépôt>/actions/oidc/customization/sub"
  type        = string
  default     = null
}
