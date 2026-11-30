variable "name_prefix" {
  type = string
}

variable "instance_id" {
  type = string
}

variable "instance_arn" {
  type = string
}

variable "timezone" {
  type    = string
  default = "Europe/Paris"
}

variable "start_cron" {
  description = "Allumage : jours ouvrés à 8 h"
  type        = string
  default     = "cron(0 8 ? * MON-FRI *)"
}

variable "stop_cron" {
  description = "Extinction : jours ouvrés à 19 h (après la sauvegarde de 18 h 40)"
  type        = string
  default     = "cron(0 19 ? * MON-FRI *)"
}
