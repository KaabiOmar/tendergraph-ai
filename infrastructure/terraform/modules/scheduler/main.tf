# Allume l'instance de démonstration aux heures de travail et l'éteint le soir :
# EventBridge Scheduler appelle directement l'API EC2 (cible universelle), sans
# Lambda. Une instance éteinte ne coûte que son disque.

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.name_prefix}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

data "aws_iam_policy_document" "start_stop" {
  statement {
    actions   = ["ec2:StartInstances", "ec2:StopInstances"]
    resources = [var.instance_arn]
  }
}

resource "aws_iam_role_policy" "start_stop" {
  name   = "start-stop-demo"
  role   = aws_iam_role.scheduler.id
  policy = data.aws_iam_policy_document.start_stop.json
}

resource "aws_scheduler_schedule" "this" {
  for_each = {
    start = { expression = var.start_cron, action = "startInstances" }
    stop  = { expression = var.stop_cron, action = "stopInstances" }
  }
  name                         = "${var.name_prefix}-demo-${each.key}"
  schedule_expression          = each.value.expression
  schedule_expression_timezone = var.timezone
  flexible_time_window {
    mode = "OFF"
  }
  target {
    arn      = "arn:aws:scheduler:::aws-sdk:ec2:${each.value.action}"
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ InstanceIds = [var.instance_id] })
  }
}
