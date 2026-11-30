"""Conditions et critères lus dans les avis (avis réels enregistrés + textes observés)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai.extraction.notice_terms import (
    NoticeTerms,
    documents_in,
    extract_boamp,
    extract_ted,
    weighted_criteria,
)

ROOT = Path(__file__).parents[1] / "fixtures/recorded"
BOAMP = {
    r["idweb"]: r
    for r in json.loads((ROOT / "boamp/export_2026-11-13_sample.json").read_text())["records"]
}
TED = {
    n["publication-number"]: n
    for n in json.loads((ROOT / "ted/search_2026-11_sample.json").read_text())["notices"]
}


def weights(terms: NoticeTerms) -> list[tuple[str, float | None]]:
    return [(c.label, c.weight) for c in terms.award_criteria]


def test_eforms_structured_criteria_duration_and_lots():
    terms = extract_boamp(BOAMP["26-109701"]["donnees"])
    assert terms.source_format == "EFORMS"
    assert weights(terms) == [
        ("Prix des prestations", 50.0),
        ("Valeur technique des offres", 40.0),
        ("Performance en matière de développement durable", 10.0),
    ]
    assert [c.kind for c in terms.award_criteria] == ["price", "quality", "quality"]
    assert terms.criteria_vary_by_lot and terms.lots == 8 and terms.duration_months == 48.0


def test_mapa_weighted_criteria_and_variants():
    terms = extract_boamp(BOAMP["26-110492"]["donnees"])
    assert weights(terms) == [
        ("Prix des prestations", 65.0),
        ("Valeur technique de l'offre", 30.0),
        ("Valeur environnementale", 5.0),
    ]
    assert terms.duration_months == 12.0 and terms.variants_allowed is False


def test_fnsimple_capacities_variants_and_lots():
    terms = extract_boamp(BOAMP["26-110493"]["donnees"])
    assert (
        terms.selection[0].kind == "technical"
        and "règlement de la consultation" in terms.selection[0].text
    )
    assert terms.variants_allowed is True and terms.lots == 2 and terms.duration_months == 2.0


def test_rectificatif_without_terms_gives_nothing():
    assert extract_boamp(BOAMP["26-110752"]["donnees"]) is None
    assert extract_boamp("{pas du json") is None and extract_boamp(None) is None


def test_ted_flat_lists_are_split_by_lot():
    terms = extract_ted(TED["756664-2026"])  # 3 lots, mêmes critères
    assert weights(terms) == [
        ("Valeur technique", 50.0),
        ("Valeur environnementale", 10.0),
        ("Prix", 40.0),
    ]
    assert not terms.criteria_vary_by_lot and terms.lots == 3 and terms.duration_months == 48.0
    mixed = extract_ted(TED["757091-2026"])  # 2 lots, critères différents, en points
    assert [c.weight for c in mixed.award_criteria] == [50.0, 40.0, 10.0]
    assert mixed.criteria_vary_by_lot and {c.unit for c in mixed.award_criteria} == {"points"}


def test_ted_selection_texts_give_the_cited_documents():
    terms = extract_ted(TED["756532-2026"])
    assert {"Références de prestations similaires", "Chiffre d'affaires", "Effectifs"} <= set(
        terms.documents
    )
    assert terms.duration_months == 21.0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1. Critère Prix des prestations pondéré à 65 %.\n2. Critère Valeur technique pondéré à 35 %.",
         [("Prix des prestations", 65.0), ("Valeur technique", 35.0)]),
        ("60,00 %\tLa valeur technique\n30,00 %\tLe critère prix\n10,00 %\tLe critère environnemental",
         [("valeur technique", 60.0), ("prix", 30.0), ("environnemental", 10.0)]),
        ("60,00 %\tLa valeur technique 30,00 % Le critère prix 10,00 % Le critère environnemental",
         [("valeur technique", 60.0), ("prix", 30.0), ("environnemental", 10.0)]),
        ("Prix - 40 Valeur technique - 50 Performance environnementale - 10",
         [("Prix", 40.0), ("Valeur technique", 50.0), ("Performance environnementale", 10.0)]),
        ("Prix : 60 % ; Valeur technique : 40 %", [("Prix", 60.0), ("Valeur technique", 40.0)]),
    ],
)  # fmt: skip
def test_weighted_criteria_in_free_text(text, expected):
    assert [(c.label, c.weight) for c in weighted_criteria(text)] == expected


@pytest.mark.parametrize(
    "text",
    [
        "énoncé dans le Rc",
        "Prix 45 % Qualité 40 %",  # total de 85 : jamais affiché comme pondération
        "Délai - 30 jours Prix - 70",  # « 30 jours » n'est pas un poids
        "",
    ],
)
def test_inconsistent_or_missing_weights_are_not_invented(text):
    assert weighted_criteria(text) == []


def test_documents_use_the_bid_assistant_vocabulary():
    found = documents_in(["Extrait K-bis de moins de 3 mois, attestation d'assurance et DC1"])
    assert found == ["Lettre de candidature (DC1)", "Extrait Kbis", "Attestation d'assurance"]


# --- régressions relevées en revue (cas réels, réduits) -------------------------------


def _eforms(lot_terms: dict) -> str:
    notice = {"cac:ProcurementProjectLot": [{"cac:TenderingTerms": lot_terms}]}
    return json.dumps({"EFORMS": {"ContractNotice": notice}})


def _sub(name, description, weight, kind="quality"):
    param = {
        "efac:AwardCriterionParameter": {
            "efbc:ParameterCode": {"#text": "per-exa"},
            "efbc:ParameterNumeric": str(weight),
        }
    }
    return {
        "cbc:AwardingCriterionTypeCode": {"#text": kind},
        "cbc:Name": {"#text": name} if name else None,
        "cbc:Description": {"#text": description},
        "ext:UBLExtensions": {
            "ext:UBLExtension": {"ext:ExtensionContent": {"efext:EformsExtension": param}}
        },
    }


def test_eforms_structured_criteria_are_not_doubled_by_the_free_text():
    raw = _eforms({"cac:AwardingTerms": {"cac:AwardingCriterion": {
        "cbc:Description": {"#text": "Prix (80%) Valeur technique (20%)"},
        "cac:SubordinateAwardingCriterion": [_sub("Prix", "voir RC", 80, "price"), _sub("Valeur technique", "voir RC", 20)],
    }}})  # fmt: skip
    assert weights(extract_boamp(raw)) == [("Prix", 80.0), ("Valeur technique", 20.0)]


def test_eforms_label_prefers_the_name_and_never_shows_a_bare_number():
    raw = _eforms({"cac:AwardingTerms": {"cac:AwardingCriterion": {"cac:SubordinateAwardingCriterion": [
        _sub("Animation commerciale", "Voir règlement de consultation", 40),
        _sub(None, "60", 60, "price"),
    ]}}})  # fmt: skip
    assert weights(extract_boamp(raw)) == [("Animation commerciale", 40.0), ("Prix", 60.0)]


@pytest.mark.parametrize(
    "text",
    [
        "Valeur technique au vu des fiches 1 à 4 du mémoire technique renseigné : 50%\n"
        "Prix : 40%\nAspect environnemental fiche 5 du mémoire technique renseigné : 10%",
        "Valeur technique (soit 60 % de la note technique, soit 20 %, soit 20 %)",
    ],
)
def test_fragment_labels_fall_back_to_the_notice_text(text):
    assert weighted_criteria(text) == []


def _ted(labels, numbers, kinds, codes, names=None):
    record = {
        "award-criterion-description-lot": {"fra": labels},
        "award-criterion-number-lot": numbers,
        "award-criterion-type-lot": kinds,
        "award-criterion-number-weight-lot": codes,
    }
    if names:
        record["award-criterion-name-lot"] = {"fra": names}
    return record


def test_ted_generic_labels_or_inconsistent_totals_show_nothing():
    generic = _ted(
        ["Voir le règlement", "Voir le règlement"],
        ["70", "30"],
        ["quality", "price"],
        ["per-exa"] * 2,
    )
    assert weights(extract_ted(generic)) == [("Qualité", 70.0), ("Prix", 30.0)]  # types structurés
    same = _ted(["Voir le règlement"] * 2, ["70", "30"], ["quality", "quality"], ["per-exa"] * 2)
    assert extract_ted(same) is None
    odd = _ted(["Valeur technique", "Environnement", "Prix"] * 2, ["12", "1", "7"] * 2,
               ["quality", "quality", "price"] * 2, ["per-exa"] * 6)  # fmt: skip
    assert extract_ted(odd) is None  # 20 % au total : faux, jamais affiché


def test_ted_points_lots_restart_when_the_first_criterion_comes_back():
    lots = _ted(
        ["Valeur technique", "Prix"] * 3, ["12", "8"] * 3, ["quality", "price"] * 3, ["poi-exa"] * 6
    )
    terms = extract_ted(lots)
    assert [(c.label, c.weight) for c in terms.award_criteria] == [
        ("Valeur technique", 12.0),
        ("Prix", 8.0),
    ]
    assert not terms.criteria_vary_by_lot
