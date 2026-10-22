# State distant dans le bucket créé par ../../bootstrap.
# Le nom du bucket (qui contient l'ID du compte) est fourni à l'init :
#   terraform init -backend-config=backend.hcl
terraform {
  backend "s3" {
    key          = "environments/dev/terraform.tfstate"
    region       = "eu-west-3"
    encrypt      = true
    use_lockfile = true # verrou natif S3 (Terraform >= 1.11), pas de DynamoDB
  }
}
