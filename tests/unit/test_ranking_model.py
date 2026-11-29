"""Modèle de classement : apprentissage, sérialisation, isolation, retours.

Données SYNTHÉTIQUES, réservées à ces tests techniques (comportement du code) :
elles ne mesurent aucune performance métier. Les performances réelles sont dans
`ai/evaluation/reports/ranker.md`.
"""

from __future__ import annotations

import numpy as np
import pytest

from ai.matching.bm25 import BM25Index
from ai.ranking.features import FEATURE_NAMES, CandidateView, ProfileView, compute
from ai.ranking.metrics import ranking_metrics
from ai.ranking.model import ModelIntegrityError, RankingModel

F = len(FEATURE_NAMES)


def synthetic(n: int = 600, seed: int = 1):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, F)).astype(np.float32)
    y = (x[:, 0] + 0.5 * x[:, 1] + rng.normal(scale=0.5, size=n) > 0).astype(int)
    return x, y


@pytest.mark.parametrize("kind", ["sgd", "logreg", "random_forest"])
def test_each_model_learns_a_signal_better_than_chance(kind):
    x, y = synthetic()
    model = RankingModel.new(kind, version=f"t-{kind}").fit(x[:400], y[:400])
    scores = model.predict_proba(x[400:])
    assert ((scores > 0.5) == y[400:]).mean() > 0.75
    relevance = model.relevance(x[400:])
    assert relevance.min() >= 0 and relevance.max() <= 100


def test_training_is_reproducible_with_the_same_seed():
    x, y = synthetic()
    a = RankingModel.new("sgd", version="a", seed=3).fit(x, y).predict_proba(x)
    b = RankingModel.new("sgd", version="b", seed=3).fit(x, y).predict_proba(x)
    assert np.array_equal(a, b)


def test_save_and_load_give_identical_predictions_and_detect_tampering(tmp_path):
    x, y = synthetic()
    model = RankingModel.new("sgd", version="v1").fit(x, y)
    model.save(tmp_path / "v1")
    loaded = RankingModel.load(tmp_path / "v1")
    assert np.array_equal(model.predict_proba(x), loaded.predict_proba(x))
    assert loaded.meta.sha256 == model.meta.sha256

    with (tmp_path / "v1" / "model.joblib").open("ab") as fh:
        fh.write(b"\0")
    with pytest.raises(ModelIntegrityError):
        RankingModel.load(tmp_path / "v1")


def test_personalization_changes_only_the_copy():
    x, y = synthetic()
    global_model = RankingModel.new("sgd", version="global").fit(x, y)
    before = global_model.predict_proba(x).copy()

    org_a = global_model.personalized_copy("org-a")
    org_b = global_model.personalized_copy("org-b")
    # (la mise à jour ciblée de la boucle de retour est testée dans test_personalization)
    candidate = x[:1]
    target = 0 if org_a.predict_proba(candidate)[0] > 0.5 else 1
    for _ in range(30):  # retours répétés de l'organisation A sur un même avis
        org_a.partial_fit(candidate, np.array([target]))

    assert np.array_equal(global_model.predict_proba(x), before)  # global inchangé
    assert np.array_equal(org_b.predict_proba(x), before)  # autre organisation inchangée
    moved = org_a.predict_proba(candidate)[0] - before[0]
    assert moved > 0 if target == 1 else moved < 0  # le classement de A a bougé dans le bon sens


def test_partial_fit_is_refused_for_non_incremental_models():
    x, y = synthetic()
    model = RankingModel.new("logreg", version="lr").fit(x, y)
    with pytest.raises(TypeError):
        model.partial_fit(x[:1], y[:1])


def test_wrong_feature_count_is_rejected():
    model = RankingModel.new("sgd", version="v").fit(*synthetic())
    with pytest.raises(ValueError):
        model.predict_proba(np.zeros((2, F - 1)))


def test_contributions_name_the_features():
    x, y = synthetic()
    model = RankingModel.new("sgd", version="v").fit(x, y)
    top = model.contributions(x[0], top=3)
    assert len(top) == 3 and {c["feature"] for c in top} <= set(FEATURE_NAMES)
    assert top[0]["kind"] == "linear"


def test_ranking_metrics_on_a_known_order():
    scores = np.array([0.9, 0.8, 0.1, 0.7, 0.2, 0.3])
    labels = np.array([1, 0, 1, 0, 0, 0])
    groups = np.array([0, 0, 0, 1, 1, 1])  # le groupe 1 n'a pas de cible : ignoré
    m = ranking_metrics(scores, labels, groups)
    assert m["queries"] == 1
    assert m["MRR"] == 1.0
    assert m["R@10"] == 1.0
    # pertinents aux rangs 1 et 3 : (1 + 1/log2(4)) / (1 + 1/log2(3))
    assert m["nDCG@10"] == pytest.approx((1 + 0.5) / (1 + 1 / np.log2(3)), abs=1e-4)


def test_features_mark_unknown_values_instead_of_inventing_them():
    rng = np.random.default_rng(0)
    emb = rng.normal(size=(3, 8)).astype(np.float32)
    emb /= np.linalg.norm(emb, axis=1, keepdims=True)
    profile = ProfileView(
        texts=["refonte site internet drupal"],
        embeddings=emb[:1],
        cpvs=[["72413000"]],
        descriptors=[["Site internet"]],
        departments=["75"],
        amounts=[100_000.0],
        contract_types={"SERVICES"},
    )
    cands = CandidateView(
        ids=["a", "b"],
        texts=["site internet drupal", "voirie"],
        embeddings=emb[1:],
        cpvs=[["72413000"], []],
        descriptors=[["Site internet"], []],
        departments=[["75"], []],
        amounts=[100_000.0, None],
        contract_types=[["SERVICES"], []],
        has_description=[True, False],
    )
    x = compute(profile, cands, BM25Index(cands.ids, cands.texts))
    col = {n: i for i, n in enumerate(FEATURE_NAMES)}
    a, b = x
    assert a[col["cpv_group"]] == 1 and a[col["descriptor_share"]] == 1
    assert a[col["geography"]] == 1 and a[col["amount_gap"]] == 0
    assert a[col["bm25_log"]] > b[col["bm25_log"]]
    for name in ("cpv_missing", "descriptor_missing", "geography_missing", "amount_missing"):
        assert a[col[name]] == 0 and b[col[name]] == 1
    assert b[col["geography"]] == 0 and b[col["text_missing"]] == 1


def test_partial_fit_accepts_float64_on_a_model_trained_on_float32():
    x, y = synthetic()
    model = RankingModel.new("sgd", version="f32").fit(x.astype(np.float32), y)
    model.partial_fit(x[:1].astype(np.float64), y[:1])  # ne lève pas
