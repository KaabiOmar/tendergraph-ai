"""Bid Assistant (production) contre la vraie base : trois modes, versions, contrôles, export.

Les fichiers du DCE et le formulaire importés sont SYNTHÉTIQUES (générés par les
tests, technique uniquement) ; le profil de l'entreprise et l'avis sont en base.
Le remplissage des vrais formulaires officiels est testé à part
(`test_official_forms.py`).
"""

from __future__ import annotations

import io
import os
import uuid
import zipfile

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from backend.app.main import create_app
from storage.database.models import Organization, Tender, User
from storage.database.session import session_scope
from tests.unit.test_bid_analysis import docx_bytes

pytestmark = pytest.mark.integration

if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL absent", allow_module_level=True)

PREFIX = "test-gen-"
_emails: list[str] = []
RC = (
    "Le candidat devra fournir la lettre de candidature (DC1) et un extrait Kbis.\n"
    "L'offre comprendra le bordereau des prix unitaires (BPU) et un mémoire technique.\n"
    "Le mémoire technique ne devra pas dépasser 30 pages et comprendra les parties suivantes :\n"
    "1. Compréhension du besoin\n2. Méthodologie proposée\n3. Références"
)


@pytest.fixture(autouse=True)
def _cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("PRIVATE_STORAGE_URI", f"file://{tmp_path}")
    yield
    with session_scope() as s:
        s.execute(delete(Organization).where(Organization.name.like(f"{PREFIX}%")))
        if _emails:
            s.execute(delete(User).where(User.email.in_(_emails)))
    _emails.clear()


def onboarded() -> tuple[TestClient, dict]:
    client = TestClient(create_app())
    email = f"{PREFIX}{uuid.uuid4()}@example.test"
    _emails.append(email)
    me = client.post(
        "/api/v1/auth/signup",
        json={
            "email": email,
            "password": "mot-de-passe-test-3",
            "organization_name": f"{PREFIX}{uuid.uuid4()}",
        },
    ).json()
    cid = me["company_id"]
    patches = (
        ("identity", {"name": "Atelier Test", "siret": "12345678900011", "siren": "123456789"}),
        (
            "services",
            {
                "services": [
                    {"name": "Refonte de sites", "description": "Conception et développement"}
                ]
            },
        ),
    )
    for step, data in patches:
        r = client.patch(
            f"/api/v1/companies/{cid}/onboarding", json={"patch": {"step": step, "data": data}}
        )
        assert r.status_code == 200, r.text
    return client, me


