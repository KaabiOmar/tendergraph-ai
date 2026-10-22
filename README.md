# TenderGraph AI

**Intelligent Public Procurement Opportunity Discovery** — plateforme SaaS B2B
qui collecte les marchés publics français et européens (BOAMP, TED), les compare
sémantiquement aux compétences réelles d'une PME et explique chaque
recommandation à partir des avis officiels.

Projet de Master 2 Big Data & Intelligence Artificielle — ESGI.
Équipe : Awatef (infrastructure, AWS, CI/CD) · Omar (ingestion, Kafka, Spark) ·
Viet (IA, backend, frontend).

> **Statut : Sprint 0 — initialisation.** Aucune ressource AWS n'est créée
> sans accord explicite de l'équipe.

## Documentation

| Document | Contenu |
|---|---|
| [Analyse de faisabilité](docs/architecture/00-analyse-faisabilite.md) | Difficultés, dépendances, risques, budget AWS |
| [Architecture technique](docs/architecture/01-architecture-technique.md) | Local, AWS, flux, contrat Kafka, IA |
| [Stratégie MVP](docs/architecture/02-strategie-mvp.md) | Périmètre, données, protocole d'évaluation |
| [Plan d'exécution](docs/architecture/03-plan-execution.md) | Répartition, dépendances, jalons |
| [Décisions (ADR)](docs/decisions/) | Choix d'architecture argumentés |
| [Sources de données](docs/data/sources.md) | Endpoints vérifiés et points à vérifier |
| [Procédure Sprint 0](docs/setup/sprint-0.md) | Installation pas à pas + définition de « terminé » |
| [Accès AWS](docs/setup/aws-access.md) | Profils CLI, MFA, règles Free Plan |

## Démarrage rapide

Prérequis : Git, Docker + Compose v2, [uv](https://docs.astral.sh/uv/),
Terraform ≥ 1.11, AWS CLI v2 (profil `tendergraph`). Sous Windows : WSL2.

```bash
bash scripts/check_env.sh        # vérifie l'environnement
cp .env.example .env             # puis changer POSTGRES_PASSWORD
uv python install 3.12
make setup                       # uv sync + hooks pre-commit
make up && make ps               # PostgreSQL (pgvector) + Kafka (KRaft)
make test && make lint
make smoke                       # accès réel aux API BOAMP, TED, SIRENE
```

`make help` liste toutes les commandes.

## Structure

```text
ingestion/        collecteurs BOAMP, TED, SIRENE
streaming/        Kafka (topics, producteurs, consommateurs) et Spark (ETL)
ai/               extraction, embeddings, matching, RAG, évaluation
backend/          API FastAPI
frontend/         application Next.js
infrastructure/   Terraform (bootstrap, environnements, modules) et Docker
docs/             architecture, API, données, décisions
scripts/          outillage de développement
tests/            tests transverses
```

## Règles de l'équipe

- Données métier exclusivement réelles ; fixtures synthétiques marquées comme telles.
- Aucun secret dans Git ; accès AWS par profil CLI, OIDC en CI.
- Aucun `terraform apply` sans plan partagé et accord ; destruction documentée.
- Un score de pertinence n'est ni une garantie d'éligibilité ni une probabilité de gain.

Voir [CONTRIBUTING.md](CONTRIBUTING.md).

## Sources et attribution

Données publiques issues du BOAMP (DILA), de TED (Office des publications de
l'Union européenne) et de l'API Recherche d'entreprises (DINUM / INSEE / INPI).
Les conditions de réutilisation de chaque source sont détaillées dans
[docs/data/sources.md](docs/data/sources.md).
