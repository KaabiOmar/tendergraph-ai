# Instance de démonstration unique : toute la pile (PostgreSQL + pgvector, Kafka,
# API, frontend, collecte planifiée) en Docker Compose, comme en local.
# Choix de coût (ADR-0020) : VPC par défaut (pas de NAT Gateway), IPv4 publique
# attribuée automatiquement (facturée seulement quand l'instance tourne), pas de
# Load Balancer, pas de port 22 (Session Manager), disque chiffré, IMDSv2 imposé.

data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

resource "aws_security_group" "demo" {
  name        = "${var.name_prefix}-demo"
  description = "TenderGraph demo: HTTP/HTTPS only, no SSH (Session Manager)"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "web" {
  for_each          = toset(["80", "443"])
  security_group_id = aws_security_group.demo.id
  cidr_ipv4         = var.allowed_cidr
  from_port         = tonumber(each.value)
  to_port           = tonumber(each.value)
  ip_protocol       = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.demo.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_instance" "demo" {
  ami                         = data.aws_ssm_parameter.al2023.value
  instance_type               = var.instance_type
  subnet_id                   = sort(data.aws_subnets.default.ids)[0]
  vpc_security_group_ids      = [aws_security_group.demo.id]
  iam_instance_profile        = var.instance_profile_name
  associate_public_ip_address = true
  user_data_replace_on_change = false

  user_data = templatefile("${path.module}/cloud-init.sh.tftpl", {
    backup_bucket   = var.backup_bucket_name
    region          = var.region
    compose_version = var.compose_version
    buildx_version  = var.buildx_version
  })

  # Instances burstables (t*) seulement : « unlimited » facture le surplus si la
  # moyenne CPU sur 24 h dépasse la ligne de base ; « standard » bride sans surcoût.
  # m7i-flex (retenu en Free Plan) n'a pas de crédits CPU.
  dynamic "credit_specification" {
    for_each = startswith(var.instance_type, "t") ? [var.cpu_credits] : []
    content {
      cpu_credits = credit_specification.value
    }
  }

  metadata_options {
    http_tokens   = "required" # IMDSv2
    http_endpoint = "enabled"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.disk_gb
    encrypted             = true
    delete_on_termination = true
  }

  lifecycle {
    # Ni remplacement à chaque nouvelle AMI, ni arrêt/redémarrage quand cloud-init
    # change (il ne s'exécute qu'au premier démarrage d'une nouvelle instance)
    ignore_changes = [ami, user_data]
  }

  tags = {
    Name = "${var.name_prefix}-demo"
  }
}

# Adresse fixe (ADR-0021) : le nom de domaine et le certificat HTTPS restent valides
# d'un démarrage à l'autre. Facturée à l'heure, instance allumée ou éteinte.
# L'IPv4 attribuée au lancement sert seulement jusqu'à l'association (cloud-init
# réessaie ses téléchargements pendant ce changement d'adresse).
resource "aws_eip" "demo" {
  count    = var.elastic_ip ? 1 : 0
  domain   = "vpc"
  instance = aws_instance.demo.id

  tags = {
    Name = "${var.name_prefix}-demo"
  }
}
