# Lancer le prototype Discovery (une page)

Tout tourne en local. Aucune ressource AWS n'est utilisée.

## Prérequis

`bash scripts/check_env.sh` : Docker, uv, Python 3.12, **Java 17** (Spark),
Node ≥ 20 (frontend). Puis :

```bash
cp .env.example .env          # changer POSTGRES_PASSWORD et HTTP_USER_AGENT (contact réel)
make setup && make up && make ps
```

## Construire les données (≈ 5 minutes, données réelles)

| # | Commande | Effet | Mesuré le 17/11/2026 |
|---|---|---|---|
| 1 | `make kafka-topics` | Crée les 5 topics | — |
| 2 | `make collect-backfill` (`DAYS=30` par défaut) | BOAMP -> `bronze/` + `tenders.raw.boamp` | 9 661 avis, 34 s |
| 3 | `uv run --env-file .env python -m ingestion.boamp.cli query --where "nature='ATTRIBUTION' and search(titulaire, 'ADIMEO')"` | Attributions de l'entreprise de démonstration | 38 avis, 1 s |
| 4 | `make spark-batch` | `bronze/` -> `silver/tenders` | 9 698 versions, 16 s |
| 5 | `make db-migrate db-load` | Schéma + avis dans PostgreSQL | 9 698 avis, 5 s |
| 6 | `make demo-profile` | Profil ADIMEO depuis ses marchés remportés | 38 références |
| 7 | `make index` | Embeddings e5-small (avis, passages, références) | 9 698 / 36 172 / 38, 148 s |
| 8 | `make match` | Recommandations | 5 888 candidats, 0,4 s |

`make spark-stream` traite la même chose depuis Kafka (Structured Streaming) :
utile après une collecte incrémentale, sans effet si le batch a déjà tout écrit.

## Démarrer l'application

```bash
make api                         # http://localhost:8000/docs
cd frontend && npm install && npm run dev   # http://localhost:3000
```

## Garder les données à jour

```bash
make refresh                     # collecte incrémentale -> Kafka -> Spark -> Postgres -> embeddings -> matching
```

`python -m scripts.refresh --every 3600` relance toutes les heures (ou cron / launchd).

## Vérifier

```bash
make lint && make test           # unitaires, sans réseau ni docker (CI)
make test-integration            # API contre la base chargée (isolation entre organisations)
make test-e2e                    # avis réel -> Kafka -> Spark -> Postgres -> matching -> API (~30 s)
make front-check                 # lint + types + build du frontend
```

## Ce qui est simplifié (prototype)

- Une organisation, sans authentification (`DEMO_ORGANIZATION_ID` ou unique organisation).
- Profil déduit de marchés publics remportés, non déclaré par l'entreprise (ADR-0014).
- Matching sans entraînement (ADR-0013) ; l'évaluation présentée est
  préliminaire (étiquette faible). L'entraînement (DECP, bi-encoder affiné,
  learning-to-rank, MLflow) est l'étape suivante.
- Critères administratifs non extraits : toujours « À vérifier ».
- BOAMP seulement (TED : accès vérifié, collecte non implémentée).
- Volume réduit : 30 jours d'avis au lieu de 12 mois (la collecte de 12 mois
  est la même commande avec `DAYS=365`).
