# TenderGraph AI

**Intelligent Public Procurement Discovery & Bid Assistant** — plateforme SaaS
B2B qui aide les entreprises à :

1. **découvrir** les marchés publics français et européens (BOAMP, TED)
   pertinents pour leurs compétences réelles, avec des recommandations
   expliquées à partir des avis officiels ;
2. **préparer leur candidature** : analyse du dossier de consultation,
   exigences, matrice de conformité, génération des documents dans les modèles
   imposés, contrôles et export — l'entreprise relit, valide et dépose elle-même.

Projet de Master 2 Big Data & Intelligence Artificielle — ESGI, réalisé à trois.

> **Statut : prototype Discovery fonctionnel en local sur données BOAMP et TED réelles**
> (collecte, Kafka, Spark, PostgreSQL + pgvector, matching expliqué, API,
> frontend), avec comptes, onboarding détaillé en 10 étapes, profil versionné, et un
> modèle de classement entraîné à partir de zéro sur ~50 000 attributions BOAMP
> (nDCG@10 +0,044 face au moteur sans apprentissage, IC 95 % [+0,019 ; +0,069]).
> Boucle de retour personnalisée : classement recalculé et poussé en SSE, p95 472 ms
> sous 10 utilisateurs simultanés. Bid Assistant : import du DCE, exigences et
> matrice de conformité, pièces produites en trois modes (modèle imposé, plan
> imposé, trame) avec sources, versions, contrôles et export ZIP. TED (périmètre
> France) collecté et dédoublonné avec le BOAMP par identifiant eForms (ADR-0018).
> Aucune ressource AWS n'est créée sans accord explicite.
>
> Lancer le prototype : [docs/setup/prototype.md](docs/setup/prototype.md).

## Documentation

| Document | Contenu |
|---|---|
| [État des lieux et écarts](docs/architecture/00-etat-des-lieux-et-ecarts.md) | Existant vs cahier des charges |
| [Architecture](docs/architecture/01-architecture.md) | Discovery, Bid Assistant, stockage, jobs, LLM, AWS |
| [Faisabilité, risques, budget](docs/architecture/02-faisabilite-risques-budget.md) | Conditions de réussite, risques, coûts |
| [Ordre de construction](docs/architecture/03-dependances-et-ordre-de-construction.md) | Graphe de dépendances et critères de validation |
| [Parcours et cas d'usage](docs/functional/parcours-et-cas-usage.md) | Parcours utilisateur, pages, limites du produit |
| [Contrats](docs/technical/contrats.md) | Index des contrats entre composants |
| [Modèle de données](docs/data/postgres-model.md) | Tables PostgreSQL |
| [API](docs/api/endpoints.md) | Contrat REST |
| [Évaluation](docs/technical/evaluation.md) | Protocoles sur données réelles |
| [Décisions (ADR)](docs/decisions/) | Choix d'architecture argumentés |
| [Sources de données](docs/data/sources.md) | Endpoints vérifiés et points à vérifier |
| [Installation](docs/setup/installation.md) | Mise en place et validation de l'environnement |
| [Lancer le prototype](docs/setup/prototype.md) | Données, API, frontend, boucle incrémentale, tests |
| [Cahier des charges](docs/cahier-des-charges.md) | Exigences complètes et permanentes du projet |
| [Évaluation préliminaire](ai/evaluation/reports/preliminary.md) | Mesures sur étiquette faible et leurs limites |
| [Rapport (brouillon)](docs/rapport/rapport-brouillon.md) | Architecture, résultats mesurés, coûts ; parties à rédiger par l'équipe signalées |
| [Coût AWS](docs/architecture/04-cout-aws.md) | Chiffrage de la démonstration à partir des prix publics |
| [Accès AWS](docs/setup/aws-access.md) | Profils CLI, MFA, règles Free Plan |

## Démarrage rapide

Prérequis : Git, Docker + Compose v2, [uv](https://docs.astral.sh/uv/),
Terraform ≥ 1.11, AWS CLI v2 (profil `tendergraph`). Sous Windows : WSL2.

```bash
bash scripts/check_env.sh        # vérifie l'environnement
cp .env.example .env             # puis changer POSTGRES_PASSWORD et DEMO_USER_PASSWORD
uv python install 3.12
make setup                       # uv sync + hooks pre-commit
make up && make ps               # PostgreSQL (pgvector) + Kafka (KRaft)
make test && make lint
make smoke                       # accès réel aux API BOAMP, TED, SIRENE
```

`make help` liste toutes les commandes.

## Structure

```text
ingestion/        collecteurs BOAMP, TED, SIRENE ; contrat des événements
streaming/        Kafka (topics, schémas, producteurs, consommateurs) et Spark (ETL)
storage/          migrations PostgreSQL, dépôts, stockage objet
ai/               extraction, embeddings, matching, reranking, RAG, évaluation
bid_assistant/    analyse des DCE, conformité, génération, rendu, contrôles
backend/          API FastAPI
frontend/         application Next.js
infrastructure/   Terraform (bootstrap, environnements, modules) et Docker
docs/             architecture, API, données, décisions
scripts/          outillage de développement
tests/            unitaires, intégration, end-to-end
```

## Règles de l'équipe

- Données métier exclusivement réelles ; fixtures synthétiques marquées comme telles.
- Aucun secret dans Git ; accès AWS par profil CLI, OIDC en CI.
- Aucun `terraform apply` sans plan partagé et accord ; destruction documentée.
- Un score de pertinence n'est ni une garantie d'éligibilité ni une probabilité de gain.
- Aucune information d'entreprise inventée ; aucun dossier présenté comme conforme sans validation humaine.

Voir [CONTRIBUTING.md](CONTRIBUTING.md).

## Sources et attribution

Données publiques issues du BOAMP (DILA), de TED (Office des publications de
l'Union européenne) et de l'API Recherche d'entreprises (DINUM / INSEE / INPI).
Les conditions de réutilisation de chaque source sont détaillées dans
[docs/data/sources.md](docs/data/sources.md).
