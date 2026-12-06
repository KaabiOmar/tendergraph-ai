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
  description = "m7i-flex.large (2 vCPU, 8 Gio) : seul type éligible au Free Plan avec assez de mémoire (pic mesuré ≈ 4,5 Gio) ; t3.large est refusé sur un compte Free Plan"
  type        = string
  default     = "m7i-flex.large"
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

variable "allowed_cidr" {
  description = "Plage autorisée en HTTP/HTTPS. 0.0.0.0/0 requis pour le certificat Let's Encrypt (défi HTTP-01 sur le port 80)"
  type        = string
  default     = "0.0.0.0/0"

  validation {
    condition     = can(cidrhost(var.allowed_cidr, 0))
    error_message = "allowed_cidr doit être une plage CIDR IPv4 (ex. 203.0.113.0/24)."
  }
}

variable "cpu_credits" {
  description = "Instances t* seulement (ignoré pour m7i-flex). Crédits CPU : « unlimited » (défaut AWS, surplus facturé si la moyenne sur 24 h dépasse la ligne de base) ou « standard » (bridée à la ligne de base, sans surcoût)"
  type        = string
  default     = "unlimited"

  validation {
    condition     = contains(["standard", "unlimited"], var.cpu_credits)
    error_message = "cpu_credits : « standard » ou « unlimited »."
  }
}

variable "enable_elastic_ip" {
  description = "Adresse IPv4 fixe pour le nom de domaine et le certificat HTTPS (ADR-0021, ≈ 3,65 $/mois même instance éteinte)"
  type        = bool
  default     = false
}

variable "github_immutable_repository" {
  description = "Préfixe immuable du sub OIDC GitHub (« propriétaire@id/dépôt@id »), si le dépôt utilise ce format (champ sub_claim_prefix de gh api repos/<dépôt>/actions/oidc/customization/sub)"
  type        = string
  default     = null
}
