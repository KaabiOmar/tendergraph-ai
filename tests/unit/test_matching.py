"""Briques du matching. Données SYNTHÉTIQUES (voir tests/fixtures/synthetic/README.md) :
elles vérifient les calculs, jamais la qualité du classement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from ai.interfaces import RetrievalQuery, Retriever
from ai.matching.bm25 import BM25Index
from ai.matching.scoring import (
    deadline_score,
    geography_score,
    match_score,
    normalize_department,
    relative_scores,
    rrf,
)
from ai.matching.sector import sector_scores
from ai.matching.text import tokenize
from ai.rag.explanations import (
    ChunkRow,
    ReferenceRow,
    common_terms,
    shared_skills,
    to_verify,
    verified_passages,
)

NOW = datetime(2026, 11, 17, 12, tzinfo=UTC)


# --- texte et BM25 ----------------------------------------------------------------


def test_tokenize_strips_accents_stopwords_and_light_plurals():
    assert tokenize("Développement des sites Internet et des applications") == [
        "developp",
        "site",
        "internet",
        "applic",
    ]


def test_bm25_ranks_the_document_sharing_rare_terms_first():
    index = BM25Index(
        ["a", "b", "c"],
        ["maintenance des ascenseurs", "maintenance du site drupal", "nettoyage des locaux"],
    )
    assert isinstance(index, Retriever)
    results = index.search(RetrievalQuery(text="refonte drupal"), k=3)
    assert [c.item_id for c in results] == ["b"]
    assert results[0].method == "bm25"


def test_bm25_max_scores_takes_the_best_query():
    index = BM25Index(["a", "b"], ["site drupal", "logiciel comptable"])
    single = index.scores("drupal")
    both = index.max_scores(["drupal", "comptable"])
    assert both[0] == pytest.approx(single[0])
    assert both[1] > 0


def test_bm25_on_empty_corpus_returns_zero_scores():
    assert BM25Index([], []).scores("drupal") == []


# --- composantes du score ----------------------------------------------------------


def test_rrf_sums_reciprocal_ranks():
    fused = rrf([["a", "b"], ["b", "a"]], k=60)
    assert fused["a"] == pytest.approx(1 / 61 + 1 / 62)
    assert fused["a"] == pytest.approx(fused["b"])


def test_relative_scores_min_max_and_constant_case():
    assert relative_scores({"a": 2.0, "b": 4.0, "c": 3.0}) == {"a": 0.0, "b": 1.0, "c": 0.5}
    assert relative_scores({"a": 1.0, "b": 1.0}) == {"a": 1.0, "b": 1.0}
    assert relative_scores({}) == {}


@pytest.mark.parametrize(
    ("tender", "company", "expected"),
    [
        (["75"], ["75", "59"], 1.0),
        (["92"], ["75"], 0.6),  # Île-de-France
        (["13"], ["75"], 0.3),
        (["2A"], ["2B"], 0.6),  # Corse
        (["1"], ["01"], 1.0),  # code sans zéro
        ([], ["75"], None),  # lieu inconnu : pas de score inventé
        (["75"], [], None),
    ],
)
def test_geography_score(tender, company, expected):
    assert geography_score(tender, company) == expected


@pytest.mark.parametrize(
    ("days", "expected"),
    [(30, 1.0), (21, 1.0), (14, 0.75), (7, 0.5), (3, 0.2), (-1, 0.0)],
)
def test_deadline_score(days, expected):
    assert deadline_score(NOW + timedelta(days=days), NOW) == pytest.approx(expected)


def test_deadline_score_unknown_deadline_is_none():
    assert deadline_score(None, NOW) is None


def test_match_score_ignores_unknown_components_and_never_sets_administrative():
    full = match_score(0.5, 1.0, 1.0)
    assert full.overall == pytest.approx(0.7 * 0.5 + 0.15 + 0.15)
    partial = match_score(0.5, None, None)
    assert partial.overall == pytest.approx(0.5)
    assert partial.geography is None and partial.administrative is None


def test_sector_scores_by_cpv_group_share():
    # groupes des références : {722}, {724, 793}, {722}
    references = [["72212000"], ["72413000", "79340000"], ["72267000"]]
    scores = sector_scores([["72253000"], ["79341000"], ["90910000"], []], references)
    assert scores == pytest.approx([2 / 3, 1 / 3, 0.0, 0.0])


# --- explications ------------------------------------------------------------------


def _unit(*values: float) -> np.ndarray:
    v = np.array(values, dtype=np.float32)
    return v / np.linalg.norm(v)


REF = ReferenceRow(
    id="r1",
    title="Refonte du site internet sous Drupal",
    buyer_name="Acheteur synthétique",
    awarded_on="2026-01-13",
    source_url=None,
    descriptors=["Site internet"],
    cpv_codes=["72413000"],
    embedding=_unit(1, 0, 0),
)


def _chunk(text: str, start: int, vector: np.ndarray) -> ChunkRow:
    return ChunkRow("description", start, start + len(text), text, vector)


def test_passages_need_similarity_lexical_evidence_and_exact_offsets():
    description = "Maintenance du site Drupal. Nettoyage des vitres. Site Drupal du musée."
    close_with_term = _chunk("Maintenance du site Drupal.", 0, _unit(1, 0.1, 0))
    close_no_term = _chunk("Nettoyage des vitres.", 28, _unit(1, 0.1, 0))
    far = _chunk("Site Drupal du musée.", 50, _unit(0, 1, 0))
    wrong_offsets = ChunkRow("description", 3, 20, "Maintenance du site", _unit(1, 0, 0))

    passages = verified_passages(
        [close_with_term, close_no_term, far, wrong_offsets],
        [REF],
        {"description": description},
        threshold=0.8,
        required_stems={"drupal"},
    )

    assert [p["text"] for p in passages] == ["Maintenance du site Drupal."]
    assert passages[0]["reference"]["title"] == REF.title
    assert description[passages[0]["char_start"] : passages[0]["char_end"]] == passages[0]["text"]


def test_no_passage_is_cited_without_references_or_chunks():
    assert verified_passages([], [REF], {"description": "x"}) == []


def test_common_terms_report_positions_in_the_notice():
    text = "Refonte du portail Drupal et hébergement"
    terms = common_terms(text, {"drupal", "heberg"}, {"drupal": 5.0, "heberg": 2.0})
    assert [t["term"] for t in terms] == ["Drupal", "hébergement"]
    assert text[terms[0]["char_start"] : terms[0]["char_end"]] == "Drupal"


def test_shared_skills_are_exact_matches_with_their_source():
    skills = [
        {"label": "Site internet", "kind": "descriptor", "source": "3 avis"},
        {"label": "Logiciel", "kind": "descriptor", "source": "1 avis"},
    ]
    assert shared_skills(["Site internet"], [], skills) == [
        {"label": "Site internet", "kind": "descriptor", "source": "3 avis"}
    ]


def test_to_verify_without_terms_flags_criteria_and_eligibility_and_missing_fields():
    items = to_verify(deadline_known=False, amount_known=True, departments_known=True)
    by_topic = {i["topic"]: i for i in items}
    assert by_topic["Critères d'attribution"]["status"] == "À vérifier"
    assert by_topic["Critères d'éligibilité et pièces exigées"]["status"] == "À vérifier"
    assert "Date limite de réponse" in by_topic and "Montant estimé" not in by_topic


def test_to_verify_repeats_what_the_notice_says():
    terms = {
        "award_criteria": [
            {"label": "Prix", "kind": "price", "weight": 40.0, "unit": "%"},
            {"label": "Valeur technique", "kind": "quality", "weight": 60.0, "unit": "%"},
        ],
        "criteria_vary_by_lot": True,
        "documents": ["Lettre de candidature (DC1)", "Extrait Kbis"],
        "reserved": True,
        "site_visit": "mandatory",
    }
    by_topic = {i["topic"]: i for i in to_verify(True, True, True, terms)}
    criteria = by_topic["Critères d'attribution"]
    assert criteria["status"] == "Extrait de l'avis"
    assert (
        criteria["detail"].startswith("Prix 40 % · Valeur technique 60 %")
        and "varient" in criteria["detail"]
    )
    assert "Extrait Kbis" in by_topic["Pièces citées dans l'avis"]["detail"]
    assert "Critères d'éligibilité et pièces exigées" not in by_topic
    assert by_topic["Marché réservé"]["status"] == "À vérifier"
    assert by_topic["Visite obligatoire"]["status"] == "À vérifier"
    basis = to_verify(True, True, True, {"award_basis": "énoncé dans le RC"})
    assert basis[0] == {
        "topic": "Critères d'attribution",
        "status": "Extrait de l'avis",
        "detail": "énoncé dans le RC",
    }


def test_department_codes_are_normalized_including_boamp_corsica_variants():
    assert normalize_department("6") == "06"
    assert normalize_department("20A") == "2A" and normalize_department(" 20b ") == "2B"
    assert normalize_department("974") == "974"
    assert geography_score(["20A"], ["2A"]) == 1.0
