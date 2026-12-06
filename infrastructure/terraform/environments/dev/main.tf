# =============================================================================
# Environnement DEV : démonstration à faible coût (ADR-0020, chiffrage
# docs/architecture/04-cout-aws.md). Aucun `terraform apply` sans accord explicite
# de l'équipe sur le plan (docs/setup/aws-access.md).
#   s3         : bucket de sauvegarde chiffré (toujours)
#   iam        : rôle de l'instance (+ rôle GitHub OIDC si `github_repository`)
#   compute    : instance de démonstration          } seulement si
#   scheduler  : allumage 8 h - 19 h jours ouvrés   } enable_demo_instance = true
#                (en plus : enable_work_hours_schedule = true ; sinon allumage à la main)
#   monitoring : alerte e-mail, journaux 14 jours   }
# =============================================================================

data "aws_caller_identity" "current" {}

locals {
  name_prefix = "${var.project}-${var.environment}"
  # Secrets de l'application (SSM Parameter Store), lus au déploiement par
  # infrastructure/deploy/render-env.sh ; journaux des conteneurs (awslogs)
  parameter_path     = "/${var.project}/${var.environment}"
  app_log_group_name = "/${local.name_prefix}/app"

  common_tags = {
    Project     = "TenderGraph-AI"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

module "s3" {
  source      = "../../modules/s3"
  name_prefix = local.name_prefix
  account_id  = data.aws_caller_identity.current.account_id
}

module "iam" {
  source                      = "../../modules/iam"
  name_prefix                 = local.name_prefix
  account_id                  = data.aws_caller_identity.current.account_id
  region                      = var.aws_region
  backup_bucket_arn           = module.s3.bucket_arn
  github_repository           = var.github_repository
  github_immutable_repository = var.github_immutable_repository
  parameter_path              = local.parameter_path
  app_log_group_name          = local.app_log_group_name
}

module "compute" {
  count                 = var.enable_demo_instance ? 1 : 0
  source                = "../../modules/compute"
  name_prefix           = local.name_prefix
  region                = var.aws_region
  instance_type         = var.instance_type
  instance_profile_name = module.iam.instance_profile_name
  backup_bucket_name    = module.s3.bucket_name
  allowed_cidr          = var.allowed_cidr
  cpu_credits           = var.cpu_credits
  elastic_ip            = var.enable_elastic_ip
}

module "scheduler" {
  count        = var.enable_demo_instance && var.enable_work_hours_schedule ? 1 : 0
  source       = "../../modules/scheduler"
  name_prefix  = local.name_prefix
  instance_id  = module.compute[0].instance_id
  instance_arn = module.compute[0].instance_arn
}

module "monitoring" {
  count          = var.enable_demo_instance ? 1 : 0
  source         = "../../modules/monitoring"
  name_prefix    = local.name_prefix
  instance_id    = module.compute[0].instance_id
  alert_email    = var.alert_email
  log_group_name = local.app_log_group_name
}
