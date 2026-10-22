# Sprint 0 — Procédure et critères de validation

## Étape 1 — Outils (les trois)

| Outil | Version min. | Installation |
|---|---|---|
| Git | 2.30 | — |
| Docker Desktop / Engine + Compose v2 | 24 / 2.20 | WSL2 recommandé sous Windows |
| uv | 0.5 | https://docs.astral.sh/uv/ |
| Terraform | 1.11 | https://developer.hashicorp.com/terraform/install |
| AWS CLI | 2.15 | profil `tendergraph`, voir `aws-access.md` |
| Java 17 (Sprint 3), Node 20+ (Sprint 6) | — | plus tard |

```bash
uv python install 3.12
bash scripts/check_env.sh
```

## Étape 2 — Dépôt (Awatef)

```bash
git init -b main && git add . && git commit -m "chore(repo): initialize TenderGraph AI monorepo (Sprint 0)"
gh repo create tendergraph-ai --private --source=. --push   # ou via l'interface GitHub
```

Puis dans GitHub : protéger `main` (PR obligatoire, 1 review, CI verte), ajouter
Omar et Viet en collaborateurs.

## Étape 3 — Python (chacun)

```bash
cp .env.example .env          # changer POSTGRES_PASSWORD
uv sync                       # crée .venv et uv.lock
uv run pre-commit install
uv run pre-commit autoupdate  # versions récentes des hooks
make lint && make test
```

La première personne commit `uv.lock` (sinon la CI `uv sync --locked` échoue).

## Étape 4 — Services locaux

```bash
docker compose up -d
docker compose ps             # postgres et kafka "healthy" (~30 s)
make db-check                 # vector, pg_trgm, unaccent listées
make kafka-check              # liste vide, sans erreur
```

## Étape 5 — Sources réelles

```bash
make smoke                                   # 3/3 sources joignables attendu
uv run python scripts/smoke_sources.py --save-samples
```

Si TED renvoie 400 : copier le message d'erreur, il indique le champ fautif.

## Étape 6 — Terraform (Awatef, avec l'équipe)

```bash
make tf-fmt && make tf-validate              # sans accès AWS
cd infrastructure/terraform/bootstrap
cp terraform.tfvars.example terraform.tfvars
terraform init && terraform plan -out=bootstrap.tfplan
```

⛔ Partager le plan (8 ressources à créer, bon compte, `eu-west-3`) avant tout `apply`.

## Définition de « terminé » pour le Sprint 0

- [ ] `check_env.sh` vert sur les trois machines
- [ ] `make lint` et `make test` verts ; CI verte sur la première PR
- [ ] Postgres `healthy` avec `vector`, `pg_trgm`, `unaccent`
- [ ] Kafka `healthy`, `kafka-topics --list` sans erreur
- [ ] `make smoke` : 3/3 sources joignables (sorties collées dans la PR)
- [ ] `terraform validate` OK sur `bootstrap` et `dev`
- [ ] Plan bootstrap relu ; apply effectué **après accord** ; abonnements e-mail Budgets confirmés
- [ ] MFA actif pour les trois utilisateurs IAM
- [ ] Date de fin du Free Plan notée dans `aws-access.md`
- [ ] Brouillons des contrats : `docs/data/event-envelope.md`, `docs/data/tender-schema.md`
