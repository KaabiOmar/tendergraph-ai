output "instance_profile_name" {
  value = aws_iam_instance_profile.instance.name
}

output "github_deploy_role_arn" {
  value = var.github_repository == null ? null : aws_iam_role.github_deploy[0].arn
}
