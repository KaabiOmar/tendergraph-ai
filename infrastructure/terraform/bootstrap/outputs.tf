output "account_id" {
  description = "Compte AWS ciblé (vérifier avant tout apply)"
  value       = data.aws_caller_identity.current.account_id
}

output "state_bucket_name" {
  description = "À reporter dans environments/*/backend.hcl"
  value       = aws_s3_bucket.tfstate.bucket
}

output "budget_name" {
  value = aws_budgets_budget.monthly.name
}
