output "instance_id" {
  value = aws_instance.demo.id
}

output "instance_arn" {
  value = aws_instance.demo.arn
}

output "public_ip" {
  description = "Elastic IP si activée, sinon l'IPv4 du démarrage en cours (change à chaque démarrage)"
  value       = var.elastic_ip ? aws_eip.demo[0].public_ip : aws_instance.demo.public_ip
}
