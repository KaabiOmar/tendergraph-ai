"""API contre la vraie base (docker compose) : isolation entre organisations, pipeline,
retours, matching. Nécessite les données du prototype (`make db-load demo-profile index`).
Chaque client est authentifié par une vraie session (`backend/tests/support.py`).

    uv run --env-file .env pytest -m integration backend/tests
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import delete, select

from backend.tests import support
from storage.database.models import Company, Organization, SavedOpportunity, Tender
from storage.database.session import session_scope

pytestmark = pytest.mark.integration

if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL absent", allow_module_level=True)


@pytest.fixture(scope="module")
def demo_org() -> uuid.UUID:
    with session_scope() as session:
        company = session.scalar(select(Company).where(Company.name == "ADIMEO"))
        if company is None:
            pytest.skip("profil de démonstration absent : make demo-profile")
        return company.organization_id


@pytest.fixture
def other_org():
    """Organisation intruse, supprimée après le test (cascade)."""
    with session_scope() as session:
        org = Organization(name=f"test-isolation-{uuid.uuid4()}")
        session.add(org)
        session.flush()
        session.add(Company(organization_id=org.id, name="Intrus", profile_source="test"))
        org_id = org.id
    yield org_id
    with session_scope() as session:
        session.execute(delete(Organization).where(Organization.id == org_id))


@pytest.fixture(autouse=True)
def _cleanup_users():
    yield
    support.cleanup()


def client_for(org_id: uuid.UUID, monkeypatch=None):
    return support.client_for(org_id)


def test_recommendations_and_detail_for_the_demo_org(demo_org, monkeypatch):
    client = client_for(demo_org, monkeypatch)
    page = client.get("/api/v1/recommendations?limit=5").json()
    if not page["items"]:
        pytest.skip("aucune exécution de matching : POST /matches/run")
    assert [i["rank"] for i in page["items"]] == [1, 2, 3, 4, 5]
    assert page["next_cursor"]
    second = client.get(f"/api/v1/recommendations?limit=5&cursor={page['next_cursor']}").json()
    assert second["items"][0]["rank"] == 6

    detail = client.get(f"/api/v1/recommendations/{page['items'][0]['id']}").json()
    tender = detail["tender"]
    for passage in detail["explanation"]["passages"]:
        source = tender["title"] if passage["field"] == "title" else tender["description"]
        assert source[passage["char_start"] : passage["char_end"]] == passage["text"]
    assert detail["score"]["administrative"] is None


def test_another_org_cannot_see_the_demo_org_recommendations(demo_org, other_org, monkeypatch):
    demo_page = client_for(demo_org, monkeypatch).get("/api/v1/recommendations?limit=1").json()
    if not demo_page["items"]:
        pytest.skip("aucune exécution de matching")
    rec_id = demo_page["items"][0]["id"]

    intruder = client_for(other_org, monkeypatch)
    assert intruder.get(f"/api/v1/recommendations/{rec_id}").status_code == 404
    assert intruder.get("/api/v1/recommendations").json()["items"] == []
    feedback = intruder.post(
        "/api/v1/feedback",
        json={
            "recommendation_id": rec_id,
            "label": "relevant",
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert feedback.status_code == 404
    assert intruder.get("/api/v1/companies/me").json()["name"] == "Intrus"


def test_saving_is_idempotent_and_private(demo_org, other_org, monkeypatch):
    with session_scope() as session:
        tender_id = session.scalar(select(Tender.id).where(Tender.notice_type == "APPEL_OFFRE"))
    intruder = client_for(other_org, monkeypatch)
    first = intruder.post(f"/api/v1/opportunities/{tender_id}/save", json={"notes": "à lire"})
    again = intruder.post(f"/api/v1/opportunities/{tender_id}/save")
    assert (first.status_code, again.status_code) == (201, 200)
    saved_id = first.json()["id"]

    updated = intruder.patch(f"/api/v1/opportunities/{saved_id}", json={"status": "relevant"})
    assert updated.json()["status"] == "relevant" and updated.json()["notes"] == "à lire"

    demo = client_for(demo_org, monkeypatch)
    assert (
        demo.patch(f"/api/v1/opportunities/{saved_id}", json={"status": "won"}).status_code == 404
    )
    assert saved_id not in [o["id"] for o in demo.get("/api/v1/opportunities").json()["items"]]
    with session_scope() as session:
        session.execute(delete(SavedOpportunity).where(SavedOpportunity.id == uuid.UUID(saved_id)))


def test_match_run_is_accepted_and_completes(demo_org, monkeypatch):
    client = client_for(demo_org, monkeypatch)
    job = client.post("/api/v1/matches/run")
    assert job.status_code == 202
    # TestClient exécute les tâches de fond avant de rendre la réponse
    status = client.get(f"/api/v1/matches/{job.json()['job_id']}").json()
    assert status["status"] == "succeeded"
    assert status["candidate_count"] > 0
