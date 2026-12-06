"""Bid Assistant (analyse) contre la vraie base : dossier, import, exigences, matrice.

Les fichiers importés sont SYNTHÉTIQUES (générés par les tests) ; l'appel
d'offres auquel le dossier est rattaché est un vrai avis en base.
"""

from __future__ import annotations

import hashlib
import io
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from backend.app.main import create_app
from backend.tests import support
from storage.database.models import Organization, SavedOpportunity, Tender, User
from storage.database.session import session_scope
from tests.unit.test_bid_analysis import RC, docx_bytes, minimal_pdf, zip_bytes

pytestmark = pytest.mark.integration

if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL absent", allow_module_level=True)

PREFIX = "test-bid-"
_emails: list[str] = []


@pytest.fixture(autouse=True)
def _cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("PRIVATE_STORAGE_URI", f"file://{tmp_path}")
    yield
    support.cleanup()
    with session_scope() as s:
        s.execute(delete(Organization).where(Organization.name.like(f"{PREFIX}%")))
        if _emails:
            s.execute(delete(User).where(User.email.in_(_emails)))
    _emails.clear()


def new_org() -> tuple[TestClient, dict]:
    client = TestClient(create_app())
    email = f"{PREFIX}{uuid.uuid4()}@example.test"
    _emails.append(email)
    me = client.post(
        "/api/v1/auth/signup",
        json={
            "email": email,
            "password": "mot-de-passe-test-2",
            "organization_name": f"{PREFIX}{uuid.uuid4()}",
        },
    ).json()
    return client, me


def a_tender() -> str:
    with session_scope() as s:
        tender_id = s.scalar(select(Tender.id).where(Tender.notice_type == "APPEL_OFFRE"))
    if tender_id is None:
        pytest.skip("aucun appel d'offres en base")
    return str(tender_id)


def bpu_bytes() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Désignation", "Quantité", "Prix unitaire HT", "Total HT"])
    ws.append(["Journée de développement", 10, None, "=B2*C2"])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def dce_zip() -> bytes:
    return zip_bytes(
        {
            "DCE/RC_consultation.docx": docx_bytes([(line, None) for line in RC.split("\n")]),
            "DCE/BPU.xlsx": bpu_bytes(),
            "DCE/plan_scanne.pdf": minimal_pdf([""]),
            "__MACOSX/DCE/._RC.docx": b"x",
        }
    )


def test_full_analysis_flow_keeps_human_decisions():
    client, me = new_org()
    tender = a_tender()
    created = client.post("/api/v1/applications", json={"tender_id": tender})
    assert created.status_code == 201
    app = created.json()
    assert app["status"] == "created"
    again = client.post("/api/v1/applications", json={"tender_id": tender})
    assert again.status_code == 200 and again.json()["id"] == app["id"]
    with session_scope() as s:  # le pipeline commercial suit
        saved = s.scalar(
            select(SavedOpportunity).where(
                SavedOpportunity.organization_id == uuid.UUID(me["organization_id"])
            )
        )
        assert saved.status == "preparing"

    base = f"/api/v1/applications/{app['id']}"
    # Mêmes octets aux deux envois : un DOCX ou un XLSX regénéré embarque un horodatage
    # à la seconde, donc des octets (et une empreinte) différents
    archive = dce_zip()
    up = client.post(
        f"{base}/documents", files=[("files", ("DCE.zip", archive, "application/zip"))]
    )
    assert up.status_code == 201, up.text
    files = {f["filename"]: f for f in up.json()["files"]}
    assert set(files) == {"RC_consultation.docx", "BPU.xlsx", "plan_scanne.pdf"}
    assert files["RC_consultation.docx"]["doc_type"] == "reglement_consultation"
    assert files["BPU.xlsx"]["doc_type"] == "bpu"
    assert files["BPU.xlsx"]["archive_path"] == "DCE.zip/DCE/BPU.xlsx"
    assert not files["plan_scanne.pdf"]["readable"]
    assert any("OCR" in i for i in files["plan_scanne.pdf"]["issues"])
    duplicate = client.post(
        f"{base}/documents", files=[("files", ("DCE.zip", archive, "application/zip"))]
    )
    assert len(duplicate.json()["duplicates"]) == 3, duplicate.json()
    assert duplicate.json()["files"] == []

    original = client.get(f"{base}/documents/{files['BPU.xlsx']['id']}/content")
    # L'original est conservé à l'octet près
    assert hashlib.sha256(original.content).hexdigest() == files["BPU.xlsx"]["sha256"]
    assert original.headers["cache-control"] == "private, no-store"

    analysis = client.post(f"{base}/analyze").json()
    assert analysis["status"] == "requirements_extracted" and analysis["extracted"] >= 8
    reqs = client.get(f"{base}/requirements").json()
    dc1 = next(r for r in reqs if r["expected_document"] == "dc1")
    assert dc1["source_name"] == "RC_consultation.docx" and dc1["excerpt"]
    assert dc1["code"].startswith("REQ-") and not dc1["validated"]

    # L'utilisateur valide le DC1, corrige le DC4, rejette une contrainte, ajoute une exigence
    client.patch(
        f"{base}/requirements/{dc1['id']}", json={"validated": True, "status": "to_complete"}
    )
    dc4 = next(r for r in reqs if r["expected_document"] == "dc4")
    client.patch(
        f"{base}/requirements/{dc4['id']}", json={"description": "DC4 si sous-traitance déclarée"}
    )
    lang = next(r for r in reqs if r["data"].get("constraint") == "language")
    client.patch(f"{base}/requirements/{lang['id']}", json={"rejected": True})
    manual = client.post(
        f"{base}/requirements",
        json={"category": "administrative", "description": "Fournir une attestation de visite"},
    ).json()
    assert manual["method"] == "human" and manual["validated"]

    second = client.post(f"{base}/analyze").json()
    assert second["kept"] >= 3
    after = {r["code"]: r for r in client.get(f"{base}/requirements").json()}
    assert after[dc1["code"]]["validated"] and after[dc1["code"]]["status"] == "to_complete"
    assert after[dc4["code"]]["description"] == "DC4 si sous-traitance déclarée"
    assert manual["code"] in after
    pieces = [r for r in after.values() if r["kind"] == "piece"]
    assert len({r["expected_document"] for r in pieces}) == len(pieces)  # pas de doublon


