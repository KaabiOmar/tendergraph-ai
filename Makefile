# TenderGraph AI — raccourcis de développement
# Sous Windows : utiliser WSL2 (recommandé) ou lancer les commandes à la main.

TF_DIR := infrastructure/terraform

.PHONY: help check-env setup up down reset ps logs db-check kafka-check \
        lint fmt test smoke tf-fmt tf-validate schemas \
        kafka-topics collect-backfill collect-incremental ted-backfill ted-incremental nuts-table sirene-recheck \
        annotation-campaign annotation-report \
        spark-batch spark-stream \
        db-migrate db-load demo-profile index awards-collect train-dataset train models mlflow-ui outbox-relay \
        match api api-schema test-integration \
        refresh test-e2e front-check front-dev

help:  ## Affiche cette aide
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

check-env:  ## Vérifie les outils installés
	@bash scripts/check_env.sh

setup:  ## Installe l'environnement Python + hooks pre-commit
	uv sync
	uv run pre-commit install

up:  ## Démarre PostgreSQL et Kafka
	docker compose up -d
	@echo "Attendre l'état 'healthy' : make ps"

down:  ## Arrête les services (conserve les données Postgres)
	docker compose down

reset:  ## Arrête les services ET supprime les volumes (destructif)
	docker compose down -v

ps:  ## État des services
	docker compose ps

logs:  ## Logs des services
	docker compose logs -f --tail=100

db-check:  ## Vérifie les extensions PostgreSQL
	docker compose exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "SELECT extname, extversion FROM pg_extension ORDER BY extname;"'

kafka-check:  ## Vérifie que le broker Kafka répond
	docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
	@echo "Broker OK (liste vide tant que les topics ne sont pas créés)"

lint:  ## Lint + vérification du formatage
	uv run ruff check .
	uv run ruff format --check .

fmt:  ## Formate le code Python et Terraform
	uv run ruff check --fix .
	uv run ruff format .
	terraform fmt -recursive $(TF_DIR)

test:  ## Tests unitaires (sans réseau ni docker)
	uv run pytest

schemas:  ## Régénère les JSON Schema Kafka depuis les modèles Pydantic
	uv run python scripts/export_schemas.py

kafka-topics:  ## Crée les topics Kafka déclarés dans streaming/kafka/topics.py
	uv run --env-file .env python -m streaming.kafka.create_topics

collect-backfill:  ## Collecte BOAMP des DAYS derniers jours (défaut 30) -> bronze + Kafka
	uv run --env-file .env python -m ingestion.boamp.cli backfill --days $${DAYS:-30}

collect-incremental:  ## Collecte BOAMP depuis la dernière date collectée -> bronze + Kafka
	uv run --env-file .env python -m ingestion.boamp.cli incremental

ted-backfill:  ## Collecte TED (périmètre France) des DAYS derniers jours (défaut 30)
	uv run --env-file .env python -m ingestion.ted.cli backfill --days $${DAYS:-30}

ted-incremental:  ## Collecte TED depuis la dernière date collectée
	uv run --env-file .env python -m ingestion.ted.cli incremental

nuts-table:  ## Réapprend la table NUTS 3 -> département depuis bronze/ (ADR-0018)
	uv run python -m scripts.build_nuts_departments

annotation-campaign:  ## Crée une campagne d'annotation pour l'organisation ORG (20 entreprises, top 10)
	uv run --env-file .env --group ml python -m ai.evaluation.annotation_campaign create --organization "$(ORG)"

annotation-report:  ## Écrit ai/evaluation/reports/annotation.md pour la campagne CAMPAIGN
	uv run --env-file .env --group ml python -m ai.evaluation.annotation_campaign report --campaign $(CAMPAIGN)

sirene-recheck:  ## Relit SIRENE pour chaque entreprise (statut, écarts proposés ; hebdomadaire)
	uv run --env-file .env python -m scripts.sirene_recheck

