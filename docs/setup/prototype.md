# Lancer le prototype Discovery (une page)

Tout tourne en local. Aucune ressource AWS n'est utilisée.

## Prérequis

`bash scripts/check_env.sh` : Docker, uv, Python 3.12, **Java 17** (Spark),
Node ≥ 20 (frontend). Puis :

```bash
cp .env.example .env          # changer POSTGRES_PASSWORD, DEMO_USER_PASSWORD et HTTP_USER_AGENT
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
| 6 | `make demo-profile` | Profil ADIMEO depuis ses marchés remportés + compte `DEMO_USER_EMAIL` | 38 références |
| 7 | `make index` | Embeddings e5-small (avis, passages, références) | 9 698 / 36 172 / 38, 148 s |
| 8 | `make match` | Recommandations | 5 888 candidats, 0,4 s |

### Modèle de classement (≈ 6 minutes, données réelles)

| # | Commande | Effet | Mesuré le 29/11/2026 |
|---|---|---|---|
| 9 | `make awards-collect` | 24 mois d'avis d'attribution BOAMP (vérité terrain) | ~70 000 avis, 1 min |
| 10 | `make train-dataset` | Couples entreprise-avis, séparation par date et par entreprise | 600 / 150 / 250 entreprises, 3 min |
| 11 | `make train` | Entraînement, comparaison MLflow, enregistrement, activation, rapport | 2 min |
| 12 | `make match` | Recommandations classées par le modèle actif | 3 927 candidats, 0,55 s |

Boucle de retour : 👍 / 👎 ou « Contester le score » sur une recommandation ; le
classement est recalculé et poussé au navigateur (SSE). `make outbox-relay` publie
les événements dans Kafka (`make kafka-topics` crée les 4 nouveaux topics).
Mesures : `uv run --env-file .env python -m scripts.bench_feedback` (latence, API
lancée) et `uv run --env-file .env python -m ai.evaluation.feedback_effect` (effet
sur le classement).

`make models` liste les versions ; `uv run --env-file .env python -m ai.ranking.cli
rollback` réactive la précédente ; `make mlflow-ui` ouvre les expériences. Sans
modèle actif, le moteur classe par fusion RRF (ADR-0013).

`make spark-stream` traite la même chose depuis Kafka (Structured Streaming) :
utile après une collecte incrémentale, sans effet si le batch a déjà tout écrit.

## Démarrer l'application

```bash
make api                         # http://localhost:8000/docs
cd frontend && npm install && npm run dev   # http://localhost:3000
```

Se connecter avec `DEMO_USER_EMAIL` / `DEMO_USER_PASSWORD` (profil ADIMEO), ou
créer un compte sur `/inscription` : le wizard d'onboarding (10 étapes, sauvegarde
automatique) demande au minimum une prestation ou un domaine et une zone
d'intervention ; la validation lance le matching sur ce profil. Le navigateur
appelle l'API sur la même origine (`/api/v1`, relayé par Next.js vers
`API_INTERNAL_URL`, par défaut `http://localhost:8000`).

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

- Comptes gérés par l'API (ADR-0010) : pas encore d'invitation de membres, de
  réinitialisation de mot de passe ni de vérification d'adresse e-mail.
- Le profil de démonstration est déduit de marchés publics remportés (ADR-0014) ;
  un nouveau compte remplit le sien dans le wizard d'onboarding.
- Modèle de classement entraîné sur les attributions BOAMP (ADR-0015) et
  personnalisé par les retours (ADR-0016) ; effet des retours mesuré avec un
  utilisateur simulé, pas encore avec de vrais utilisateurs.
- Conditions et critères lus dans l'avis seulement (ADR-0019) : critères pondérés
  pour environ un tiers des appels d'offres ; le règlement de consultation n'est lu
  que dans le Bid Assistant.
- Bid Assistant (ADR-0017) : exigences extraites par règles et pièces rédigées par
  assemblage des données du profil, sans LLM ; LibreOffice requis pour les `.doc`,
  l'aperçu PDF et la limite de pages. Le dépôt reste fait par l'utilisateur.
- BOAMP et TED (périmètre France). Un avis TED déjà publié au BOAMP est rattaché à
  l'avis BOAMP ; les avis TED n'ont pas de descripteurs BOAMP (ADR-0018).
- Volume réduit : 30 jours d'avis au lieu de 12 mois (la collecte de 12 mois
  est la même commande avec `DAYS=365`).
