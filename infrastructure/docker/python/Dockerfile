# syntax=docker/dockerfile:1.7
# =============================================================================
# Image Python unique de TenderGraph AI : API FastAPI, boucle de collecte
# (BOAMP/TED -> Kafka -> Spark local -> PostgreSQL -> embeddings), relais outbox,
# migrations. Construite depuis la racine du dépôt :
#   docker build -f infrastructure/docker/python/Dockerfile -t tendergraph-python .
# Les données restent hors de l'image : /app/data (volume) et /cache (modèle e5,
# paquets Spark).
# =============================================================================

FROM ghcr.io/astral-sh/uv:0.9.26 AS uv

FROM python:3.12-slim-bookworm

# Java 17 (default-jre-headless sous Debian 12) : PySpark 4. procps : scripts Spark.
# LibreOffice sans interface : export PDF des pièces et lecture des .doc
# (bid_assistant/rendering/docx_renderer.py ; sans lui, l'export PDF est désactivé).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        default-jre-headless procps \
        libreoffice-writer-nogui libreoffice-calc-nogui fonts-liberation \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    JAVA_HOME=/usr/lib/jvm/default-java \
    HF_HOME=/cache/huggingface \
    SPARK_IVY_DIR=/cache/ivy

WORKDIR /app

# Dépendances d'abord (couche en cache tant que le lockfile ne change pas).
# Groupes d'exécution seulement : pas de dev (tests, lint) ni de ml (MLflow,
# l'entraînement se fait hors de l'instance). torch : roue CPU (pyproject.toml).
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project --no-default-groups \
        --group backend --group ingestion --group streaming --group ai

RUN useradd --uid 10001 --create-home --home-dir /home/app app \
    && mkdir -p /cache/huggingface /cache/ivy /app/data \
    && chown -R app:app /cache /app/data

COPY --chown=app:app alembic.ini ./
COPY --chown=app:app infrastructure/spark ./infrastructure/spark
COPY --chown=app:app ai ./ai
COPY --chown=app:app backend ./backend
COPY --chown=app:app bid_assistant ./bid_assistant
COPY --chown=app:app ingestion ./ingestion
COPY --chown=app:app storage ./storage
COPY --chown=app:app streaming ./streaming
COPY --chown=app:app scripts ./scripts

USER app

EXPOSE 8000

# Healthcheck de l'API déclaré dans docker-compose.prod.yml (la même image sert aussi
# aux tâches et aux boucles, qui n'écoutent pas sur le port 8000).
# Derrière Caddy : en-têtes X-Forwarded-* acceptés (le port 8000 n'est pas publié).
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
