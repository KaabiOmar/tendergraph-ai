"""Mesures sur jugements humains : classement noté de 0 à 3 et accord entre annotateurs."""

from __future__ import annotations

import pytest

from ai.evaluation.annotation_metrics import agreement, consensus, ranking_metrics, weighted_kappa


def test_consensus_is_the_mean_of_annotators():
    assert consensus([3, 2]) == 2.5 and consensus([]) is None


def test_ranking_metrics_on_graded_judgments():
    grades = {"c": {"n1": 3, "n2": 0, "n3": 2}}
    metrics = ranking_metrics(
        {"good": {"c": ["n1", "n3", "n2"]}, "bad": {"c": ["n2", "n3", "n1"]}}, grades
    )
    assert metrics["good"]["nDCG@10"] == 1.0 and metrics["good"]["MRR"] == 1.0
    assert metrics["bad"]["MRR"] == 0.5 and metrics["bad"]["nDCG@10"] < 1.0
    assert metrics["good"]["P@5"] == pytest.approx(2 / 3, abs=1e-3)


def test_unjudged_notices_are_ignored_not_counted_as_irrelevant():
    metrics = ranking_metrics({"m": {"c": ["unknown", "n1"]}}, {"c": {"n1": 2}})
    assert metrics["m"]["P@5"] == 1.0 and metrics["m"]["MRR"] == 1.0


def test_weighted_kappa_reference_values():
    assert weighted_kappa([(0, 0), (1, 1), (2, 2), (3, 3)]) == 1.0
    assert weighted_kappa([(0, 3), (3, 0), (1, 2), (2, 1)]) == -1.0
    assert weighted_kappa([(2, 2)]) is None  # trop peu de paires
    assert weighted_kappa([(1, 1), (1, 1)]) is None  # une seule note : accord attendu total


def test_agreement_summary():
    summary = agreement([(0, 0), (1, 2), (3, 3), (2, 0)])
    assert summary == {
        "items": 4,
        "exact": 0.5,
        "within_one": 0.75,
        "relevant_agreement": 0.5,
        "weighted_kappa": 0.583,
    }
    assert agreement([])["exact"] is None
