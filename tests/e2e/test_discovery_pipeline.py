"""Test de bout en bout du prototype Discovery, sur des avis BOAMP réels enregistrés.

    avis réel -> collecteur -> Kafka -> Spark Structured Streaming -> silver
      -> PostgreSQL -> embeddings -> matching -> API (contrat lu par le frontend)

Isolé de la démonstration : Data Lake temporaire, base PostgreSQL dédiée
(créée puis supprimée), topics Kafka suffixés (créés puis supprimés).
Nécessite docker compose, Java 17 et les groupes `streaming` et `ai` :

    uv run --env-file .env --group streaming --group ai pytest -m e2e tests/e2e
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.e2e]

ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "tests/fixtures/recorded/boamp/e2e_scenario.json"
# Date de collecte des avis enregistrés : le matching est évalué à cette date
# (l'appel d'offres était alors ouvert, date limite le 27/11/2026).
AS_OF = datetime(2026, 11, 17, 12, tzinfo=UTC)

if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL absent", allow_module_level=True)
pytest.importorskip("pyspark")
pytest.importorskip("sentence_transformers")


class RecordedBoamp:
    """Remplace l'API BOAMP par les réponses réelles enregistrées."""

    def __init__(self, records: list[dict]) -> None:
        self.records = records

    def export_where(self, where: str) -> list[dict]:
        return copy.deepcopy(self.records)

    def export_day(self, day: date, extra_where: str | None = None) -> list[dict]:
        return [r for r in copy.deepcopy(self.records) if r["dateparution"] == day.isoformat()]


def java_home() -> str | None:
    if os.getenv("JAVA_HOME"):
        return os.environ["JAVA_HOME"]
    try:
        return subprocess.run(
            ["/usr/libexec/java_home", "-v", "17"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Base dédiée + Data Lake temporaire + topics suffixés ; tout est nettoyé."""
    from alembic import command
    from alembic.config import Config
    from confluent_kafka.admin import AdminClient
    from sqlalchemy import create_engine, text

    from storage.database import session as db
    from streaming.kafka import create_topics
    from streaming.kafka.topics import TOPICS, topic

    base_url = db.database_url()
    db_name = f"tendergraph_e2e_{uuid.uuid4().hex[:8]}"
    admin_engine = create_engine(base_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    e2e_url = base_url.rsplit("/", 1)[0] + f"/{db_name}"

    suffix = f".e2e-{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("DATABASE_URL", e2e_url)
    monkeypatch.setenv("DATA_LAKE_URI", f"file://{tmp_path / 'lake'}")
    monkeypatch.setenv("KAFKA_TOPIC_SUFFIX", suffix)
    db.engine.cache_clear()
    db.session_factory.cache_clear()

    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    assert create_topics.main() == 0
    kafka_admin = AdminClient(
        {"bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")}
    )
    try:
        yield {"suffix": suffix, "db_url": e2e_url}
    finally:
        db.engine().dispose()
        db.engine.cache_clear()
        db.session_factory.cache_clear()
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        admin_engine.dispose()
        for future in kafka_admin.delete_topics([topic(t.name) for t in TOPICS]).values():
            future.result()


def kafka_message_count(topic_name: str) -> int:
    from confluent_kafka import Consumer, TopicPartition

    consumer = Consumer(
        {
            "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
            "group.id": f"e2e-count-{uuid.uuid4()}",
            "broker.address.family": "v4",
        }
    )
    try:
        partitions = consumer.list_topics(topic_name, timeout=10).topics[topic_name].partitions
        total = 0
        for p in partitions:
            low, high = consumer.get_watermark_offsets(TopicPartition(topic_name, p), timeout=10)
            total += high - low
        return total
    finally:
        consumer.close()


def test_real_notice_goes_from_collection_to_an_explained_recommendation(isolated_env):
    from fastapi.testclient import TestClient
    from sqlalchemy import select

    from ai.embeddings.e5 import E5Embedder
    from ai.embeddings.indexer import index_chunks, index_references, index_tenders
    from ai.matching.engine import run_matching
    from ai.profiles.from_awards import build
    from backend.app.main import create_app
    from ingestion.boamp.collector import BoampCollector
    from ingestion.common.publisher import KafkaPublisher
    from ingestion.common.state import CollectorState
    from storage.database.models import Company, Tender
    from storage.database.session import session_scope
    from storage.lake import layer_path
    from storage.loaders.silver_loader import load
    from streaming.kafka.topics import topic

    scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
    call = scenario["call_for_tender"]
    records = [call, *scenario["awards"]]

    # 1. Collecte -> bronze + Kafka (vrai producteur, topics isolés)
    state = CollectorState(layer_path("_state", "collector.sqlite"))
    report = BoampCollector(RecordedBoamp(records), KafkaPublisher(), state).run_query(
        "e2e (réponses enregistrées)"
    )
    state.close()
    assert report.published == len(records) and not report.errors
    assert kafka_message_count(topic("tenders.raw.boamp")) == len(records)

    # 2. Spark Structured Streaming : Kafka -> silver + tenders.normalized
    env = {**os.environ}
    if java_home():
        env["JAVA_HOME"] = java_home()  # type: ignore[assignment]
    result = subprocess.run(
        [sys.executable, "-m", "streaming.spark.stream_job"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, result.stderr[-3000:]
    assert f'"new_versions": {len(records)}' in result.stdout.replace("\r", "\n")
    assert kafka_message_count(topic("tenders.normalized")) == len(records)

    # 3. silver -> PostgreSQL ; 4. profil depuis les attributions réelles ; 5. embeddings
    loaded = load()
    assert loaded["inserted"] == len(records)
    profile = build("ADIMEO", "Organisation e2e")
    assert profile["awards"] == len(scenario["awards"])
    embedder = E5Embedder()
    assert index_tenders(embedder) == len(records)
    assert index_chunks(embedder) > 0
    assert index_references(embedder) == len(scenario["awards"])

    # 6. Matching à la date de collecte
    with session_scope() as session:
        company = session.scalar(select(Company))
        run = run_matching(session, company.organization_id, company.id, now=AS_OF)
        org_id = company.organization_id
        assert run.candidate_count == 1  # seul appel d'offres ouvert du scénario

    # 7. API : ce que le frontend affiche
    os.environ["DEMO_ORGANIZATION_ID"] = str(org_id)
    try:
        client = TestClient(create_app())
        page = client.get("/api/v1/recommendations").json()
        [item] = page["items"]
        assert item["tender"]["tender_uid"] == f"boamp:{call['idweb']}"
        assert item["tender"]["title"] == call["objet"]
        assert item["tender"]["official_url"] == call["url_avis"]

        detail = client.get(f"/api/v1/recommendations/{item['id']}").json()
        assert detail["score"]["administrative"] is None
        passages = detail["explanation"]["passages"]
        assert passages, "l'avis réel doit être expliqué par au moins un passage cité"
        with session_scope() as session:
            tender = session.scalar(
                select(Tender).where(Tender.tender_uid == f"boamp:{call['idweb']}")
            )
            sources = {"title": tender.title, "description": tender.description}
        for passage in passages:
            source = sources[passage["field"]]
            assert source[passage["char_start"] : passage["char_end"]] == passage["text"]
            assert passage["reference"]["title"] in {a["objet"] for a in scenario["awards"]}
        # Aucune adresse e-mail (donnée personnelle) n'arrive jusqu'à l'API
        assert "@" not in json.dumps(detail, ensure_ascii=False)
    finally:
        os.environ.pop("DEMO_ORGANIZATION_ID", None)
