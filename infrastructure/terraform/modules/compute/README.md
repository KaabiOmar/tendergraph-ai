# Module `compute` — instance de démonstration

Une instance Amazon Linux 2023 (`t3.large` par défaut) qui fait tourner la même pile
Docker Compose qu'en local. Pas de NAT Gateway (VPC par défaut), pas de Load
Balancer, pas de SSH (Session Manager), disque gp3 chiffré, IMDSv2 imposé, ports 80
et 443 seulement. Cloud-init installe Docker et une sauvegarde nocturne vers le
bucket du module `s3`. Elle n'est allumée qu'aux heures prévues (module
`scheduler`). Dimensionnement et coût : `docs/architecture/04-cout-aws.md`.
