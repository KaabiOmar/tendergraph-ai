"""Personnalisation du modèle de classement par entreprise (§8.4.1, §8.4.2).

- Une **copie** du modèle global par entreprise ; seul `partial_fit` sur cette
  copie l'adapte. Le modèle global n'est jamais modifié par un retour.
- Étiquette d'apprentissage : « pertinent » = 1, « non pertinent » = 0 ; une note
  souhaitée ≤ 40 vaut 0, ≥ 60 vaut 1, entre les deux (zone incertaine) aucune
  mise à jour. Si l'avis et la note se contredisent, aucune mise à jour.
- Pas d'apprentissage constant (`PERSONAL_ETA`) sur la copie, **choisi sur la
  validation** (`ai/evaluation/feedback_effect.py`) : 0,005. Un pas plus grand
  (0,05 à 0,2) fait bouger l'avis jugé de façon spectaculaire mais dégrade le
  classement des autres avis (mesuré : nDCG@10 divisé par 10 après 10 retours),
  car les « non pertinent » portent sur des avis qui ressemblent aux marchés
  réellement remportés. L'avis jugé suit, lui, le jugement explicite de
  l'utilisateur (`user_judgments`), affiché à part du score prédit.
- Mise à jour ciblée (`learnable_features`) : l'ordonnée à l'origine et les
  caractéristiques constantes pour l'entreprise (taille du profil...) sont figées,
  sinon un seul retour décale tous les scores à la fois (mesuré sur le profil de
  démonstration : un « non pertinent » faisait baisser la médiane des autres de
  0,51). Les motifs restreignent la mise à jour aux caractéristiques concernées
  (« localisation » ne touche que la géographie) ; aucun fait n'est déduit du profil.
- L'état (coefficients, ordonnée à l'origine, compteur) est stocké en clair dans
  `personalized_models` : auditable, et reconstructible par **rejeu** des retours
  actifs depuis le modèle global (point de reprise), ce qui sert à l'annulation.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from ai.ranking.features import FEATURE_NAMES
from ai.ranking.model import RankingModel

NEGATIVE_MAX = 40
POSITIVE_MIN = 60
PERSONAL_ETA = 0.005


def training_label(label: str | None, desired_score: int | None) -> int | None:
    from_label = {"relevant": 1, "not_relevant": 0}.get(label or "")
    from_score = None
    if desired_score is not None:
        if desired_score <= NEGATIVE_MAX:
            from_score = 0
        elif desired_score >= POSITIVE_MIN:
            from_score = 1
        elif from_label is None:
            return None  # zone incertaine : la note est gardée, sans apprentissage
    if from_label is not None and from_score is not None and from_label != from_score:
        return None  # contradiction : on n'apprend rien plutôt que n'importe quoi
    return from_label if from_label is not None else from_score


# Motif -> caractéristiques que le retour peut faire bouger
REASON_FEATURES: dict[str, tuple[str, ...]] = {
    "services": ("bm25_log", "dense_centroid", "dense_max", "descriptor_share", "text_missing"),
    "skills": ("bm25_log", "dense_centroid", "dense_max", "descriptor_share"),
    "sector": (
        "cpv_group",
        "cpv_division",
        "cpv_missing",
        "descriptor_share",
        "descriptor_missing",
    ),
    "location": ("geography", "geography_missing"),
    "budget": ("amount_gap", "amount_missing"),
    "availability": (),  # aucune caractéristique ne la mesure : rien à apprendre
    "other": FEATURE_NAMES,
}


def learnable_features(varying: Sequence[str], reason_codes: Sequence[str]) -> list[str]:
    """Caractéristiques qu'un retour peut modifier : celles qui varient entre les avis
    de l'entreprise, restreintes aux motifs donnés (aucun motif : toutes)."""
    allowed = set(FEATURE_NAMES)
    if reason_codes:
        allowed = {f for r in reason_codes for f in REASON_FEATURES.get(r, ())}
    return [f for f in FEATURE_NAMES if f in allowed and f in set(varying)]


def varying_features(model: RankingModel, candidates: np.ndarray) -> list[str]:
    """Caractéristiques non constantes (après standardisation) parmi les candidats."""
    if len(candidates) < 2:
        return list(FEATURE_NAMES)
    scaled = model.pipeline.named_steps["scaler"].transform(candidates)
    return [f for f, sd in zip(FEATURE_NAMES, scaled.std(axis=0), strict=True) if sd > 1e-6]


def effective_judgments(events: Iterable[tuple[str, int | None]]) -> dict[str, int]:
    """Dernier jugement exploitable par avis (`tender_id` -> 1 ou 0), dans l'ordre reçu."""
    out: dict[str, int] = {}
    for tender_id, label in events:
        if label is not None:
            out[tender_id] = label
    return out


@dataclass
class State:
    coef: list[float]
    intercept: float
    t: float


def _prepare(model: RankingModel) -> RankingModel:
    clf = model.pipeline.named_steps["clf"]
    clf.set_params(learning_rate="constant", eta0=PERSONAL_ETA, class_weight=None)
    return model


def personalized(global_model: RankingModel, state: State | None, version: str) -> RankingModel:
    """Copie du modèle global, éventuellement ramenée à un état enregistré."""
    model = _prepare(global_model.personalized_copy(version))
    if state is not None:
        clf = model.pipeline.named_steps["clf"]
        dtype = clf.coef_.dtype
        clf.coef_ = np.asarray([state.coef], dtype=dtype)
        clf.intercept_ = np.asarray([state.intercept], dtype=dtype)
        clf.t_ = state.t
    return model


def state_of(model: RankingModel) -> State:
    clf = model.pipeline.named_steps["clf"]
    return State(
        coef=[float(c) for c in clf.coef_[0]],
        intercept=float(clf.intercept_[0]),
        t=float(getattr(clf, "t_", 1.0)),
    )


def learn(
    model: RankingModel, features: Sequence[float], label: int, learned: Sequence[str]
) -> RankingModel:
    """Un pas de `partial_fit`, puis seuls les poids de `learned` gardent leur mise à
    jour ; l'ordonnée à l'origine et les autres poids reviennent à leur valeur."""
    clf = model.pipeline.named_steps["clf"]
    coef, intercept = clf.coef_.copy(), clf.intercept_.copy()
    model.partial_fit(np.asarray([features], dtype=np.float64), np.asarray([label]))
    frozen = np.asarray([name not in set(learned) for name in FEATURE_NAMES])
    clf.coef_[0, frozen] = coef[0, frozen]
    clf.intercept_[:] = intercept
    return model


def replay(
    global_model: RankingModel,
    events: Iterable[tuple[Sequence[float], int, Sequence[str]]],
    version: str,
) -> RankingModel:
    """Rejoue les retours actifs, dans l'ordre, depuis le modèle global."""
    model = personalized(global_model, None, version)
    for features, label, learned in events:
        learn(model, features, label, learned)
    return model