spark-batch:  ## Spark batch : bronze/{boamp,ted} -> silver/tenders (reconstruction complète)
	uv run --env-file .env --group streaming python -m streaming.spark.batch_job

spark-stream:  ## Spark Streaming : tenders.raw.{boamp,ted} -> silver + tenders.normalized (availableNow)
	uv run --env-file .env --group streaming python -m streaming.spark.stream_job

db-migrate:  ## Applique les migrations Alembic
	uv run --env-file .env --group backend alembic upgrade head

db-load:  ## Charge silver/tenders dans PostgreSQL (idempotent)
	uv run --env-file .env --group backend python -m storage.loaders.silver_loader

demo-profile:  ## Profil de démonstration depuis les marchés remportés (TITULAIRE, défaut ADIMEO)
	uv run --env-file .env --group backend python -m ai.profiles.from_awards --titulaire $${TITULAIRE:-ADIMEO}

index:  ## Calcule les embeddings manquants (avis, passages, références)
	uv run --env-file .env --group backend --group ai python -m ai.embeddings.indexer

awards-collect:  ## Collecte 24 mois d'avis d'attribution BOAMP (vérité terrain du modèle)
	uv run --env-file .env python -m ai.training.awards_dataset --months $${MONTHS:-24}

train-dataset:  ## Couples entreprise-avis réels (séparation par date et par entreprise)
	uv run --env-file .env --group ai python -m ai.training.pairs

train:  ## Entraîne, compare (MLflow), enregistre et active le modèle de classement
	MLFLOW_DISABLE_AGENT_HINT=1 uv run --env-file .env --group ml python -m ai.training.train --activate
	MLFLOW_DISABLE_AGENT_HINT=1 uv run --env-file .env --group ml python -m ai.evaluation.ranker_report

models:  ## Liste les versions du modèle de classement
	uv run --env-file .env python -m ai.ranking.cli list

mlflow-ui:  ## Interface MLflow des expériences (http://127.0.0.1:5000)
	MLFLOW_DISABLE_AGENT_HINT=1 uv run --group ml mlflow ui --backend-store-uri sqlite:///data/training/mlflow/mlflow.db

outbox-relay:  ## Publie l'outbox (retours, classements, profils) dans Kafka, en continu
	uv run --env-file .env python -m streaming.kafka.outbox_relay

match:  ## Lance le matching du profil de démonstration (hors API)
	uv run --env-file .env python -m ai.matching.cli

api:  ## Démarre l'API FastAPI (http://localhost:8000/docs)
	uv run --env-file .env uvicorn backend.app.main:app --reload --port 8000

api-schema:  ## Régénère frontend/src/lib/api/openapi.json depuis l'API
	uv run python -m scripts.export_openapi

test-integration:  ## Tests d'intégration contre docker compose (hors e2e)
	uv run --env-file .env pytest -m "integration and not e2e"

refresh:  ## Boucle incrémentale : collecte -> Kafka -> Spark -> Postgres -> embeddings -> matching
	uv run --env-file .env --group streaming --group ai python -m scripts.refresh

test-e2e:  ## Test de bout en bout sur avis réels enregistrés (docker compose + Java 17)
	uv run --env-file .env --group streaming --group ai pytest -m e2e tests/e2e

front-check:  ## Frontend : génération des types, lint, typecheck, build
	cd frontend && npm run check

front-dev:  ## Frontend en développement (http://localhost:3000, API sur :8000)
	cd frontend && npm run dev

smoke:  ## Teste l'accès réel aux API BOAMP, TED, Recherche d'entreprises
	uv run python scripts/smoke_sources.py

tf-fmt:  ## Vérifie le formatage Terraform
	terraform fmt -check -recursive $(TF_DIR)

tf-validate:  ## Valide la config Terraform sans backend ni accès AWS
	cd $(TF_DIR)/bootstrap && terraform init -backend=false -input=false >/dev/null && terraform validate
	cd $(TF_DIR)/environments/dev && terraform init -backend=false -input=false >/dev/null && terraform validate
