# Rôle de l'instance de démonstration (pas de clé IAM sur la machine) et, en
# option, rôle de déploiement GitHub Actions par OIDC (aucune clé dans GitHub).

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "instance" {
  name               = "${var.name_prefix}-instance"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

# Accès sans SSH ni port ouvert : AWS Systems Manager Session Manager
resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.instance.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "backup" {
  statement {
    sid       = "ListBackup"
    actions   = ["s3:ListBucket"]
    resources = [var.backup_bucket_arn]
  }
  statement {
    sid       = "ReadWriteBackup"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${var.backup_bucket_arn}/*"]
  }
}

resource "aws_iam_role_policy" "backup" {
  name   = "backup-bucket"
  role   = aws_iam_role.instance.id
  policy = data.aws_iam_policy_document.backup.json
}

# Secrets de l'application, lus au déploiement (infrastructure/deploy/render-env.sh).
# Clé KMS gérée par AWS (aws/ssm) : pas de droit kms:Decrypt à accorder.
data "aws_iam_policy_document" "app_runtime" {
  statement {
    sid     = "ReadAppParameters"
    actions = ["ssm:GetParametersByPath", "ssm:GetParameters", "ssm:GetParameter"]
    resources = [
      "arn:aws:ssm:${var.region}:${var.account_id}:parameter${var.parameter_path}",
      "arn:aws:ssm:${var.region}:${var.account_id}:parameter${var.parameter_path}/*",
    ]
  }
  # Journaux des conteneurs (pilote awslogs du démon Docker, docker-compose.aws.yml)
  statement {
    sid       = "WriteContainerLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:${var.region}:${var.account_id}:log-group:${var.app_log_group_name}:*"]
  }
}

resource "aws_iam_role_policy" "app_runtime" {
  name   = "app-runtime"
  role   = aws_iam_role.instance.id
  policy = data.aws_iam_policy_document.app_runtime.json
}

resource "aws_iam_instance_profile" "instance" {
  name = "${var.name_prefix}-instance"
  role = aws_iam_role.instance.name
}

# --- GitHub Actions (optionnel) : déploiement par SSM sur la seule instance taguée ---

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.github_repository == null ? 0 : 1
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "github_assume" {
  count = var.github_repository == null ? 0 : 1
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github[0].arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      # Ancien format (propriétaire/dépôt) et format « immuable » de GitHub
      # (propriétaire@id/dépôt@id), utilisé par les dépôts qui l'ont activé
      values = distinct(compact([
        "repo:${var.github_repository}:ref:refs/heads/main",
        var.github_immutable_repository == null ? null : "repo:${var.github_immutable_repository}:ref:refs/heads/main",
      ]))
    }
  }
}

resource "aws_iam_role" "github_deploy" {
  count              = var.github_repository == null ? 0 : 1
  name               = "${var.name_prefix}-github-deploy"
  assume_role_policy = data.aws_iam_policy_document.github_assume[0].json
}

data "aws_iam_policy_document" "github_deploy" {
  count = var.github_repository == null ? 0 : 1
  statement {
    sid       = "RunDeployCommandOnDemoInstanceOnly"
    actions   = ["ssm:SendCommand"]
    resources = ["arn:aws:ec2:${var.region}:${var.account_id}:instance/*"]
    condition {
      test     = "StringEquals"
      variable = "ssm:resourceTag/Project"
      values   = ["TenderGraph-AI"]
    }
  }
  statement {
    sid       = "UseShellDocument"
    actions   = ["ssm:SendCommand"]
    resources = ["arn:aws:ssm:${var.region}::document/AWS-RunShellScript"]
  }
  statement {
    sid       = "ReadCommandResult"
    actions   = ["ssm:GetCommandInvocation", "ssm:ListCommandInvocations"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "github_deploy" {
  count  = var.github_repository == null ? 0 : 1
  name   = "deploy-by-ssm"
  role   = aws_iam_role.github_deploy[0].id
  policy = data.aws_iam_policy_document.github_deploy[0].json
}
