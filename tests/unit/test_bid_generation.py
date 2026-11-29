"""Moteur de génération du Bid Assistant : choix du mode, rédaction, formulaires, contrôles.

Fichiers SYNTHÉTIQUES générés par les tests (aucune donnée réelle).
"""

from __future__ import annotations

import io
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from bid_assistant.generation.section_generator import Facts, generate, infer_feeds
from bid_assistant.templates import docx_fields, registry, resolver, xlsx_fields
from bid_assistant.validation import validation_engine as ve


def req(kind, code="EX-1", *, piece=None, mandatory=True, excerpt="", data=None, rejected=False):
    return SimpleNamespace(kind=kind, code=code, expected_document=piece, mandatory=mandatory, excerpt=excerpt,
              description=excerpt or code, data=data or {}, rejected=rejected)  # fmt: skip


def file(name, doc_type, fmt="DOCX", confidence=0.9):
    return SimpleNamespace(id="00000000-0000-0000-0000-000000000001", filename=name, doc_type=doc_type,
              format=fmt, doc_type_confidence=confidence)  # fmt: skip


# --- registre et résolution du mode ---------------------------------------------


def test_registry_default_follows_contract_type():
    assert registry.default_for(["TRAVAUX"]).code == "memoire-travaux"
    assert registry.default_for(["FOURNITURES"]).code == "memoire-fournitures"
    assert registry.default_for(["SERVICES"]).code == "memoire-prestations-intellectuelles"
    assert registry.default_for([]).code == "memoire-prestations-intellectuelles"
    with pytest.raises(KeyError):
        registry.get("inconnue")


def test_resolver_priority_file_then_plan_then_template():
    plan = req(
        "plan",
        "PL-1",
        piece="memoire_technique",
        data={"sections": [{"number": "1.", "title": "A"}]},
    )
    piece = req("piece", "PI-1", piece="memoire_technique")
    cadre = file("Cadre_de_reponse_technique.docx", "modele_reponse")
    assert resolver.resolve("memoire_technique", [piece, plan], [cadre]).mode == "imposed_file"
    res = resolver.resolve("memoire_technique", [piece, plan], [])
    assert res.mode == "imposed_plan" and res.plan[0]["title"] == "A"
    assert resolver.resolve("memoire_technique", [piece], []).mode == "template"
    # Un plan rejeté par l'utilisateur ne compte plus
    rejected = req("plan", "PL-1", piece="memoire_technique", data=plan.data, rejected=True)
    assert resolver.resolve("memoire_technique", [piece, rejected], []).mode == "template"


def test_resolver_never_recreates_official_forms_or_buyer_documents():
    for piece in ("dc1", "dc2", "dc4", "acte_engagement", "bpu", "dpgf", "dqe"):
        res = resolver.resolve(piece, [req("piece", piece=piece)], [])
        assert res.mode == "blocked" and "ne sera pas recréé" in res.reason, piece


def test_resolver_blocks_non_editable_model_and_announced_mandatory_model():
    pdf = file("DC1.pdf", "modele_reponse", fmt="PDF")
    assert resolver.resolve("dc1", [], [pdf]).mode == "blocked"
    announced = req("piece", piece="memoire_technique",
                    excerpt="Le cadre de réponse joint est obligatoire.")  # fmt: skip
    res = resolver.resolve("memoire_technique", [announced], [])
    assert res.mode == "blocked"


def test_resolver_prefers_editable_file_and_reads_page_limit():
    pdf, word = file("BPU.pdf", "bpu", "PDF", 0.99), file("BPU.xlsx", "bpu", "XLSX", 0.6)
    assert resolver.resolve("bpu", [], [pdf, word]).file_name == "BPU.xlsx"
    limit = req(
        "constraint",
        data={"constraint": "page_limit", "max_pages": 20, "applies_to": "memoire_technique"},
    )
    assert resolver.resolve("memoire_technique", [limit], []).max_pages == 20


# --- rédaction des sections -----------------------------------------------------


def test_section_uses_verified_facts_and_marks_what_is_missing():
    facts = Facts(company={"name": "Atelier Test"},
                  services=[{"id": "s1", "name": "Refonte de sites", "description": "Conception"}])  # fmt: skip
    section = generate("s1", "Méthodologie proposée", infer_feeds("Méthodologie proposée"), facts)
    assert "Refonte de sites" in section.content and section.sources
    empty = generate("s2", "Références similaires", ("references",), Facts(company={"name": "X"}))
    assert empty.content.startswith("[À COMPLÉTER") and not empty.sources and empty.missing_fields


def test_section_without_any_feed_is_only_a_marker():
    section = generate("s1", "Partie libre", (), Facts(company={}))
    assert section.content == "[À COMPLÉTER : contenu de la partie « Partie libre »]"


# --- formulaire Word imposé -----------------------------------------------------


