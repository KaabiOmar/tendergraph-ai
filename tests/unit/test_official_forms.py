"""Remplissage des VRAIS formulaires officiels DC1, DC2 et DC4 (mode « modèle imposé »).

Ces formulaires ont révélé des erreurs que les formulaires synthétiques ne montraient
pas : « Adresse internet » prise pour l'adresse postale, chiffre d'affaires rempli
avec le nom de l'acheteur, bloc de signature de l'acheteur rempli, et surtout les
rubriques d'une AUTRE entreprise (sous-traitant, mandataire) remplies avec le profil.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bid_assistant.rendering.docx_renderer import doc_to_docx, soffice
from bid_assistant.templates import docx_fields as df

FORMS = Path(__file__).parents[1] / "fixtures/recorded/forms"
FACTS = {
    "company.name": ("Atelier Test", "Profil"),
    "company.address": ("10 rue de Test, 75011 Paris", "Profil"),
    "company.email": ("contact@example.test", "Profil"),
    "company.phone": ("01 23 45 67 89", "Profil"),
    "company.legal_form": ("SAS", "Profil"),
    "tender.title": ("Refonte du portail", "Avis"),
    "tender.buyer": ("Ville de Test", "Avis"),
}
needs_libreoffice = pytest.mark.skipif(
    soffice() is None, reason="LibreOffice absent : .doc non convertible"
)


def filled(name: str) -> tuple[list[df.Field], df.FidelityReport]:
    data = (FORMS / name).read_bytes()
    if name.endswith(".doc"):
        data = doc_to_docx(data)
    fields = df.extract_fields(data)
    df.map_fields(fields, FACTS, {})
    result = df.fill(data, fields)
    return fields, df.check_fidelity(data, result.data, fields, result.written)


def by_section(fields: list[df.Field], prefix: str) -> dict[str, df.Field]:
    return {f.label[:30]: f for f in fields if (f.section or "").startswith(prefix)}


def common_checks(fields: list[df.Field], report: df.FidelityReport) -> None:
    assert report.passed, [c for c in report.checks if c.outcome == "failed"]
    for f in fields:
        # « Adresse internet » : lien vers les justificatifs, jamais l'adresse postale
        if "internet" in f.label.lower():
            assert f.value != FACTS["company.address"][0], f.label


@needs_libreoffice
def test_dc1_candidate_buyer_and_object_but_never_the_representative():
    fields, report = filled("DC1-2019.doc")
    common_checks(fields, report)
    assert by_section(fields, "A -")["Identification de l’acheteur"].value == "Ville de Test"
    assert by_section(fields, "B -")["Objet de la consultation"].value == "Refonte du portail"
    candidate = by_section(fields, "D -")
    assert candidate["Nom commercial et dénomination"].value == "Atelier Test"
    assert candidate["Adresse électronique"].value == "contact@example.test"
    representative = by_section(fields, "G -")  # mandataire : une autre entreprise
    assert representative and all(f.value is None for f in representative.values())
    # Paragraphe d'explication jamais pris pour une zone du candidat
    assert not any(f.value == "Atelier Test" and f.label.startswith("Afin d") for f in fields)


@needs_libreoffice
def test_dc2_turnover_left_to_the_company():
    fields, report = filled("Formulaire_DC2.doc")
    common_checks(fields, report)
    [turnover] = [f for f in fields if f.label.startswith("Chiffre d’affaires")]
    assert turnover.status == "missing" and turnover.value is None  # saisi par l'entreprise
    assert by_section(fields, "C -")["Forme juridique du candidat in"].value == "SAS"


def test_dc4_subcontractor_block_and_buyer_signature_are_never_filled():
    fields, report = filled("DC4_2023_Duree_contrat_sous_traitance.docx")
    common_checks(fields, report)
    assert by_section(fields, "D -")["Nom commercial et dénomination"].value == "Atelier Test"
    subcontractor = by_section(fields, "E -")
    assert subcontractor and all(f.value is None for f in subcontractor.values())
    [signature] = [f for f in fields if f.label.startswith("Le représentant de l’acheteur")]
    assert signature.status == "never"
    amounts = [f for f in fields if f.label.startswith("Montant")]
    assert amounts and all(f.status == "missing" and f.value is None for f in amounts)
