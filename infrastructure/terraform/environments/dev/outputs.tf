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
