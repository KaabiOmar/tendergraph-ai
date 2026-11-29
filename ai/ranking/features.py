"""Vecteur de caractéristiques d'un couple (entreprise, appel d'offres).

Le **même** code sert à l'entraînement (couples tirés des avis d'attribution
BOAMP) et au moteur en production : un écart entre les deux fausserait le modèle.

Une valeur inconnue n'est jamais remplacée par une valeur « neutre » silencieuse :
elle vaut 0 et un indicateur `*_missing` dit qu'elle manque. Le modèle apprend
lui-même ce que vaut une absence ; elle ne prouve pas une inéligibilité.

Ancres du profil : marchés remportés, références et prestations déclarées
(embeddings e5 en mode `query:`). Avis : embeddings en mode `passage:`.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np

from ai.matching.bm25 import BM25Index
from ai.matching.scoring import geography_score
from ai.matching.sector import descriptor_scores, sector_scores

FEATURES_VERSION = "1"
FEATURE_NAMES = (
    "bm25_log",  # log(1 + meilleur score BM25 sur les ancres)
    "dense_centroid",  # cosinus avec le centroïde des ancres
    "dense_max",  # cosinus avec l'ancre la plus proche
    "cpv_group",  # part des ancres partageant un groupe CPV (3 chiffres)
    "cpv_division",  # idem au niveau division (2 chiffres)
    "cpv_missing",
    "descriptor_share",  # part des ancres partageant un descripteur ; ou domaine déclaré
    "descriptor_missing",
    "geography",  # 1 même département, 0,6 même région, 0,3 ailleurs
    "geography_missing",
    "amount_gap",  # |log10(montant) - médiane log10 des montants des ancres|
    "amount_missing",
    "contract_type_match",
    "contract_type_missing",
    "text_missing",  # avis sans description (titre seul)
    "anchors_log",  # log(1 + nombre d'ancres) : richesse du profil
)


@dataclass
class ProfileView:
    texts: list[str]
    embeddings: np.ndarray  # (n_ancres, d), normalisés
    cpvs: list[list[str]]
    descriptors: list[list[str]]
    departments: list[str]
    amounts: list[float] = field(default_factory=list)
    contract_types: set[str] = field(default_factory=set)
    declared_sectors: list[str] = field(default_factory=list)
    nationwide: bool | None = None


@dataclass
class CandidateView:
    ids: list[str]
    texts: list[str]
    embeddings: np.ndarray  # (n_avis, d), normalisés
    cpvs: list[list[str]]
    descriptors: list[list[str]]
    departments: list[list[str]]
    amounts: list[float | None]
    contract_types: list[list[str]]
    has_description: list[bool]


def _share(candidate_codes: Sequence[Sequence[str]], anchor_codes: Sequence[Sequence[str]], cut):
    """Part maximale des ancres qui partagent un code (tronqué par `cut`) avec l'avis."""
    if not anchor_codes:
        return [0.0] * len(candidate_codes)
    counts = Counter(c for codes in anchor_codes for c in {cut(x) for x in codes if x})
    n = len(anchor_codes)
    return [
        max((counts.get(cut(x), 0) / n for x in codes if x), default=0.0)
        for codes in candidate_codes
    ]


def compute(
    profile: ProfileView, cands: CandidateView, bm25: BM25Index | None = None
) -> np.ndarray:
    """Matrice (n_avis, len(FEATURE_NAMES)), dans l'ordre de `FEATURE_NAMES`.

    `bm25` : index déjà construit sur un corpus contenant les avis (sinon construit
    sur les seuls candidats)."""
    m = len(cands.ids)
    out = np.zeros((m, len(FEATURE_NAMES)), dtype=np.float32)
    if m == 0:
        return out
    col = {name: i for i, name in enumerate(FEATURE_NAMES)}

    index = bm25 or BM25Index(cands.ids, cands.texts)
    raw = np.asarray(index.max_scores(profile.texts), dtype=np.float64) if profile.texts else None
    if raw is not None:
        position = {doc: i for i, doc in enumerate(index.ids)}
        rows = [position[c] for c in cands.ids]
        out[:, col["bm25_log"]] = np.log1p(np.maximum(raw[rows], 0.0))

    if len(profile.embeddings):
        sims = cands.embeddings @ profile.embeddings.T
        centroid = profile.embeddings.mean(axis=0)
        centroid /= np.linalg.norm(centroid) or 1.0
        out[:, col["dense_centroid"]] = cands.embeddings @ centroid
        out[:, col["dense_max"]] = sims.max(axis=1)

    out[:, col["cpv_group"]] = sector_scores(cands.cpvs, profile.cpvs)
    out[:, col["cpv_division"]] = _share(cands.cpvs, profile.cpvs, lambda c: c[:2])
    out[:, col["cpv_missing"]] = [0.0 if c else 1.0 for c in cands.cpvs]

    from_anchors = _share(cands.descriptors, profile.descriptors, lambda d: d.casefold())
    declared = descriptor_scores(cands.descriptors, profile.declared_sectors)
    out[:, col["descriptor_share"]] = np.maximum(from_anchors, declared)
    out[:, col["descriptor_missing"]] = [0.0 if d else 1.0 for d in cands.descriptors]

    anchor_amounts = [math.log10(a) for a in profile.amounts if a and a > 0]
    median = float(np.median(anchor_amounts)) if anchor_amounts else None
    for i in range(m):
        geo = geography_score(
            cands.departments[i], profile.departments, nationwide=profile.nationwide
        )
        if geo is None or not (profile.departments or profile.nationwide):
            out[i, col["geography_missing"]] = 1.0
        else:
            out[i, col["geography"]] = geo
        amount = cands.amounts[i]
        if amount is None or amount <= 0 or median is None:
            out[i, col["amount_missing"]] = 1.0
        else:
            out[i, col["amount_gap"]] = abs(math.log10(amount) - median)
        types = {t.upper() for t in cands.contract_types[i]}
        if not types or not profile.contract_types:
            out[i, col["contract_type_missing"]] = 1.0
        else:
            out[i, col["contract_type_match"]] = 1.0 if types & profile.contract_types else 0.0
        out[i, col["text_missing"]] = 0.0 if cands.has_description[i] else 1.0
    out[:, col["anchors_log"]] = math.log1p(len(profile.texts))
    return out
