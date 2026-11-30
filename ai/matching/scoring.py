"""Composantes du `MatchScore` (fonctions pures).

Rappel : aucun de ces scores n'est une probabilité de gain ni une garantie
d'éligibilité. `skills` est un score **relatif** aux candidats d'une exécution.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from ai.interfaces import MatchScore

# Régions administratives (découpage 2016, codes départements INSEE)
_REGIONS = {
    "ARA": "01 03 07 15 26 38 42 43 63 69 73 74",
    "BFC": "21 25 39 58 70 71 89 90",
    "BRE": "22 29 35 56",
    "CVL": "18 28 36 37 41 45",
    "COR": "20 2A 2B",
    "GES": "08 10 51 52 54 55 57 67 68 88",
    "HDF": "02 59 60 62 80",
    "IDF": "75 77 78 91 92 93 94 95",
    "NOR": "14 27 50 61 76",
    "NAQ": "16 17 19 23 24 33 40 47 64 79 86 87",
    "OCC": "09 11 12 30 31 32 34 46 48 65 66 81 82",
    "PDL": "44 49 53 72 85",
    "PAC": "04 05 06 13 83 84",
    "GUA": "971",
    "MTQ": "972",
    "GUF": "973",
    "REU": "974",
    "MAY": "976",
}
REGION_OF = {dept: region for region, depts in _REGIONS.items() for dept in depts.split()}

WEIGHTS = {"skills": 0.70, "geography": 0.15, "deadline_feasibility": 0.15}
# Avec le modèle entraîné : la géographie est déjà une de ses caractéristiques ;
# seul le délai (faisabilité, pas pertinence) est combiné à part.
MODEL_WEIGHTS = {"relevance": 0.85, "deadline_feasibility": 0.15}


# Écritures observées dans le BOAMP pour la Corse (« 20A » = « 2A », « 20B » = « 2B »)
_CORSICA = {"20A": "2A", "20B": "2B"}


def normalize_department(code: str) -> str:
    code = code.strip().upper()
    if code in _CORSICA:
        return _CORSICA[code]
    return code.zfill(2) if code.isdigit() and len(code) == 1 else code


def geography_score(
    tender_depts: Sequence[str], company_depts: Sequence[str], *, nationwide: bool | None = None
) -> float | None:
    """1 même département, 0,6 même région, 0,3 ailleurs ; None si l'avis n'en indique pas.

    `nationwide` : l'entreprise a déclaré intervenir partout en France (1 pour tout avis
    localisé)."""
    tender = {normalize_department(d) for d in tender_depts if d}
    if not tender:
        return None
    if nationwide:
        return 1.0
    company = {normalize_department(d) for d in company_depts if d}
    if not company:
        return None
    if tender & company:
        return 1.0
    company_regions = {REGION_OF.get(d) for d in company} - {None}
    if {REGION_OF.get(d) for d in tender} & company_regions:
        return 0.6
    return 0.3


def deadline_score(
    deadline: datetime | None, now: datetime, min_days: int = 7, comfortable_days: int = 21
) -> float | None:
    """Temps disponible pour répondre : 1 au-delà de 21 jours, 0 si dépassé, None si inconnu."""
    if deadline is None:
        return None
    days = (deadline - now).total_seconds() / 86400
    if days <= 0:
        return 0.0
    if days < min_days:
        return 0.2
    if days >= comfortable_days:
        return 1.0
    return round(0.5 + 0.5 * (days - min_days) / (comfortable_days - min_days), 3)


def rrf(rank_lists: Sequence[Sequence[str]], k: int = 60) -> dict[str, float]:
    """Reciprocal Rank Fusion : somme de 1 / (k + rang)."""
    fused: dict[str, float] = {}
    for ranking in rank_lists:
        for rank, item in enumerate(ranking, start=1):
            fused[item] = fused.get(item, 0.0) + 1.0 / (k + rank)
    return fused


def relative_scores(scores: dict[str, float]) -> dict[str, float]:
    """Min-max sur les candidats de l'exécution -> [0, 1]."""
    if not scores:
        return {}
    low, high = min(scores.values()), max(scores.values())
    if high == low:
        return dict.fromkeys(scores, 1.0)
    return {k: (v - low) / (high - low) for k, v in scores.items()}


def match_score(
    skills: float, geography: float | None, deadline_feasibility: float | None
) -> MatchScore:
    """Moyenne pondérée des composantes connues (une composante inconnue n'est pas comptée)."""
    parts = {"skills": skills, "geography": geography, "deadline_feasibility": deadline_feasibility}
    known = {k: v for k, v in parts.items() if v is not None}
    total = sum(WEIGHTS[k] for k in known)
    overall = sum(WEIGHTS[k] * v for k, v in known.items()) / total
    return MatchScore(
        skills=round(skills, 4),
        geography=geography,
        deadline_feasibility=deadline_feasibility,
        administrative=None,  # aucun critère d'éligibilité extrait avec une source
        overall=round(overall, 4),
    )


def model_score(
    relevance: float, geography: float | None, deadline_feasibility: float | None
) -> MatchScore:
    """Score global quand le modèle entraîné est actif.

    `skills` porte l'indice de pertinence du modèle (0-1) ; la géographie est
    affichée mais n'est pas recomptée (elle fait partie des caractéristiques)."""
    if deadline_feasibility is None:
        overall = relevance
    else:
        overall = (
            MODEL_WEIGHTS["relevance"] * relevance
            + MODEL_WEIGHTS["deadline_feasibility"] * deadline_feasibility
        )
    return MatchScore(
        skills=round(relevance, 4),
        geography=geography,
        deadline_feasibility=deadline_feasibility,
        administrative=None,
        overall=round(overall, 4),
    )
