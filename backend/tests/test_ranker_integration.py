"""Registre du modèle et moteur avec le modèle entraîné, contre la vraie base.

Le registre est testé dans une transaction annulée à la fin, avec un stockage de
modèles temporaire : le modèle réellement actif n'est jamais modifié. Les
modèles enregistrés ici sont entraînés sur des données SYNTHÉTIQUES (test
technique) et ne sont jamais activés hors de cette transaction.
"""

from __future__ import annotations

import os
import uuid

import numpy as np
import pytest
from sqlalchemy import select

from ai.matching.engine import run_matching
from ai.ranking import registry
from ai.ranking.features import FEATURE_NAMES
from ai.ranking.model import ModelIntegrityError, RankingModel
from backend.tests import support
from storage.database.models import Company, Recommendation
from storage.database.session import session_factory, session_scope

pytestmark = pytest.mark.integration

if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL absent", allow_module_level=True)


def synthetic_model(version: str) -> RankingModel:
    rng = np.random.default_rng(0)
    x = rng.normal(size=(300, len(FEATURE_NAMES))).astype(np.float32)
    y = (x[:, 1] > 0).astype(int)
    return RankingModel.new("sgd", version=version).fit(x, y)


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_STORE_URI", f"file://{tmp_path}")
    registry._load.cache_clear()
    s = session_factory()()
    try:
        yield s
    finally:
        s.rollback()
        s.close()
        registry._load.cache_clear()


def test_activate_rollback_and_single_active_version(session):
    a = registry.register(session, synthetic_model(f"test-a-{uuid.uuid4().hex[:6]}"))
    b = registry.register(session, synthetic_model(f"test-b-{uuid.uuid4().hex[:6]}"))
    registry.activate(session, a.version)
    registry.activate(session, b.version)
    assert registry.active_row(session).version == b.version
    assert registry.active_model(session).meta.version == b.version
    assert registry.rollback(session).version == a.version
    assert registry.active_row(session).version == a.version


def test_an_altered_model_file_cannot_be_activated(session):
    row = registry.register(session, synthetic_model(f"test-c-{uuid.uuid4().hex[:6]}"))
    with (registry.store_root() / row.path / "model.joblib").open("ab") as fh:
        fh.write(b"\0")
    with pytest.raises(ModelIntegrityError):
        registry.activate(session, row.version)


def test_engine_uses_the_given_model_and_explains_it(session):
    company = session.scalar(select(Company).where(Company.name == "ADIMEO"))
    if company is None:
        pytest.skip("profil de démonstration absent")
    model = synthetic_model("test-engine")
    result = run_matching(session, company.organization_id, company.id, ranker=model, top_n=5)
    recs = session.scalars(
        select(Recommendation)
        .where(Recommendation.match_run_id == result.match_run_id)
        .order_by(Recommendation.rank)
    ).all()
    assert len(recs) == 5
    explanation = recs[0].explanation
    assert explanation["method"].startswith("ranker(test-engine)")
    assert explanation["model"]["version"] == "test-engine"
    assert 0 <= explanation["model"]["relevance"] <= 100
    assert {c["feature"] for c in explanation["model"]["contributions"]} <= set(FEATURE_NAMES)
    overall = [r.score_overall for r in recs]
    assert overall == sorted(overall, reverse=True)

    fallback = run_matching(session, company.organization_id, company.id, ranker=False, top_n=3)
    rec = session.scalar(
        select(Recommendation).where(Recommendation.match_run_id == fallback.match_run_id)
    )
    assert rec.explanation["model"] is None and rec.explanation["method"].startswith("hybrid")


def test_api_exposes_the_model_explanation():
    with session_scope() as s:
        active = registry.active_row(s)
        company = s.scalar(select(Company).where(Company.name == "ADIMEO"))
    if active is None or company is None:
        pytest.skip("aucun modèle actif ou profil de démonstration absent : make train")
    client = support.client_for(company.organization_id)
    try:
        job = client.post("/api/v1/matches/run").json()["job_id"]
        assert client.get(f"/api/v1/matches/{job}").json()["status"] == "succeeded"
        item = client.get("/api/v1/recommendations?limit=1").json()["items"][0]
        detail = client.get(f"/api/v1/recommendations/{item['id']}").json()
        # Version globale, suivie d'un éventuel « +org-vN » (modèle personnalisé)
        assert detail["explanation"]["model"]["version"].startswith(active.version)
        assert detail["score"]["skills"] == pytest.approx(
            detail["explanation"]["model"]["relevance"] / 100, abs=1e-3
        )
    finally:
        support.cleanup()
