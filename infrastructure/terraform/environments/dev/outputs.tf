output "account_id" {
  value = data.aws_caller_identity.current.account_id
}

output "name_prefix" {
  value = local.name_prefix
}

output "backup_bucket" {
  value = module.s3.bucket_name
}

output "demo_instance_id" {
  value = var.enable_demo_instance ? module.compute[0].instance_id : null
}

output "github_deploy_role_arn" {
  value = module.iam.github_deploy_role_arn
}

output "parameter_path" {
  description = "Chemin SSM Parameter Store des secrets (étape 5 du plan de déploiement)"
  value       = local.parameter_path
}

output "app_log_group" {
  value = var.enable_demo_instance ? module.monitoring[0].log_group_name : null
}

output "demo_public_ip" {
  description = "Adresse à mettre dans l'enregistrement DNS A du domaine (fixe si enable_elastic_ip)"
  value       = var.enable_demo_instance ? module.compute[0].public_ip : null
}
