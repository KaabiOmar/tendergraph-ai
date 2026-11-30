variable "project" {
  type    = string
  default = "tendergraph"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "aws_region" {
  type    = string
  default = "eu-west-3"
}

variable "aws_profile" {
  description = "Profil AWS CLI local. Laisser null en CI (OIDC)."
  type        = string
  default     = null
}

variable "enable_demo_instance" {
  description = "Crée l'instance de démonstration, sa planification et ses alertes (coût : voir 04-cout-aws.md)"
  type        = bool
  default     = false
}

variable "instance_type" {
  type    = string
  default = "t3.large"
}

variable "alert_email" {
  description = "Destinataire des alertes (requis si enable_demo_instance)"
  type        = string
  default     = null

  validation {
    condition     = var.alert_email == null || can(regex("^[^@\\s]+@[^@\\s]+$", var.alert_email))
    error_message = "Adresse e-mail invalide."
  }
}

variable "github_repository" {
  description = "« propriétaire/dépôt » autorisé à déployer par OIDC ; null : pas de rôle GitHub"
  type        = string
  default     = null
}

variable "enable_work_hours_schedule" {
  description = "Allume l'instance de 8 h à 19 h les jours ouvrés (≈ 27 $/mois) ; false : allumage à la main (≈ 7 $/mois à 40 h)"
  type        = bool
  default     = false
}
