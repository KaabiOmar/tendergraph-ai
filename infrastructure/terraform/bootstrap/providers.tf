provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile # null => chaîne d'identifiants par défaut (CI/OIDC)

  default_tags {
    tags = local.common_tags
  }
}
