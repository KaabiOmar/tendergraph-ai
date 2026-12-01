# Module `compute` — instance de démonstration

Une instance Amazon Linux 2023 (`t3.large` par défaut) qui fait tourner la même pile
Docker Compose qu'en local. Pas de NAT Gateway (VPC par défaut), pas de Load
Balancer, pas de SSH (Session Manager), disque gp3 chiffré, IMDSv2 imposé, ports 80
et 443 seulement. Cloud-init installe Docker et une sauvegarde nocturne vers le
bucket du module `s3`. Elle n'est allumée qu'aux heures prévues (module
`scheduler`). Dimensionnement et coût : `docs/architecture/04-cout-aws.md`.

- `allowed_cidr` : plage autorisée sur 80/443 (`0.0.0.0/0` requis par Let's Encrypt
  en défi HTTP-01).
- `cpu_credits` : `unlimited` (défaut AWS) ou `standard` (bridée, sans surcoût).
- `compose_version` : plugin Docker Compose figé, somme SHA-256 vérifiée.
- Sauvegarde nocturne : dump PostgreSQL, `data/lake`, `data/private`, `data/models`.
- Déploiement de l'application : `infrastructure/deploy/deploy.sh` (voir
  `docs/architecture/05-plan-deploiement-aws.md`).
