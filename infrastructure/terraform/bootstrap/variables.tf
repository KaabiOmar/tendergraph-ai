variable "project" {
  description = "Préfixe des ressources"
  type        = string
  default     = "tendergraph"
}

variable "aws_region" {
  description = "Région AWS (Paris)"
  type        = string
  default     = "eu-west-3"
}

variable "aws_profile" {
  description = "Profil AWS CLI local. Laisser null en CI (OIDC)."
  type        = string
  default     = null
}

variable "monthly_budget_usd" {
  description = "Plafond mensuel surveillé, en USD, coûts bruts (avant crédits)"
  type        = number
  default     = 15

  validation {
    condition     = var.monthly_budget_usd > 0 && var.monthly_budget_usd <= 50
    error_message = "Le budget mensuel doit être compris entre 0 et 50 USD (100 USD de crédits au total)."
  }
}

variable "budget_alert_emails" {
  description = "Adresses recevant les alertes budgétaires (les 3 membres de l'équipe)"
  type        = list(string)

  validation {
    condition     = length(var.budget_alert_emails) > 0
    error_message = "Au moins une adresse e-mail d'alerte est requise."
  }
}

variable "budget_alert_thresholds" {
  description = "Seuils d'alerte en % du budget mensuel (coûts réels)"
  type        = list(number)
  default     = [25, 50, 80, 100]
}
