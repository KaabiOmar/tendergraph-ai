variable "name_prefix" {
  type = string
}

variable "region" {
  type = string
}

variable "instance_type" {
  description = "t3.large (8 Gio) : pic mesuré ≈ 4,5 Gio (Kafka, Spark, PostgreSQL, modèle e5, API, frontend)"
  type        = string
  default     = "t3.large"
}

variable "disk_gb" {
  description = "Disque gp3 chiffré ; données mesurées ≈ 2,5 Go + images Docker"
  type        = number
  default     = 30
}

variable "allowed_cidr" {
  description = "Plage autorisée en HTTP/HTTPS (0.0.0.0/0 pour une démo publique)"
  type        = string
  default     = "0.0.0.0/0"
}

variable "instance_profile_name" {
  type = string
}

variable "backup_bucket_name" {
  type = string
}

variable "cpu_credits" {
  description = "« unlimited » (défaut AWS) ou « standard » : voir environments/dev/variables.tf"
  type        = string
  default     = "unlimited"
}

variable "compose_version" {
  description = "Version figée du plugin Docker Compose installé par cloud-init (releases docker/compose)"
  type        = string
  default     = "v5.7.2"
}

variable "elastic_ip" {
  description = "Adresse IPv4 fixe (ADR-0021), facturée même instance éteinte"
  type        = bool
  default     = false
}
