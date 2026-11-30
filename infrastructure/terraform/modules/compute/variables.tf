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
