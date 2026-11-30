"""Annotation du classement : progression, notes, accord, isolation entre organisations.

Les avis sont SYNTHÉTIQUES (construits ici) : seule la mécanique est testée ; la
construction du jeu réel (`ai.evaluation.annotation_pool`) est vérifiée à part.
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from ai.evaluation.annotation_pool import PoolItem
from backend.app import annotation_service as svc
from backend.app.main import create_app
from storage.database.models import Organization, OrganizationMember, User, UserSession
from storage.database.session import session_scope

pytestmark = pytest.mark.integration

if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL absent", allow_module_level=True)

PREFIX = "test-annotation-"
_emails: list[str] = []


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    with session_scope() as s:
        s.execute(delete(Organization).where(Organization.name.like(f"{PREFIX}%")))
        if _emails:
            s.execute(delete(User).where(User.email.in_(_emails)))
    _emails.clear()


def signup() -> tuple[TestClient, dict]:
    client = TestClient(create_app())
    email = f"{PREFIX}{uuid.uuid4()}@example.test"
    _emails.append(email)
    me = client.post(
        "/api/v1/auth/signup",
        json={
            "email": email,
            "password": "mot-de-passe-test-4",
            "organization_name": f"{PREFIX}{uuid.uuid4()}",
        },
    ).json()
    return client, me


def join(client_me: dict, organization_id: str) -> None:
    """Rattache un compte à une autre organisation (pas d'invitation dans le prototype)."""
    with session_scope() as s:
        user_id = uuid.UUID(client_me["user_id"])
        s.add(
            OrganizationMember(
                organization_id=uuid.UUID(organization_id), user_id=user_id, role="member"
            )
        )
        s.execute(
            update(UserSession)
            .where(UserSession.user_id == user_id)
            .values(organization_id=uuid.UUID(organization_id))
        )


def item(company: str, uid: str, ranks: dict[str, int], won: bool = False) -> PoolItem:
    return PoolItem(
        company_ref=company,
        company_label=f"Entreprise {company}",
        profile=[{"title": "Maintenance d'un site web", "published_on": "2026-01-10"}],
        notice={"tender_uid": uid, "title": f"Avis {uid}", "published_on": "2026-06-01"},
        ranks=ranks,
        won=won,
    )


def campaign_for(organization_id: str) -> str:
    items = [
        item("a", "n1", {"bm25": 1, "model": 2}, won=True),
        item("a", "n2", {"bm25": 2, "model": 1}),
        item("a", "n3", {"bm25": 3}),
    ]
    with session_scope() as s:
        c = svc.create_campaign(
            s, uuid.UUID(organization_id), f"{PREFIX}campagne", {"companies": 1, "depth": 3}, items
        )
        return str(c.id)


def test_annotators_judge_blind_in_order_and_can_correct():
    client, me = signup()
    cid = campaign_for(me["organization_id"])
    [listed] = client.get("/api/v1/annotation/campaigns").json()
    assert (listed["items"], listed["my_judgments"]) == (3, 0)

    task = client.get(f"/api/v1/annotation/campaigns/{cid}/task").json()
    first = task["item"]
    assert first["position"] == 1 and first["notice"]["title"] == "Avis n1"
    assert "ranks" not in first and "won" not in first  # aveugle : ni méthode ni issue

    nxt = client.put(f"/api/v1/annotation/items/{first['id']}/judgment", json={"grade": 3}).json()
    assert nxt["item"]["position"] == 2 and nxt["campaign"]["my_judgments"] == 1
    assert (
        client.put(
            f"/api/v1/annotation/items/{first['id']}/judgment", json={"grade": 4}
        ).status_code
        == 422
    )

    # Revenir sur une note : elle est remplacée, pas ajoutée
    again = client.get(
        f"/api/v1/annotation/campaigns/{cid}/task", params={"item_id": first["id"]}
    ).json()
    assert again["my_grade"] == 3
    client.put(
        f"/api/v1/annotation/items/{first['id']}/judgment",
        json={"grade": 2, "comment": "plutôt adjacent"},
    )
    assert client.get("/api/v1/annotation/campaigns").json()[0]["my_judgments"] == 1

    for _ in range(2):
        current = client.get(f"/api/v1/annotation/campaigns/{cid}/task").json()["item"]
        client.put(f"/api/v1/annotation/items/{current['id']}/judgment", json={"grade": 0})
    assert client.get(f"/api/v1/annotation/campaigns/{cid}/task").json()["item"] is None


def test_report_metrics_and_agreement_between_two_members():
    owner, me = signup()
    cid = campaign_for(me["organization_id"])
    colleague, other = signup()
    join(other, me["organization_id"])

    votes = {"n1": (3, 3), "n2": (0, 1), "n3": (2, 2)}
    for client, k in ((owner, 0), (colleague, 1)):
        for _ in range(3):
            current = client.get(f"/api/v1/annotation/campaigns/{cid}/task").json()["item"]
            uid = current["notice"]["tender_uid"]
            client.put(
                f"/api/v1/annotation/items/{current['id']}/judgment", json={"grade": votes[uid][k]}
            )

    # Un simple membre ne voit pas les résultats pendant la campagne (ils trahiraient l'issue)
    assert colleague.get(f"/api/v1/annotation/campaigns/{cid}/report").status_code == 403
    assert colleague.get("/api/v1/annotation/campaigns").json()[0]["can_view_report"] is False
    report = owner.get(f"/api/v1/annotation/campaigns/{cid}/report").json()
    assert report["annotators"] == 2 and report["judged_items"] == 3
    # BM25 : n1 (3), n2 (0,5), n3 (2) -> P@5 = 2/3 ; modèle : n2 puis n1 -> MRR = 1/2
    assert report["methods"]["bm25"]["P@5"] == pytest.approx(0.667, abs=1e-3)
    assert report["methods"]["model"]["MRR"] == 0.5
    assert report["agreement"]["items"] == 3 and report["agreement"]["within_one"] == 1.0
    assert report["won_judged"] == 1 and report["won_judged_relevant"] == 1


def test_campaigns_are_isolated_between_organizations():
    owner, me = signup()
    cid = campaign_for(me["organization_id"])
    first = owner.get(f"/api/v1/annotation/campaigns/{cid}/task").json()["item"]
    intruder, _ = signup()
    assert intruder.get("/api/v1/annotation/campaigns").json() == []
    assert intruder.get(f"/api/v1/annotation/campaigns/{cid}/task").status_code == 404
    assert intruder.get(f"/api/v1/annotation/campaigns/{cid}/report").status_code == 404
    assert (
        intruder.put(
            f"/api/v1/annotation/items/{first['id']}/judgment", json={"grade": 1}
        ).status_code
        == 404
    )
    with session_scope() as s:
        assert (
            s.scalar(
                select(OrganizationMember.id).where(
                    OrganizationMember.organization_id == uuid.UUID(me["organization_id"])
                )
            )
            is not None
        )


def test_llm_judgments_are_reported_apart_and_compared_with_humans():
    owner, me = signup()
    cid = campaign_for(me["organization_id"])
    with session_scope() as s:
        from storage.database.models import AnnotationItem

        items = {
            i.tender_uid: i.id
            for i in s.scalars(
                select(AnnotationItem).where(AnnotationItem.campaign_id == uuid.UUID(cid))
            )
        }
        rows = [
            {"item_id": str(items[u]), "grade": g, "reason": "test"}
            for u, g in (("n1", 3), ("n2", 0), ("n3", 1))
        ]
        assert svc.record_llm_judgments(s, uuid.UUID(cid), "modele-test", "grille-v1", rows) == 3
        with pytest.raises(svc.AnnotationError):
            svc.record_llm_judgments(
                s,
                uuid.UUID(cid),
                "modele-test",
                "grille-v1",
                [{"item_id": str(uuid.uuid4()), "grade": 1}],
            )

    report = owner.get(f"/api/v1/annotation/campaigns/{cid}/report").json()
    assert report["judged_items"] == 0 and report["annotators"] == 0  # rien d'humain
    assert report["llm"]["model"] == "modele-test" and report["llm"]["judged_items"] == 3
    assert (
        report["llm"]["methods"]["bm25"]["MRR"] == 1.0
        and report["llm"]["agreement_with_humans"] is None
    )

    first = owner.get(f"/api/v1/annotation/campaigns/{cid}/task").json()["item"]
    owner.put(f"/api/v1/annotation/items/{first['id']}/judgment", json={"grade": 3})
    after = owner.get(f"/api/v1/annotation/campaigns/{cid}/report").json()
    assert after["llm"]["agreement_with_humans"]["items"] == 1 and after["judged_items"] == 1