def test_compliance_matrix_reflects_the_company_library_and_exports(tmp_path):
    client, me = new_org()
    app = client.post("/api/v1/applications", json={"tender_id": a_tender()}).json()
    base = f"/api/v1/applications/{app['id']}"
    client.post(f"{base}/documents", files=[("files", ("DCE.zip", dce_zip(), "application/zip"))])
    text = RC + "\nUn extrait Kbis de moins de trois mois est exigé.\n"
    client.post(f"{base}/documents", files=[("files", ("RC2.txt", text.encode(), "text/plain"))])
    client.post(f"{base}/analyze")
    client.post(
        f"/api/v1/companies/{me['company_id']}/documents",
        data={"kind": "kbis", "title": "Kbis novembre 2026", "expires_on": "2099-01-01"},
        files={"file": ("kbis.pdf", b"%PDF-1.4 kbis", "application/pdf")},
    )
    matrix = client.get(f"{base}/compliance").json()
    rows = {
        r["requirement"]["expected_document"]: r
        for r in matrix["rows"]
        if r["requirement"]["kind"] == "piece"
    }
    assert (
        rows["kbis"]["status"] == "information_available"
        and "Kbis novembre 2026" in rows["kbis"]["evidence"]
    )
    assert rows["memoire_technique"]["status"] == "to_complete"
    assert matrix["blocking"] >= 1 and sum(matrix["summary"].values()) == len(matrix["rows"])

    from openpyxl import load_workbook

    xlsx = client.get(f"{base}/compliance.xlsx")
    assert xlsx.status_code == 200
    ws = load_workbook(io.BytesIO(xlsx.content)).active
    assert ws["A2"].value == "Code" and ws.max_row == len(matrix["rows"]) + 2


def test_other_organizations_and_members_are_kept_out():
    owner, me = new_org()
    app = owner.post("/api/v1/applications", json={"tender_id": a_tender()}).json()
    base = f"/api/v1/applications/{app['id']}"
    up = owner.post(
        f"{base}/documents", files=[("files", ("RC.txt", RC.encode(), "text/plain"))]
    ).json()
    file_id = up["files"][0]["id"]
    owner.post(f"{base}/analyze")

    intruder, _ = new_org()
    for path in ("", "/documents", "/requirements", "/compliance", f"/documents/{file_id}/content"):
        assert intruder.get(f"{base}{path}").status_code == 404, path
    assert intruder.post(f"{base}/analyze").status_code == 404
    assert intruder.get("/api/v1/applications").json()["items"] == []

    member = support.client_for(uuid.UUID(me["organization_id"]), role="member")
    assert member.get(base).status_code == 200
    refused = member.post(f"{base}/documents", files=[("files", ("x.txt", b"x", "text/plain"))])
    assert refused.status_code == 403


def test_dangerous_archives_are_refused_without_storing_anything():
    client, _ = new_org()
    app = client.post("/api/v1/applications", json={"tender_id": a_tender()}).json()
    base = f"/api/v1/applications/{app['id']}"
    evil = zip_bytes({"../../evil.txt": b"x", "RC.txt": RC.encode()})
    result = client.post(
        f"{base}/documents", files=[("files", ("evil.zip", evil, "application/zip"))]
    ).json()
    assert result["files"] == [] and any("refusée" in s for s in result["skipped"])
    assert client.post(f"{base}/analyze").status_code == 409  # rien à analyser


def test_forms_to_fill_are_not_read_as_tender_rules():
    """Le texte d'un formulaire DC1 vierge ne produit aucune exigence (c'est un modèle)."""
    from pathlib import Path

    client, _ = new_org()
    app = client.post("/api/v1/applications", json={"tender_id": a_tender()}).json()
    base = f"/api/v1/applications/{app['id']}"
    form = (
        Path(__file__).parents[2]
        / "tests/fixtures/recorded/forms/DC4_2023_Duree_contrat_sous_traitance.docx"
    ).read_bytes()
    rc = b"Le candidat fournira un memoire technique."
    client.post(f"{base}/documents", files=[("files", ("DC4_formulaire.docx", form, "application/octet-stream")),
                                             ("files", ("RC.txt", rc, "text/plain"))])  # fmt: skip
    client.post(f"{base}/analyze")
    sources = {r["source_name"] for r in client.get(f"{base}/requirements").json()}
    assert sources == {"RC.txt"}
