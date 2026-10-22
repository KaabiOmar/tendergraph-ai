# =============================================================================
# Environnement DEV — volontairement vide au Sprint 0.
# Les modules sont branchés sprint par sprint, chacun avec estimation de coût
# et validation explicite de l'équipe avant `terraform apply` :
#   Sprint 3 : module s3 (Data Lake bronze/silver/gold/documents)
#   Sprint 7 : modules iam (rôle OIDC GitHub Actions), lambda, monitoring
#   networking : uniquement si un hébergement de démo l'exige (jamais de NAT Gateway)
# =============================================================================

data "aws_caller_identity" "current" {}

locals {
  name_prefix = "${var.project}-${var.environment}"

  common_tags = {
    Project     = "TenderGraph-AI"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}