def form_docx() -> bytes:
    doc = Document()
    doc.add_heading("Formulaire", 0)
    doc.add_paragraph("Objet de la consultation : ..............................")
    table = doc.add_table(rows=4, cols=2)
    for i, label in enumerate(
        [
            "Dénomination sociale :",
            "Numéro SIRET :",
            "Adresse électronique :",
            "Date et signature :",
        ]
    ):
        table.cell(i, 0).text = label
    doc.add_paragraph("Texte réglementaire à ne pas modifier.")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def test_docx_form_filled_faithfully_never_signed():
    data = form_docx()
    fields = docx_fields.extract_fields(data)
    facts = {"company.name": ("Atelier Test", "Profil"), "company.siret": ("12345678900011", "Profil"),
             "tender.title": ("Refonte du portail", "Avis")}  # fmt: skip
    docx_fields.map_fields(fields, facts, {})
    status = {f.label: f.status for f in fields}
    assert status["Dénomination sociale :"] == "filled"
    assert status["Adresse électronique :"] == "missing"
    assert status["Date et signature :"] == "never"
    filled = docx_fields.fill(data, fields).data
    report = docx_fields.check_fidelity(data, filled, fields)
    assert report.passed, [c for c in report.checks if c.outcome == "failed"]
    text = "\n".join(p.text for p in Document(io.BytesIO(filled)).paragraphs)
    assert "Refonte du portail" in text and "Texte réglementaire à ne pas modifier." in text


def test_docx_fidelity_detects_an_unexpected_change():
    data = form_docx()
    fields = docx_fields.extract_fields(data)
    docx_fields.map_fields(fields, {}, {})
    doc = Document(io.BytesIO(data))
    doc.paragraphs[-1].text = "Texte modifié en douce."
    out = io.BytesIO()
    doc.save(out)
    assert not docx_fields.check_fidelity(data, out.getvalue(), fields).passed


def test_user_override_wins_over_profile():
    data = form_docx()
    fields = docx_fields.extract_fields(data)
    target = next(f for f in fields if f.label == "Adresse électronique :")
    docx_fields.map_fields(fields, {}, {target.id: "contact@example.test"})
    assert target.status == "manual" and target.value == "contact@example.test"


# --- bordereau de prix imposé ---------------------------------------------------


