"""Comptes, onboarding et profil versionné contre la vraie base (docker compose).

Les API externes (SIRENE, BOAMP) sont remplacées par des réponses réelles
enregistrées (`tests/fixtures/recorded/`) : aucun appel réseau.

    uv run --env-file .env pytest -m integration backend/tests/test_onboarding_integration.py
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from backend.app import account_routes
from backend.app.auth import MAX_FAILED_LOGINS, SESSION_COOKIE
from backend.app.main import create_app
from backend.tests import support
from ingestion.sirene.client import find_by_siren
from storage.database.models import (
    AuditLog,
    Company,
    MatchRun,
    Organization,
    ProfileVersion,
    Recommendation,
    Tender,
    User,
)
from storage.database.session import session_scope

pytestmark = pytest.mark.integration

if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL absent", allow_module_level=True)

FIXTURES = Path(__file__).parents[2] / "tests/fixtures/recorded"
PASSWORD = "un-mot-de-passe-de-test"
_emails: list[str] = []


@pytest.fixture(autouse=True)
def _cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("PRIVATE_STORAGE_URI", f"file://{tmp_path}")
    yield
    support.cleanup()
    with session_scope() as session:
        orgs = session.scalars(
            select(Organization.id).where(Organization.name.like("test-onboarding-%"))
        ).all()
        if orgs:
            session.execute(delete(Organization).where(Organization.id.in_(orgs)))
        if _emails:
            session.execute(delete(User).where(User.email.in_(_emails)))
    _emails.clear()


def new_client() -> TestClient:
    return TestClient(create_app())


def signup(client: TestClient | None = None, **over) -> tuple[TestClient, dict]:
    client = client or new_client()
    email = f"onboarding-{uuid.uuid4()}@example.test"
    _emails.append(email)
    body = {
        "email": email,
        "password": PASSWORD,
        "organization_name": f"test-onboarding-{uuid.uuid4()}",
    } | over
    response = client.post("/api/v1/auth/signup", json=body)
    assert response.status_code == 201, response.text
    return client, response.json()


def patch(client: TestClient, company_id: str, step: str, data: dict, **extra):
    return client.patch(
        f"/api/v1/companies/{company_id}/onboarding",
        json={"patch": {"step": step, "data": data}} | extra,
    )


# --- comptes ----------------------------------------------------------------------------


def test_signup_opens_a_session_and_an_empty_profile():
    client, me = signup()
    assert client.cookies.get(SESSION_COOKIE)
    assert me["role"] == "owner" and not me["onboarding_completed"]
    assert me["onboarding_step"] == "identity"
    assert client.get("/api/v1/auth/me").json()["email"] == me["email"]
    state = client.get(f"/api/v1/companies/{me['company_id']}/onboarding").json()
    assert state["profile_version"] == 0 and state["services"] == []
    assert not state["completeness"]["can_complete"]
    # Rien n'est inventé : les champs non renseignés restent inconnus
    assert state["capacity"]["headcount"] is None
    assert state["preferences"]["max_amount_eur"] is None


def test_signup_rejects_duplicates_and_weak_passwords():
    _, me = signup()
    dup = new_client().post(
        "/api/v1/auth/signup",
        json={"email": me["email"].upper(), "password": PASSWORD, "organization_name": "x-x"},
    )
    assert dup.status_code == 409
    weak = new_client().post(
        "/api/v1/auth/signup",
        json={"email": "a@b.fr", "password": "court", "organization_name": "x-x"},
    )
    assert weak.status_code == 422


def test_login_logout_and_rate_limit():
    _, me = signup()
    client = new_client()
    ok = client.post("/api/v1/auth/login", json={"email": me["email"], "password": PASSWORD})
    assert ok.status_code == 200 and client.get("/api/v1/auth/me").status_code == 200

    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401

    attacker = new_client()
    for _ in range(MAX_FAILED_LOGINS):
        bad = attacker.post(
            "/api/v1/auth/login", json={"email": me["email"], "password": "mauvais-mot-de-passe"}
        )
        assert bad.status_code == 401
    locked = attacker.post("/api/v1/auth/login", json={"email": me["email"], "password": PASSWORD})
    assert locked.status_code == 429
    with session_scope() as session:
        actions = session.scalars(
            select(AuditLog.action).where(
                AuditLog.organization_id == uuid.UUID(me["organization_id"])
            )
        ).all()
    assert {"auth.signup", "auth.login"} <= set(actions)


def test_private_routes_require_a_session_and_reject_foreign_origins():
    anonymous = new_client()
    for path in ("/api/v1/recommendations", "/api/v1/companies/me", "/api/v1/opportunities"):
        assert anonymous.get(path).status_code == 401
    client, me = signup()
    foreign = client.patch(
        f"/api/v1/companies/{me['company_id']}/onboarding",
        json={"patch": {"step": "identity", "data": {"name": "X"}}},
        headers={"Origin": "https://evil.example"},
    )
    assert foreign.status_code == 403


# --- onboarding -------------------------------------------------------------------------


def test_wizard_persists_each_step_and_resumes_where_it_stopped():
    client, me = signup()
    cid = me["company_id"]
    r = patch(
        client,
        cid,
        "identity",
        {"name": "Atelier Web", "website": "https://atelier.example", "languages": ["fr", "en"]},
        current_step="domains",
    )
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["identity"]["website"] == "https://atelier.example"
    assert state["provenance"]["website"]["source"] == "declared"
    assert state["current_step"] == "domains"

    patch(client, cid, "domains", {"sectors": ["Site internet"], "contract_types": ["SERVICES"]})
    services = [
        {
            "name": "Refonte de sites publics",
            "description": "Conception et développement de sites accessibles (RGAA)",
            "technologies": ["Drupal"],
            "keywords": ["accessibilité"],
        }
    ]
    assert patch(client, cid, "services", {"services": services}).status_code == 200
    # Sauvegarde automatique idempotente : renvoyer la même étape ne duplique rien
    again = patch(client, cid, "services", {"services": services}).json()
    assert len(again["services"]) == 1

    resumed = new_client()
    resumed.post("/api/v1/auth/login", json={"email": me["email"], "password": PASSWORD})
    state = resumed.get(f"/api/v1/companies/{cid}/onboarding").json()
    assert state["current_step"] == "services"
    assert state["domains"]["sectors"] == ["Site internet"]
    assert state["services"][0]["technologies"] == ["Drupal"]


def test_invalid_step_data_is_rejected_by_the_server():
    client, me = signup()
    bad = patch(
        client,
        me["company_id"],
        "preferences",
        {"min_amount_eur": 50000, "max_amount_eur": 1000},
    )
    assert bad.status_code == 422
    unknown_field = patch(client, me["company_id"], "capacity", {"headcount": 3, "salaire": 1})
    assert unknown_field.status_code == 422


def test_completion_versions_the_profile_and_rematches_only_when_needed():
    client, me = signup()
    cid = me["company_id"]
    patch(
        client,
        cid,
        "services",
        {
            "services": [
                {
                    "name": "Développement et maintenance de sites internet",
                    "description": "Refonte, hébergement et tierce maintenance applicative web",
                    "technologies": ["Drupal", "WordPress"],
                }
            ]
        },
    )
    early = client.post(f"/api/v1/companies/{cid}/onboarding/complete")
    assert early.status_code == 422 and "zone" in early.json()["detail"]

    patch(client, cid, "locations", {"locations": [], "nationwide": True})
    first = client.post(f"/api/v1/companies/{cid}/onboarding/complete")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["profile_version"] == 1 and body["new_version"] and body["match_job_id"]

    # Le matching a tourné (tâche de fond exécutée par le TestClient) sur le profil déclaré
    run = client.get(f"/api/v1/matches/{body['match_job_id']}").json()
    assert run["status"] == "succeeded", run
    recs = client.get("/api/v1/recommendations?limit=5").json()
    assert recs["items"], "un profil déclaré doit produire des recommandations"
    with session_scope() as session:
        params = session.get(MatchRun, uuid.UUID(body["match_job_id"])).params
    assert params["anchors"]["service"] == 1 and params["anchors"]["reference"] == 0
    assert client.get("/api/v1/auth/me").json()["onboarding_completed"]

    unchanged = client.post(f"/api/v1/companies/{cid}/onboarding/complete").json()
    assert unchanged == {"profile_version": 1, "new_version": False, "match_job_id": None}

    patch(client, cid, "identity", {"name": "Atelier Web", "website": "https://a.example"})
    cosmetic = client.post(f"/api/v1/companies/{cid}/onboarding/complete").json()
    assert cosmetic["new_version"] and cosmetic["match_job_id"] is None

    patch(
        client,
        cid,
        "preferences",
        {"excluded_sectors": ["Nettoyage"], "max_amount_eur": 500000, "strict_criteria": []},
    )
    relevant = client.post(f"/api/v1/companies/{cid}/onboarding/complete").json()
    assert relevant["profile_version"] == 3 and relevant["match_job_id"]
    versions = client.get(f"/api/v1/companies/{cid}/profile-versions").json()
    assert [v["version"] for v in versions] == [3, 2, 1]
    assert versions[-1]["reason"] == "onboarding_completed"


def test_strict_zone_excludes_known_out_of_zone_tenders():
    client, me = signup()
    cid = me["company_id"]
    patch(client, cid, "domains", {"sectors": ["Site internet"]})
    patch(
        client,
        cid,
        "locations",
        {"locations": [{"kind": "intervention_zone", "department": "75"}]},
    )
    patch(client, cid, "preferences", {"strict_criteria": ["intervention_zone"]})
    job = client.post(f"/api/v1/companies/{cid}/onboarding/complete").json()["match_job_id"]
    assert client.get(f"/api/v1/matches/{job}").json()["status"] == "succeeded"
    with session_scope() as session:
        run = session.get(MatchRun, uuid.UUID(job))
        assert run.params["anchors"]["declared_profile"] == 1
        assert run.params["excluded"].get("outside_zone", 0) > 0
        deps = session.execute(
            select(Tender.departments)
            .join(Recommendation, Recommendation.tender_id == Tender.id)
            .where(Recommendation.match_run_id == run.id)
        ).scalars()
        for tender_deps in deps:
            assert not tender_deps or "75" in tender_deps


def test_members_cannot_edit_and_other_organizations_cannot_see():
    _, owner = signup()
    cid = owner["company_id"]
    member = support.client_for(uuid.UUID(owner["organization_id"]), role="member")
    assert member.get(f"/api/v1/companies/{cid}/onboarding").status_code == 200
    assert patch(member, cid, "capacity", {"headcount": 4}).status_code == 403

    intruder, _ = signup()
    assert intruder.get(f"/api/v1/companies/{cid}/onboarding").status_code == 404
    assert patch(intruder, cid, "capacity", {"headcount": 4}).status_code == 404
    assert intruder.post(f"/api/v1/companies/{cid}/onboarding/complete").status_code == 404


# --- documents --------------------------------------------------------------------------


def test_documents_are_private_typed_by_content_and_deduplicated():
    client, me = signup()
    cid = me["company_id"]
    pdf = b"%PDF-1.4\n% attestation de test\n"
    up = client.post(
        f"/api/v1/companies/{cid}/documents",
        data={"kind": "attestation_fiscale", "expires_on": "2020-01-01"},
        files={"file": ("../../attestation.pdf", pdf, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc = up.json()
    assert doc["filename"] == "attestation.pdf" and doc["expired"] is True
    assert doc["content_type"] == "application/pdf" and not doc["validated"]

    dup = client.post(
        f"/api/v1/companies/{cid}/documents",
        data={"kind": "other"},
        files={"file": ("copie.pdf", pdf, "application/pdf")},
    )
    assert dup.status_code == 409
    disguised = client.post(
        f"/api/v1/companies/{cid}/documents",
        data={"kind": "other"},
        files={"file": ("cv.pdf", b"MZ\x90\x00binaire", "application/pdf")},
    )
    assert disguised.status_code == 422

    content = client.get(f"/api/v1/companies/{cid}/documents/{doc['id']}/content")
    assert content.content == pdf and content.headers["cache-control"] == "private, no-store"
    intruder, _ = signup()
    assert intruder.get(f"/api/v1/companies/{cid}/documents/{doc['id']}/content").status_code == 404

    assert client.delete(f"/api/v1/companies/{cid}/documents/{doc['id']}").status_code == 204
    assert client.get(f"/api/v1/companies/{cid}/onboarding").json()["documents"] == []


# --- SIRENE et marchés remportés (réponses réelles enregistrées) ------------------------


class FakeSirene:
    def lookup(self, siren):
        payload = json.loads((FIXTURES / "sirene/search_480980358.json").read_text())
        return find_by_siren(payload, siren)

    def close(self):
        pass


class FakeBoamp:
    def export_where(self, where):
        return json.loads((FIXTURES / "boamp/export_2026-11-13_sample.json").read_text())["records"]

    def close(self):
        pass


def test_sirene_prefill_is_applied_only_on_confirmed_fields():
    client, me = signup()
    cid = me["company_id"]
    client.app.dependency_overrides[account_routes.sirene_client] = FakeSirene
    suggestion = client.get("/api/v1/sirene/480980358").json()
    assert suggestion["naf_code"] == "63.12Z" and "ne prouve" in suggestion["naf_note"]
    # Consultation seule : rien n'est écrit
    state = client.get(f"/api/v1/companies/{cid}/onboarding").json()
    assert state["identity"]["siren"] is None

    applied = client.post(
        f"/api/v1/companies/{cid}/sirene/apply",
        json={"siren": "480980358", "fields": ["siret", "naf_code", "headquarters"]},
    ).json()
    assert applied["identity"]["siret"] == suggestion["siret"]
    assert applied["identity"]["name"] != "ADIMEO"  # champ non confirmé : inchangé
    assert applied["provenance"]["naf_code"]["source"] == "sirene"
    [hq] = [loc for loc in applied["locations"] if loc["kind"] == "headquarters"]
    assert hq["department"] == "75" and hq["source"] == "sirene"
    assert client.get("/api/v1/sirene/000000000").status_code == 404


def test_award_import_keeps_only_notices_naming_the_company():
    client, me = signup()
    cid = me["company_id"]
    client.app.dependency_overrides[account_routes.boamp_client] = FakeBoamp
    candidates = client.get(
        f"/api/v1/companies/{cid}/award-candidates", params={"name": "MARTIN ENVIRONNEMENT"}
    ).json()
    assert [c["idweb"] for c in candidates] == ["26-109796"]
    assert candidates[0]["awardee_mentions"] == ["MARTIN ENVIRONNEMENT"]

    result = client.post(
        f"/api/v1/companies/{cid}/award-imports",
        json={"name": "MARTIN ENVIRONNEMENT", "idweb": ["26-109796", "26-110493"]},
    ).json()
    assert result == {"imported": 1, "skipped": 1}  # 26-110493 n'est pas une attribution
    state = client.get(f"/api/v1/companies/{cid}/onboarding").json()
    [ref] = state["references"]
    assert ref["origin"] == "boamp_award" and ref["validated"]
    derived = {s["label"]: s for s in state["skills"]}
    assert derived["Déchetterie (exploitation)"]["occurrences"] == 1
    assert not derived["Déchetterie (exploitation)"]["validated"]

    # L'entreprise confirme une compétence déduite et en déclare une autre
    skill_id = derived["Déchetterie (exploitation)"]["id"]
    state = patch(
        client,
        cid,
        "skills",
        {"declared": [{"label": "Tri sélectif", "level": "expert"}], "validated_ids": [skill_id]},
    ).json()
    labels = {s["label"]: s for s in state["skills"]}
    assert labels["Déchetterie (exploitation)"]["validated"]
    assert labels["Tri sélectif"]["kind"] == "declared"
    assert labels["Tri sélectif"]["level"] == "expert"

    again = client.get(
        f"/api/v1/companies/{cid}/award-candidates", params={"name": "MARTIN ENVIRONNEMENT"}
    ).json()
    assert again[0]["already_imported"]


def test_demo_company_keeps_its_completed_profile():
    with session_scope() as session:
        company = session.scalar(select(Company).where(Company.name == "ADIMEO"))
        if company is None:
            pytest.skip("profil de démonstration absent : make demo-profile")
        assert company.onboarding_completed_at is not None
        assert session.scalar(
            select(ProfileVersion.id).where(ProfileVersion.company_id == company.id)
        )


# --- non-régressions (relecture du 29/11/2026) ------------------------------------------


def test_download_works_with_non_latin1_filenames():
    client, me = signup()
    cid = me["company_id"]
    doc = client.post(
        f"/api/v1/companies/{cid}/documents",
        data={"kind": "assurance"},
        files={"file": ("Attestation d\u2019assurance 2026.pdf", b"%PDF-1.4 x", "application/pdf")},
    ).json()
    response = client.get(f"/api/v1/companies/{cid}/documents/{doc['id']}/content")
    assert response.status_code == 200
    header = response.headers["content-disposition"]
    assert 'filename="Attestation dassurance 2026.pdf"' in header
    assert "filename*=UTF-8''Attestation%20d%E2%80%99assurance" in header


def test_removing_an_award_removes_the_skills_it_justified():
    client, me = signup()
    cid = me["company_id"]
    client.app.dependency_overrides[account_routes.boamp_client] = FakeBoamp
    client.post(
        f"/api/v1/companies/{cid}/award-imports",
        json={"name": "MARTIN ENVIRONNEMENT", "idweb": ["26-109796"]},
    )
    [ref] = client.get(f"/api/v1/companies/{cid}/onboarding").json()["references"]
    assert client.delete(f"/api/v1/companies/{cid}/references/{ref['id']}").status_code == 204
    state = client.get(f"/api/v1/companies/{cid}/onboarding").json()
    assert [s for s in state["skills"] if s["kind"] != "declared"] == []


def test_sirene_for_another_company_clears_an_inconsistent_siret():
    client, me = signup()
    cid = me["company_id"]
    patch(client, cid, "identity", {"name": "X", "siren": "123456789", "siret": "12345678900011"})
    client.app.dependency_overrides[account_routes.sirene_client] = FakeSirene
    applied = client.post(
        f"/api/v1/companies/{cid}/sirene/apply", json={"siren": "480980358", "fields": ["naf_code"]}
    )
    assert applied.status_code == 200
    identity = applied.json()["identity"]
    assert identity["siren"] == "480980358" and identity["siret"] is None
    assert client.get(f"/api/v1/companies/{cid}/onboarding").status_code == 200


class ChangedSirene(FakeSirene):
    """SIRENE après coup : activité changée, siège déménagé, entreprise cessée."""

    def lookup(self, siren):
        from dataclasses import replace

        found = super().lookup(siren)
        return found and replace(
            found, naf_code="62.01Z", headquarters_postal_code="69003",
            headquarters_city="LYON", headquarters_department="69", active=False,
        )  # fmt: skip


def test_sirene_recheck_reports_changes_and_closure_without_touching_the_profile():
    client, me = signup()
    cid = me["company_id"]
    base = f"/api/v1/companies/{cid}/sirene"
    assert client.post(f"{base}/check").status_code == 422  # pas encore de SIREN
    assert client.get(f"{base}/check").json()["checked_at"] is None

    client.app.dependency_overrides[account_routes.sirene_client] = FakeSirene
    client.post(
        f"{base}/apply", json={"siren": "480980358", "fields": ["name", "naf_code", "headquarters"]}
    )
    first = client.get(f"{base}/check").json()
    assert first["active"] is True and first["checked_at"]
    # Champs non appliqués à l'onboarding : proposés, jamais imposés
    assert {d["field"] for d in first["differences"]} == {"siret", "legal_form", "size_band"}

    client.app.dependency_overrides[account_routes.sirene_client] = ChangedSirene
    checked = client.post(f"{base}/check").json()
    assert checked["active"] is False
    found = {d["field"]: d for d in checked["differences"]}
    assert (found["naf_code"]["profile"], found["naf_code"]["sirene"]) == ("63.12Z", "62.01Z")
    assert found["headquarters"]["sirene"] == "69003 LYON"
    state = client.get(f"/api/v1/companies/{cid}/onboarding").json()
    assert state["identity"]["naf_code"] == "63.12Z"  # rien n'est écrit sans confirmation

    client.post(
        f"{base}/apply", json={"siren": "480980358", "fields": ["naf_code", "headquarters"]}
    )
    after = {d["field"] for d in client.get(f"{base}/check").json()["differences"]}
    assert after == {"siret", "legal_form", "size_band"}

    intruder, _ = signup()
    assert intruder.get(f"{base}/check").status_code == 404
    assert intruder.post(f"{base}/check").status_code in (403, 404)


def test_periodic_sirene_recheck_stores_status_without_changing_the_profile():
    from scripts.sirene_recheck import recheck

    client, me = signup()
    cid = me["company_id"]
    client.app.dependency_overrides[account_routes.sirene_client] = FakeSirene
    client.post(
        f"/api/v1/companies/{cid}/sirene/apply", json={"siren": "480980358", "fields": ["naf_code"]}
    )

    stats = recheck(ChangedSirene())
    assert stats["checked"] >= 1 and stats["ceased"] >= 1 and stats["errors"] == 0
    check = client.get(f"/api/v1/companies/{cid}/sirene/check").json()
    assert check["active"] is False and "naf_code" in {d["field"] for d in check["differences"]}
    state = client.get(f"/api/v1/companies/{cid}/onboarding").json()
    assert state["identity"]["naf_code"] == "63.12Z"
