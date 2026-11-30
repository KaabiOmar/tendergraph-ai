# Module `networking` — non utilisé (ADR-0020)

L'instance de démonstration utilise le VPC par défaut et son groupe de sécurité est
dans le module `compute`. Interdits sans validation budgétaire : NAT Gateway,
adresses IPv4 publiques permanentes (Elastic IP), Load Balancer allumé en continu.