def bpu() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "BPU"
    ws.append(["N°", "Désignation", "Quantité", "Prix unitaire HT", "Total HT"])
    ws.append([1, "Journée de développement", 10, None, "=C2*D2"])
    ws.append([2, "Journée de recette", 4, 500, "=C3*D3"])  # déjà renseignée par l'acheteur
    ws.append([None, "Total", None, None, "=SUM(E2:E3)"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_xlsx_only_empty_price_cells_are_slots_and_formulas_survive():
    data = bpu()
    grid = xlsx_fields.extract_slots(data)
    assert [s.id for s in grid.slots] == ["BPU!D2"] and grid.slots[0].quantity == "10"
    filled = xlsx_fields.fill(data, {"BPU!D2": 650})
    assert load_workbook(io.BytesIO(filled))["BPU"]["D2"].value == 650
    report = xlsx_fields.check_fidelity(data, filled, {"BPU!D2"})
    assert report.passed
    with pytest.raises(ValueError):
        xlsx_fields.fill(data, {"BPU!D3": 1})  # jamais écraser une valeur de l'acheteur
    with pytest.raises(ValueError):
        xlsx_fields.fill(data, {"BPU!E2": 1})  # ni une formule


def test_xlsx_fidelity_flags_writes_outside_the_slots():
    data = bpu()
    wb = load_workbook(io.BytesIO(data))
    wb["BPU"]["B2"] = "Libellé changé"
    out = io.BytesIO()
    wb.save(out)
    failed = {
        c.id
        for c in xlsx_fields.check_fidelity(data, out.getvalue(), set()).checks
        if c.outcome == "failed"
    }
    assert failed == {"cells"}


# --- contrôles avant export -----------------------------------------------------


def doc_ns(status="validated", sections=(), mapping=(), fidelity=(), page_count=None, fmt="DOCX"):
    return SimpleNamespace(status=status, sections=list(sections), mapping=list(mapping), fidelity=list(fidelity),
              page_count=page_count, format=fmt)  # fmt: skip


def test_checks_presence_markers_pages_and_expired_library():
    today = date(2026, 11, 30)
    reqs = [
        req("piece", "PI-1", piece="memoire_technique"),
        req("piece", "PI-2", piece="kbis"),
        req(
            "constraint",
            "CO-1",
            data={"constraint": "page_limit", "max_pages": 10, "applies_to": "memoire_technique"},
        ),
    ]
    memo = doc_ns(sections=[{"content": "[À COMPLÉTER : références]"}], page_count=12)
    library = [
        SimpleNamespace(
            kind=ve.LIBRARY_KIND["kbis"], title="Kbis 2025", expires_on=today - timedelta(days=1)
        )
    ]
    checks = {
        c.id: c for c in ve.run(ve.Inputs(reqs, {"memoire_technique": memo}, library, today=today))
    }
    assert checks["presence:memoire_technique"].outcome == "passed"
    assert (
        checks["presence:kbis"].outcome == "failed" and "expiré" in checks["presence:kbis"].detail
    )
    assert checks["complete:memoire_technique"].blocking
    assert checks["pages:CO-1"].outcome == "failed" and checks["pages:CO-1"].blocking
    assert checks["signatures"].outcome == "needs_human"
    counts = ve.summary(list(checks.values()))
    assert counts["blocking"] == 3


def test_checks_unknown_page_count_is_not_verifiable_and_prices_left_empty_count():
    reqs = [
        req(
            "constraint",
            "CO-1",
            data={"constraint": "page_limit", "max_pages": 10, "applies_to": "memoire_technique"},
        )
    ]
    grid = doc_ns(
        mapping=[{"kind": "price", "value": None}, {"kind": "price", "value": 10}], fmt="XLSX"
    )
    checks = {
        c.id: c for c in ve.run(ve.Inputs(reqs, {"memoire_technique": doc_ns(), "bpu": grid}, []))
    }
    # jamais supposée respectée : une limite obligatoire non mesurée bloque
    assert checks["pages:CO-1"].outcome == "not_verifiable" and checks["pages:CO-1"].blocking
    assert checks["complete:bpu"].detail == "1 champ(s) restant(s)."


def test_rectificatif_and_rejected_requirements():
    reqs = [req("piece", "PI-1", piece="dc1", rejected=True)]
    checks = ve.run(ve.Inputs(reqs, {}, [], tender_changed_after_analysis=True))
    ids = {c.id for c in checks}
    assert "presence:dc1" not in ids and "rectificatif" in ids


# --- durcissements issus de la revue -------------------------------------------


def test_price_zone_of_a_word_form_is_never_filled_and_counts_as_remaining():
    doc = Document()
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Montant HT de l'offre :"
    doc.add_paragraph("Ci-après dénommé « l'acheteur » dans le présent acte.")
    out = io.BytesIO()
    doc.save(out)
    data = out.getvalue()
    fields = docx_fields.extract_fields(data)
    assert [f.label for f in fields] == [
        "Montant HT de l'offre :"
    ]  # pas la citation « l'acheteur »
    docx_fields.map_fields(fields, {"tender.buyer": ("Ville de Test", "Avis")}, {})
    assert fields[0].key == "price" and fields[0].status == "missing" and fields[0].value is None
    from dataclasses import asdict

    grid = doc_ns(mapping=[asdict(f) for f in fields])
    assert ve._markers(grid) == 1
    docx_fields.map_fields(fields, {}, {fields[0].id: "12 000 €"})
    assert ve._markers(doc_ns(mapping=[asdict(f) for f in fields])) == 0


def test_writes_check_fails_when_a_zone_was_not_actually_written():
    data = form_docx()
    fields = docx_fields.extract_fields(data)
    docx_fields.map_fields(fields, {"company.name": ("Atelier Test", "Profil")}, {})
    result = docx_fields.fill(data, fields)
    assert result.written >= {f.id for f in fields if f.status == "filled"}
    report = docx_fields.check_fidelity(data, result.data, fields, written=set())
    writes = next(c for c in report.checks if c.id == "writes")
    assert writes.outcome == "failed"


def test_placeholder_in_header_is_not_a_false_fidelity_failure():
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "Candidat : [Nom du candidat]"
    doc.add_paragraph("Corps du document.")
    out = io.BytesIO()
    doc.save(out)
    data = out.getvalue()
    fields = docx_fields.extract_fields(data)
    docx_fields.map_fields(fields, {"company.name": ("Atelier Test", "Profil")}, {})
    result = docx_fields.fill(data, fields)
    report = docx_fields.check_fidelity(data, result.data, fields, result.written)
    assert report.passed, [c for c in report.checks if c.outcome == "failed"]


def test_unmapped_zone_left_blank_counts_as_remaining():
    grid = doc_ns(
        mapping=[
            {"status": "unmapped", "value": None},
            {"status": "unmapped", "value": "Sans objet"},
        ]
    )
    assert ve._markers(grid) == 1


def test_piece_required_only_by_its_plan_gets_a_presence_check_and_pdf_needs_libreoffice():
    reqs = [
        req("plan", "PL-1", piece="memoire_technique", data={"sections": []}),
        req("constraint", "CO-2", data={"constraint": "format", "format": "PDF"}),
    ]
    checks = {c.id: c for c in ve.run(ve.Inputs(reqs, {}, [], pdf_available=False))}
    assert checks["presence:memoire_technique"].outcome == "failed"
    assert checks["presence:memoire_technique"].blocking
    assert checks["format:CO-2"].outcome == "failed" and checks["format:CO-2"].blocking
