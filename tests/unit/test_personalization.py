"""Personnalisation par entreprise : étiquettes, mise à jour ciblée, rejeu.

Modèle entraîné sur des données SYNTHÉTIQUES (test technique uniquement).
"""

from __future__ import annotations

import numpy as np
import pytest

from ai.ranking import personalization as pz
from ai.ranking.features import FEATURE_NAMES
from ai.ranking.model import RankingModel

F = len(FEATURE_NAMES)


@pytest.fixture(scope="module")
def global_model() -> RankingModel:
    rng = np.random.default_rng(2)
    x = rng.normal(size=(800, F)).astype(np.float32)
    y = (x[:, 0] + x[:, 8] > 0).astype(int)
    return RankingModel.new("sgd", version="global").fit(x, y)


@pytest.mark.parametrize(
    ("label", "score", "expected"),
    [
        ("relevant", None, 1),
        ("not_relevant", None, 0),
        (None, 40, 0),
        (None, 41, None),  # zone incertaine
        (None, 59, None),
        (None, 60, 1),
        ("relevant", 90, 1),
        ("relevant", 10, None),  # contradiction : pas d'apprentissage
        ("not_relevant", 50, 0),  # l'avis explicite l'emporte sur une note incertaine
        (None, None, None),
    ],
)
def test_training_label_thresholds(label, score, expected):
    assert pz.training_label(label, score) == expected


def test_reasons_restrict_and_constant_features_are_never_learned():
    varying = [f for f in FEATURE_NAMES if f != "anchors_log"]
    assert pz.learnable_features(varying, ["location"]) == ["geography", "geography_missing"]
    assert "anchors_log" not in pz.learnable_features(varying, [])
    assert pz.learnable_features(varying, ["availability"]) == []
    assert set(pz.learnable_features(varying, ["other"])) == set(varying)


def test_learning_moves_only_the_allowed_weights_and_never_the_intercept(global_model):
    model = pz.personalized(global_model, None, "org")
    clf = model.pipeline.named_steps["clf"]
    coef, intercept = clf.coef_.copy(), clf.intercept_.copy()
    x = np.ones(F)
    pz.learn(model, x, 0, ["geography"])
    moved = np.flatnonzero(~np.isclose(clf.coef_[0], coef[0]))
    assert [FEATURE_NAMES[i] for i in moved] == ["geography"]
    assert np.array_equal(clf.intercept_, intercept)
    # Le modèle global n'a pas bougé
    assert np.array_equal(global_model.pipeline.named_steps["clf"].coef_, coef)


def test_negative_feedback_lowers_the_target_more_than_a_dissimilar_tender(global_model):
    rng = np.random.default_rng(5)
    target = rng.normal(size=F)
    other = -target
    model = pz.personalized(global_model, None, "org")
    before = model.predict_proba(np.vstack([target, other]))
    pz.learn(model, target, 0, list(FEATURE_NAMES))
    after = model.predict_proba(np.vstack([target, other]))
    assert after[0] < before[0]
    assert after[1] >= before[1]


def test_replay_equals_incremental_application_and_state_round_trips(global_model):
    rng = np.random.default_rng(7)
    events = [(rng.normal(size=F).tolist(), int(i % 2), list(FEATURE_NAMES)) for i in range(5)]
    incremental = pz.personalized(global_model, None, "org")
    for features, label, learned in events:
        pz.learn(incremental, features, label, learned)
    replayed = pz.replay(global_model, events, "org")
    probe = rng.normal(size=(20, F))
    assert np.allclose(incremental.predict_proba(probe), replayed.predict_proba(probe))

    restored = pz.personalized(global_model, pz.state_of(incremental), "org")
    assert np.allclose(restored.predict_proba(probe), incremental.predict_proba(probe))


def test_undo_by_replay_returns_to_the_previous_state(global_model):
    rng = np.random.default_rng(9)
    first = (rng.normal(size=F).tolist(), 1, list(FEATURE_NAMES))
    second = (rng.normal(size=F).tolist(), 0, list(FEATURE_NAMES))
    probe = rng.normal(size=(10, F))
    only_first = pz.replay(global_model, [first], "org").predict_proba(probe)
    undone_second = pz.replay(global_model, [first], "org").predict_proba(probe)
    both = pz.replay(global_model, [first, second], "org").predict_proba(probe)
    assert np.array_equal(only_first, undone_second)
    assert np.abs(both - only_first).max() > 0


def test_contradictory_feedback_roughly_cancels(global_model):
    rng = np.random.default_rng(11)
    x = rng.normal(size=F).tolist()
    base = global_model.predict_proba(np.asarray([x]))[0]
    model = pz.replay(
        global_model, [(x, 0, list(FEATURE_NAMES)), (x, 1, list(FEATURE_NAMES))], "org"
    )
    assert abs(model.predict_proba(np.asarray([x]))[0] - base) < 0.15
