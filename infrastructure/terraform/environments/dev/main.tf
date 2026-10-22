# =============================================================================
# Environnement DEV — volontairement vide pour l'instant.
# Les modules sont branchés quand le composant qui en dépend est prêt, chacun
# avec estimation de coût et validation explicite avant `terraform apply` :
#   s3 : bucket Data Lake + bucket documents privés (ADR-0006)
#   iam (rôle OIDC GitHub Actions), lambda, monitoring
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