def dc1_form() -> bytes:
    """Formulaire SYNTHÉTIQUE au format d'un DC1 (libellés + cellules vides)."""
    doc = Document()
    doc.add_heading("Lettre de candidature (DC1)", 0)
    doc.add_paragraph("Objet de la consultation : ..............................")
    table = doc.add_table(rows=3, cols=2)
    for i, label in enumerate(["Dénomination sociale :", "Numéro SIRET :", "Date et signature :"]):
        table.cell(i, 0).text = label
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def bpu() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "BPU"
    ws.append(["N°", "Désignation", "Quantité", "Prix unitaire HT", "Total HT"])
    ws.append([1, "Journée de développement", 10, None, "=C2*D2"])
    ws.append([None, "Total", None, None, "=SUM(E2:E2)"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def prepared(client: TestClient, extra: list[tuple[str, bytes]] | None = None) -> str:
    with session_scope() as s:
        tender_id = s.scalar(select(Tender.id).where(Tender.notice_type == "APPEL_OFFRE"))
    app = client.post("/api/v1/applications", json={"tender_id": str(tender_id)}).json()
    base = f"/api/v1/applications/{app['id']}"
    files = [
        (
            "files",
            (
                "RC.docx",
                docx_bytes([(line, None) for line in RC.split("\n")]),
                "application/octet-stream",
            ),
        )
    ]
    files += [("files", (name, data, "application/octet-stream")) for name, data in extra or []]
    up = client.post(f"{base}/documents", files=files)
    assert up.status_code == 201, up.text
    assert client.post(f"{base}/analyze").status_code == 200
    return base


def test_three_modes_versions_checks_and_exports():
    client, _ = onboarded()
    base = prepared(client, [("DC1_formulaire.docx", dc1_form()), ("BPU.xlsx", bpu())])
    pieces = {p["piece"]: p for p in client.get(f"{base}/templates").json()["pieces"]}
    assert pieces["memoire_technique"]["mode"] == "imposed_plan"
    assert pieces["memoire_technique"]["max_pages"] == 30
    assert (
        pieces["dc1"]["mode"] == "imposed_file"
        and pieces["dc1"]["file_name"] == "DC1_formulaire.docx"
    )
    assert pieces["bpu"]["mode"] == "imposed_file"

    # --- mode 2 : plan imposé, suivi à la lettre ---
    memo = client.post(f"{base}/generate", json={"piece": "memoire_technique"}).json()
    assert [s["title"] for s in memo["sections"]] == [
        "Compréhension du besoin",
        "Méthodologie proposée",
        "Références",
    ]
    assert memo["current_version"] == 1 and memo["remaining"] > 0
    method = next(s for s in memo["sections"] if s["title"] == "Méthodologie proposée")
    assert "Refonte de sites" in method["content"] and method["sources"]
    if memo["page_count"] is not None:  # LibreOffice présent
        assert memo["page_count"] >= 2
    word = Document(
        io.BytesIO(client.get(f"{base}/generated-documents/{memo['id']}/content").content)
    )
    headings = [p.text for p in word.paragraphs if p.style.name.startswith("Heading")]
    assert headings == ["1. Compréhension du besoin", "2. Méthodologie proposée", "3. Références"]

    refused = client.patch(f"{base}/generated-documents/{memo['id']}", json={"status": "validated"})
    assert refused.status_code == 409 and "À COMPLÉTER" in refused.json()["detail"]

    edited = client.patch(
        f"{base}/generated-documents/{memo['id']}",
        json={"sections": [{"id": method["id"], "content": "Notre démarche, rédigée par nous."}]},
    ).json()
    assert edited["current_version"] == 2
    regenerated = client.post(f"{base}/generate", json={"piece": "memoire_technique"}).json()
    kept = next(s for s in regenerated["sections"] if s["id"] == method["id"])
    assert (
        kept["content"] == "Notre démarche, rédigée par nous." and kept["origin"] == "human_edited"
    )
    assert regenerated["versions"][0]["note"] == "1 section(s) corrigée(s) conservée(s)"
    final = client.patch(
        f"{base}/generated-documents/{memo['id']}",
        json={
            "sections": [
                {"id": s["id"], "content": f"Texte validé : {s['title']}."}
                for s in regenerated["sections"]
            ]
        },
    ).json()
    assert final["remaining"] == 0
    assert (
        client.patch(
            f"{base}/generated-documents/{memo['id']}", json={"status": "validated"}
        ).json()["status"]
        == "validated"
    )

    rows = {
        r["requirement"]["expected_document"]: r
        for r in client.get(f"{base}/compliance").json()["rows"]
        if r["requirement"]["kind"] == "piece"
    }
    assert rows["memoire_technique"]["status"] == "prepared"  # validée -> préparée dans la matrice
    assert rows["dc1"]["status"] == "to_complete"

    # --- mode 1 : formulaire imposé (DOCX) ---
    dc1 = client.post(f"{base}/generate", json={"piece": "dc1"}).json()
    by_label = {m["label"]: m for m in dc1["mapping"]}
    assert by_label["Dénomination sociale :"]["value"] == "Atelier Test"
    assert by_label["Numéro SIRET :"]["value"] == "12345678900011"
    assert by_label["Date et signature :"]["status"] == "never"  # jamais signé par l'outil
    assert all(c["outcome"] != "failed" for c in dc1["fidelity"])
    assert {c["id"] for c in dc1["fidelity"]} >= {"structure", "styles", "untouched_text", "writes"}
    assert (
        client.patch(
            f"{base}/generated-documents/{dc1['id']}", json={"status": "validated"}
        ).status_code
        == 200
    )

    # --- mode 1 : bordereau de prix (XLSX) : aucun prix inventé ---
    grid = client.post(f"{base}/generate", json={"piece": "bpu"}).json()
    [slot] = grid["mapping"]
    assert slot["label"] == "Journée de développement" and slot["value"] is None
    assert (
        client.patch(
            f"{base}/generated-documents/{grid['id']}", json={"status": "validated"}
        ).status_code
        == 409
    )
    priced = client.patch(
        f"{base}/generated-documents/{grid['id']}", json={"values": {slot["id"]: 650}}
    ).json()
    assert priced["mapping"][0]["value"] == 650 and priced["remaining"] == 0
    formulas = next(c for c in priced["fidelity"] if c["id"] == "formulas")
    assert formulas["outcome"] == "passed"
    assert (
        client.patch(
            f"{base}/generated-documents/{grid['id']}", json={"status": "validated"}
        ).status_code
        == 200
    )

    # --- contrôles et exports ---
    checks = client.post(f"{base}/validate").json()
    kbis = next(c for c in checks["checks"] if c["id"] == "presence:kbis")
    assert kbis["outcome"] == "failed" and kbis["blocking"]  # Kbis absent de la base documentaire
    assert not checks["ready"] and checks["summary"]["needs_human"] >= 2

    blocked = client.post(f"{base}/export", json={"kind": "submission"})
    assert blocked.status_code == 409
    draft = client.post(f"{base}/export", json={"kind": "submission", "draft": True}).json()
    assert draft["draft"] and draft["filename"].startswith("BROUILLON_")
    archive = zipfile.ZipFile(io.BytesIO(client.get(draft["download_url"]).content))
    names = archive.namelist()
    assert any(n.endswith("offre/memoire_technique.docx") for n in names)
    assert any(n.endswith("candidature/dc1.docx") for n in names)
    assert any(n.endswith("LISEZMOI_BROUILLON.txt") for n in names)
    assert not any("/dce/" in n or "/controles/" in n for n in names)  # rien d'interne au dépôt

    internal = client.post(f"{base}/export", json={"kind": "internal"}).json()
    inner = zipfile.ZipFile(io.BytesIO(client.get(internal["download_url"]).content)).namelist()
    for part in ("/dce/RC.docx", "/controles/matrice_conformite.xlsx", "/controles/controles.md",
                 "/historique/versions.json", "/historique/sources.json"):  # fmt: skip
        assert any(n.endswith(part) for n in inner), part

    tampered = draft["download_url"].rsplit(".", 1)[0] + ".0000"
    assert client.get(tampered).status_code == 403


def test_template_mode_when_nothing_is_imposed_and_blocked_official_forms():
    client, _ = onboarded()
    with session_scope() as s:
        tender_id = s.scalar(select(Tender.id).where(Tender.notice_type == "APPEL_OFFRE"))
    app = client.post("/api/v1/applications", json={"tender_id": str(tender_id)}).json()
    base = f"/api/v1/applications/{app['id']}"
    text = "Le candidat fournira un mémoire technique et la déclaration du candidat (DC2)."
    client.post(f"{base}/documents", files=[("files", ("RC.txt", text.encode(), "text/plain"))])
    client.post(f"{base}/analyze")
    payload = client.get(f"{base}/templates").json()
    pieces = {p["piece"]: p for p in payload["pieces"]}
    assert pieces["memoire_technique"]["mode"] == "template"
    assert (
        pieces["dc2"]["mode"] == "blocked" and "formulaire officiel DC2" in pieces["dc2"]["reason"]
    )
    assert client.post(f"{base}/generate", json={"piece": "dc2"}).status_code == 409
    assert {t["code"] for t in payload["library"]} >= {"memoire-travaux", "memoire-fournitures"}

    memo = client.post(
        f"{base}/generate", json={"piece": "memoire_technique", "template_code": "memoire-travaux"}
    ).json()
    assert memo["mode"] == "template" and memo["template_ref"] == "memoire-travaux@1.0"
    assert "Organisation du chantier" in [s["title"] for s in memo["sections"]]


def test_other_organizations_cannot_reach_generated_pieces_or_exports():
    owner, _ = onboarded()
    base = prepared(owner)
    memo = owner.post(f"{base}/generate", json={"piece": "memoire_technique"}).json()
    export = owner.post(f"{base}/export", json={"kind": "internal"}).json()
    intruder, _ = onboarded()
    assert intruder.get(f"{base}/generated-documents").status_code == 404
    assert intruder.get(f"{base}/generated-documents/{memo['id']}/content").status_code == 404
    assert intruder.get(export["download_url"]).status_code == 404
    assert intruder.post(f"{base}/generate", json={"piece": "memoire_technique"}).status_code == 404


def test_regeneration_keeps_ids_unique_reports_orphans_and_blocks_unrecognised_grids():
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["Colonne A", "Colonne B"])  # aucun en-tête de bordereau reconnaissable
    empty = io.BytesIO()
    wb.save(empty)
    client, _ = onboarded()
    with session_scope() as s:
        tender_id = s.scalar(select(Tender.id).where(Tender.notice_type == "APPEL_OFFRE"))
    app = client.post("/api/v1/applications", json={"tender_id": str(tender_id)}).json()
    base = f"/api/v1/applications/{app['id']}"
    text = "Le candidat fournira un mémoire technique et le bordereau des prix unitaires (BPU)."
    files = [("files", ("RC.txt", text.encode(), "text/plain")),
             ("files", ("BPU.xlsx", empty.getvalue(), "application/octet-stream"))]  # fmt: skip
    client.post(f"{base}/documents", files=files)
    client.post(f"{base}/analyze")

    assert (
        client.post(
            f"{base}/generate", json={"piece": "memoire_technique", "template_code": "inconnue"}
        ).status_code
        == 422
    )
    memo = client.post(
        f"{base}/generate", json={"piece": "memoire_technique", "template_code": "memoire-travaux"}
    ).json()
    last = memo["sections"][-1]
    client.patch(
        f"{base}/generated-documents/{memo['id']}",
        json={"sections": [{"id": last["id"], "content": "Rédigé par nous."}]},
    )
    switched = client.post(
        f"{base}/generate",
        json={"piece": "memoire_technique", "template_code": "memoire-fournitures"},
    ).json()
    ids = [s["id"] for s in switched["sections"]]
    assert len(ids) == len(set(ids))
    if last["title"] not in [s["title"] for s in switched["sections"]]:
        assert "absente(s) du nouveau plan" in switched["versions"][0]["note"]

    grid = client.post(f"{base}/generate", json={"piece": "bpu"}).json()
    zones = next(c for c in grid["fidelity"] if c["id"] == "zones")
    assert zones["outcome"] == "failed"
    assert (
        client.patch(
            f"{base}/generated-documents/{grid['id']}", json={"status": "validated"}
        ).status_code
        == 409
    )
