variable "name_prefix" {
  type = string
}

variable "instance_id" {
  type = string
}

variable "alert_email" {
  description = "Requis quand l'instance de démonstration existe"
  type        = string
  nullable    = false
}

variable "log_retention_days" {
  type    = number
  default = 14
}

variable "log_group_name" {
  description = "Log group des conteneurs (pilote awslogs de docker-compose.aws.yml)"
  type        = string
}
