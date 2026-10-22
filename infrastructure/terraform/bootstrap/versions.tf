terraform {
  # >= 1.11 : verrouillage natif du state S3 (use_lockfile), sans DynamoDB
  required_version = ">= 1.11.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}
