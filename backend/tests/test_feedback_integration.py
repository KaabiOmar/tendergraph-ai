"""Boucle de retour contre la vraie base : apprentissage, isolation, annulation, outbox, SSE.

Chaque test crée ses propres organisations (profil déclaré, matching réel avec le
modèle actif) et les supprime à la fin.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from ai.ranking import registry
from backend.app import feedback_service as fs
from backend.app.main import create_app
from storage.database.models import (
    FeedbackEvent,
    Organization,
    OutboxEvent,
    PersonalizedModel,
    User,
)
from storage.database.session import session_scope
from streaming.kafka import outbox_relay

pytestmark = pytest.mark.integration

if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL absent", allow_module_level=True)

PREFIX = "test-feedback-"
_emails: list[str] = []


@pytest.fixture(scope="module", autouse=True)
def _requires_model():
    with session_scope() as s:
        if registry.active_row(s) is None:
            pytest.skip("aucun modèle actif : make train")


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    with session_scope() as s:
        orgs = s.scalars(select(Organization.id).where(Organization.name.like(f"{PREFIX}%"))).all()
        for org in orgs:  # l'outbox n'a pas de clé étrangère : clé = "<org>:<entreprise>"
            s.execute(delete(OutboxEvent).where(OutboxEvent.key.like(f"{org}:%")))
        if orgs:
            s.execute(delete(Organization).where(Organization.id.in_(orgs)))
        if _emails:
            s.execute(delete(User).where(User.email.in_(_emails)))
    _emails.clear()


def onboarded_client() -> tuple[TestClient, dict]:
    client = TestClient(create_app())
    email = f"{PREFIX}{uuid.uuid4()}@example.test"
    _emails.append(email)
    me = client.post(
        "/api/v1/auth/signup",
        json={
            "email": email,
            "password": "mot-de-passe-test-1",
            "organization_name": f"{PREFIX}{uuid.uuid4()}",
        },
    ).json()
    cid = me["company_id"]
    for step, data in (
        ("domains", {"sectors": ["Informatique (prestations de services)", "Site internet"]}),
        (
            "services",
            {"services": [{"name": "Développement et maintenance de sites et applications web"}]},
        ),
        ("locations", {"locations": [], "nationwide": True}),
    ):
        r = client.patch(
            f"/api/v1/companies/{cid}/onboarding", json={"patch": {"step": step, "data": data}}
        )
        assert r.status_code == 200, r.text
    job = client.post(f"/api/v1/companies/{cid}/onboarding/complete").json()["match_job_id"]
    assert client.get(f"/api/v1/matches/{job}").json()["status"] == "succeeded"
    return client, me


def recs(client: TestClient, limit: int = 100) -> list[dict]:
    return client.get(f"/api/v1/recommendations?limit={limit}").json()["items"]


def send(client: TestClient, rec_id: str, key: str | None = None, **body) -> dict:
    r = client.post(
        "/api/v1/feedback",
        json={"recommendation_id": rec_id, "idempotency_key": key or uuid.uuid4().hex, **body},
    )
    assert r.status_code == 202, r.text
    # Le TestClient exécute la tâche de fond avant de rendre la réponse
    return client.get(f"/api/v1/feedback/{r.json()['id']}").json()


def model_digest() -> str:
    with session_scope() as s:
        row = registry.active_row(s)
        path = registry.store_root() / row.path / "model.joblib"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_negative_feedback_lowers_the_target_and_reranks():
    client, _ = onboarded_client()
    top = recs(client)[0]
    fb = send(client, top["id"], label="not_relevant", reason_codes=["services"])
    assert fb["status"] == "applied", fb
    assert fb["training_label"] == 0 and fb["personalized_version_after"] == 1
    assert fb["latency_ms"] is not None and fb["latency_ms"] < 2000
    change = next(c for c in fb["changes"] if c["recommendation_id"] == top["id"])
    # Petit pas d'apprentissage (choisi sur la validation) : le score bouge peu,
    # c'est le jugement explicite qui déplace l'avis
    assert change["new_overall"] <= change["old_overall"]
    after = {r["id"]: r for r in recs(client)}
    target = after[top["id"]]
    assert target["score"]["overall"] == pytest.approx(change["new_overall"], abs=1e-4)
    assert target["initial_rank"] == top["rank"] and target["personalized_version"] == 1
    # Jugement explicite, affiché à part du score : l'avis écarté passe après les autres
    assert target["user_judgment"] == "not_relevant"
    assert target["rank"] == len(after)
    ranks = sorted(r["rank"] for r in after.values())
    assert ranks == list(range(1, len(ranks) + 1))  # rangs recalculés sans trou
    explanation = client.get(f"/api/v1/recommendations/{top['id']}/explanation").json()
    assert explanation["personalized_version"] == 1
    assert explanation["relevance"] <= explanation["initial_relevance"]


def test_idempotency_uncertain_score_and_duplicates_never_learn_twice():
    client, _ = onboarded_client()
    items = recs(client)
    key = uuid.uuid4().hex
    first = send(client, items[3]["id"], key=key, label="relevant")
    again = client.post(
        "/api/v1/feedback",
        json={"recommendation_id": items[3]["id"], "idempotency_key": key, "label": "relevant"},
    ).json()
    assert again["id"] == first["id"] and again["status"] == "applied"
    duplicate = send(client, items[3]["id"], label="relevant")
    assert duplicate["status"] == "ignored" and "déjà" in duplicate["detail"]
    uncertain = send(client, items[5]["id"], desired_score=50)
    assert uncertain["status"] == "ignored" and uncertain["training_label"] is None
    assert uncertain["desired_score"] == 50  # la note est conservée
    with session_scope() as s:
        row = s.scalar(
            select(PersonalizedModel).where(PersonalizedModel.company_id == first_company(first))
        )
        assert row.version == 1  # un seul apprentissage


def first_company(fb: dict) -> uuid.UUID:
    with session_scope() as s:
        return s.get(FeedbackEvent, uuid.UUID(fb["id"])).company_id


def test_undo_restores_the_initial_scores():
    client, _ = onboarded_client()
    before = {r["id"]: r["score"]["overall"] for r in recs(client)}
    target = recs(client)[0]["id"]
    fb = send(client, target, label="not_relevant")
    undone = client.post(f"/api/v1/feedback/{fb['id']}/undo").json()
    assert undone["status"] == "undone" and undone["undone_at"]
    after = {r["id"]: r["score"]["overall"] for r in recs(client)}
    for rec_id, score in before.items():
        assert after[rec_id] == pytest.approx(score, abs=1e-3)
    again = client.post(f"/api/v1/feedback/{fb['id']}/undo").json()
    assert again["status"] == "undone"  # idempotent


def test_contradictory_feedback_is_kept_and_roughly_cancels():
    client, _ = onboarded_client()
    rec = recs(client)[10]
    first = send(client, rec["id"], label="not_relevant")
    second = send(client, rec["id"], label="relevant")
    assert (first["status"], second["status"]) == ("applied", "applied")
    final = next(r for r in recs(client) if r["id"] == rec["id"])
    assert abs(final["score"]["overall"] - rec["score"]["overall"]) < 0.15


def test_feedback_of_one_company_never_changes_another_nor_the_global_model():
    digest = model_digest()
    a, _ = onboarded_client()
    b, me_b = onboarded_client()
    b_before = {r["id"]: (r["score"]["overall"], r["rank"]) for r in recs(b)}
    for item in recs(a)[:3]:
        send(a, item["id"], label="not_relevant")
    b_after = {r["id"]: (r["score"]["overall"], r["rank"]) for r in recs(b)}
    assert b_after == b_before
    assert model_digest() == digest
    with session_scope() as s:
        assert (
            s.scalar(
                select(PersonalizedModel).where(
                    PersonalizedModel.organization_id == uuid.UUID(me_b["organization_id"])
                )
            )
            is None
        )
    # B ne voit ni ne peut annuler les retours de A
    fb_a = a.get("/api/v1/feedback").json()["items"][0]
    assert b.get(f"/api/v1/feedback/{fb_a['id']}").status_code == 404
    assert b.post(f"/api/v1/feedback/{fb_a['id']}/undo").status_code == 404
    assert b.get("/api/v1/feedback").json()["items"] == []


def test_rate_limit_and_validation(monkeypatch):
    client, _ = onboarded_client()
    items = recs(client)
    monkeypatch.setattr(fs, "MAX_FEEDBACK_PER_MINUTE", 2)
    send(client, items[0]["id"], label="relevant")
    send(client, items[1]["id"], label="relevant")
    limited = client.post(
        "/api/v1/feedback",
        json={
            "recommendation_id": items[2]["id"],
            "idempotency_key": uuid.uuid4().hex,
            "label": "relevant",
        },
    )
    assert limited.status_code == 429
    empty = client.post(
        "/api/v1/feedback",
        json={"recommendation_id": items[2]["id"], "idempotency_key": uuid.uuid4().hex},
    )
    assert empty.status_code in (422, 429)
    out_of_range = client.post(
        "/api/v1/feedback",
        json={
            "recommendation_id": items[2]["id"],
            "idempotency_key": uuid.uuid4().hex,
            "desired_score": 120,
        },
    )
    assert out_of_range.status_code == 422


def test_failed_feedback_can_be_retried_once():
    client, _ = onboarded_client()
    rec = recs(client)[0]
    fb = send(client, rec["id"], label="not_relevant")
    with session_scope() as s:  # simulate un échec avant application
        ev = s.get(FeedbackEvent, uuid.UUID(fb["id"]))
        s.execute(delete(PersonalizedModel).where(PersonalizedModel.company_id == ev.company_id))
        ev.status, ev.personalized_version_after = "failed", None
    retried = client.post(f"/api/v1/feedback/{fb['id']}/retry")
    assert retried.status_code == 202
    assert client.get(f"/api/v1/feedback/{fb['id']}").json()["status"] == "applied"
    again = client.post(f"/api/v1/feedback/{fb['id']}/retry").json()
    assert again["personalized_version_after"] == 1  # pas de second apprentissage


class FakeProducer:
    def __init__(self, fail: bool = False) -> None:
        self.fail, self.sent = fail, []

    def produce(self, topic, key, value, on_delivery):
        self.sent.append((topic, key, json.loads(value)))
        on_delivery(
            "broker indisponible" if self.fail and "dead-letter" not in topic else None, None
        )

    def flush(self, timeout):
        return 0


def test_outbox_carries_versioned_events_without_free_text_and_is_relayed():
    client, me = onboarded_client()
    rec = recs(client)[0]
    send(client, rec["id"], label="not_relevant", comment="texte libre à ne pas diffuser")
    org = me["organization_id"]
    with session_scope() as s:
        events = s.scalars(select(OutboxEvent).where(OutboxEvent.key.like(f"{org}:%"))).all()
        topics = {e.topic for e in events}
        assert {"feedback.received", "ranking.updated", "company.profile.updated"} <= topics
        for e in events:
            assert e.payload["schema_version"] == "1.0" and e.payload["event_id"] == str(e.id)
            assert "texte libre" not in json.dumps(e.payload, ensure_ascii=False)
        ids = {e.id for e in events}

    failing = FakeProducer(fail=True)
    with session_scope() as s:
        for e in s.scalars(select(OutboxEvent).where(OutboxEvent.id.in_(ids))):
            e.attempts = outbox_relay.MAX_ATTEMPTS - 1
        s.flush()
        outbox_relay.relay_once(failing, s)
        dead = s.scalars(select(OutboxEvent).where(OutboxEvent.id.in_(ids))).all()
        assert all(e.dead_lettered for e in dead)
        assert any("feedback.dead-letter" in t for t, _, _ in failing.sent)
        for e in dead:  # remis en file pour le cas nominal
            e.dead_lettered, e.attempts, e.next_attempt_at = False, 0, None

    ok = FakeProducer()
    with session_scope() as s:
        outbox_relay.relay_once(ok, s)
        published = s.scalars(select(OutboxEvent).where(OutboxEvent.id.in_(ids))).all()
        assert all(e.published_at is not None for e in published)
    keys = {k.decode() for _, k, _ in ok.sent}
    assert all(k.startswith(f"{org}:") for k in keys if k.startswith(org))


def test_sse_stream_delivers_the_processed_feedback_to_its_organization_only():
    client, _ = onboarded_client()
    other, _ = onboarded_client()
    rec = recs(client)[0]
    received: list[dict] = []
    others: list[dict] = []
    ready = threading.Event()

    def listen(c: TestClient, sink: list[dict]) -> None:
        with c.stream("GET", "/api/v1/recommendations/events") as stream:
            for line in stream.iter_lines():
                if line.startswith(": connect"):
                    ready.set()
                if line.startswith("data: "):
                    sink.append(json.loads(line[6:]))
                    return

    listener = threading.Thread(target=listen, args=(client, received), daemon=True)
    intruder = threading.Thread(target=listen, args=(other, others), daemon=True)
    listener.start()
    intruder.start()
    assert ready.wait(10)
    fb = send(client, rec["id"], label="not_relevant")
    listener.join(timeout=10)
    assert received and received[0]["feedback_id"] == fb["id"]
    assert received[0]["status"] == "applied"
    assert "organization_id" not in received[0]
    intruder.join(timeout=1)
    assert others == []


def test_a_judgment_with_nothing_to_learn_still_sets_the_tender_aside():
    client, me = onboarded_client()
    items = recs(client)
    fb = send(client, items[0]["id"], label="not_relevant", reason_codes=["availability"])
    assert fb["status"] == "ignored" and "rien à apprendre" in fb["detail"]
    after = {r["id"]: r for r in recs(client)}
    assert after[items[0]["id"]]["rank"] == len(after)
    assert after[items[0]["id"]]["user_judgment"] == "not_relevant"
    with session_scope() as s:  # aucun modèle personnalisé créé : rien n'a été appris
        assert (
            s.scalar(
                select(PersonalizedModel).where(
                    PersonalizedModel.organization_id == uuid.UUID(me["organization_id"])
                )
            )
            is None
        )


# --- non-régressions (relecture du 29/11/2026) ------------------------------------------


class DownProducer(FakeProducer):
    """Broker indisponible pour tout, dead-letter compris."""

    def produce(self, topic, key, value, on_delivery):
        self.sent.append((topic, key, json.loads(value)))
        on_delivery("broker indisponible", None)


def test_a_broker_outage_never_loses_an_event():
    client, me = onboarded_client()
    send(client, recs(client)[0]["id"], label="not_relevant")
    org = me["organization_id"]
    with session_scope() as s:
        ids = [e.id for e in s.scalars(select(OutboxEvent).where(OutboxEvent.key.like(f"{org}:%")))]
        for e in s.scalars(select(OutboxEvent).where(OutboxEvent.id.in_(ids))):
            e.attempts = outbox_relay.MAX_ATTEMPTS - 1
    with session_scope() as s:
        outbox_relay.relay_once(DownProducer(), s)
    with session_scope() as s:
        rows = s.scalars(select(OutboxEvent).where(OutboxEvent.id.in_(ids))).all()
        assert all(not e.dead_lettered and e.published_at is None for e in rows)
        assert all(e.next_attempt_at is not None for e in rows)  # retentés plus tard


def test_undoing_an_ignored_judgment_restores_the_ranking():
    client, _ = onboarded_client()
    first = recs(client)[0]
    fb = send(client, first["id"], label="not_relevant", reason_codes=["availability"])
    assert fb["status"] == "ignored"
    assert next(r for r in recs(client) if r["id"] == first["id"])["rank"] > 1
    client.post(f"/api/v1/feedback/{fb['id']}/undo")
    back = next(r for r in recs(client) if r["id"] == first["id"])
    assert back["rank"] == 1 and back["user_judgment"] is None


def test_concurrent_requests_with_one_idempotency_key_record_one_feedback():
    client, _ = onboarded_client()
    rec = recs(client)[2]
    key = uuid.uuid4().hex
    results: list[int] = []

    def post() -> None:
        r = client.post(
            "/api/v1/feedback",
            json={"recommendation_id": rec["id"], "idempotency_key": key, "label": "relevant"},
        )
        results.append(r.status_code)

    threads = [threading.Thread(target=post) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(code == 202 for code in results), results
    with session_scope() as s:
        count = s.scalars(select(FeedbackEvent).where(FeedbackEvent.idempotency_key == key)).all()
        assert len(count) == 1
