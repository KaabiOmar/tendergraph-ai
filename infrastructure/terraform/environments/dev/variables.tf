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
