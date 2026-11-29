# Installation et validation de l'environnement

Première tâche du graphe de dépendances : rien d'autre ne démarre tant que
l'environnement n'est pas validé sur la machine de chaque contributeur.

## Outils

| Outil | Version min. | Usage |
|---|---|---|
| Git | 2.30 | — |
| Docker + Compose v2 | 24 / 2.20 | Sous Windows : Docker Desktop + intégration WSL2 |
| uv | 0.5 | https://docs.astral.sh/uv/ |
| Terraform | 1.11 | https://developer.hashicorp.com/terraform/install |
| AWS CLI | 2.15 | Profil `tendergraph` (voir `aws-access.md`) |
| Java 17 | — | Spark |
| Node 20+ | — | Frontend |
| LibreOffice (`soffice`) | 7.6 | Bid Assistant : `.doc` → `.docx`, aperçu PDF, nombre de pages (`brew install --cask libreoffice`, `apt install libreoffice-writer libreoffice-calc`) ; sinon `SOFFICE_BIN` |

Sous Windows, travailler dans **WSL2 (Ubuntu)**, dépôt cloné dans le home Linux.

```bash
uv python install 3.12
bash scripts/check_env.sh
```

## Python et qualité

```bash
cp .env.example .env          # changer POSTGRES_PASSWORD
make setup                    # uv sync + hooks pre-commit
uv run pre-commit autoupdate
make lint && make test
```

## Services locaux

```bash
make up && make ps            # postgres et kafka "healthy"
make db-check                 # vector, pg_trgm, unaccent
make kafka-check              # sans erreur
```

## Sources réelles

```bash
make smoke                    # 3/3 attendu
uv run python scripts/smoke_sources.py --save-samples
```

## Terraform

```bash
make tf-fmt && make tf-validate
cd infrastructure/terraform/bootstrap
cp terraform.tfvars.example terraform.tfvars
terraform init && terraform plan -out=bootstrap.tfplan
```

⛔ Partager le plan (8 ressources, bon compte, `eu-west-3`) avant tout `apply`.

## Environnement validé quand

- [ ] `check_env.sh` vert
- [ ] `make lint` et `make test` verts ; CI verte sur GitHub
- [ ] Postgres et Kafka `healthy`, extensions présentes
- [ ] `make smoke` : 3/3
- [ ] `terraform validate` OK ; plan bootstrap relu ; apply seulement après accord
- [ ] MFA actif pour les utilisateurs IAM ; date de fin du Free Plan notée
