# ADR-0003 — State Terraform dans S3 avec verrouillage natif

- Statut : proposé (Sprint 0)
- Décision : bucket S3 dédié (versionné, SSE-S3, privé, HTTPS only) créé par un
  dossier `bootstrap/` à state local ; environnements avec `backend "s3"` et
  `use_lockfile = true` (Terraform ≥ 1.11).
- Alternative écartée : table DynamoDB de verrouillage (ressource en plus,
  désormais inutile).
- Conséquences : toute l'équipe doit utiliser Terraform ≥ 1.11.
