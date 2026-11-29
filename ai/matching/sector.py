"""Signal « secteur » : proximité entre les codes CPV d'un avis et ceux des marchés remportés.

Granularité : groupe CPV (3 premiers chiffres, ex. `722` = services de
programmation et de conseil en logiciels). Score d'un avis = part maximale des
références de l'entreprise qui partagent un groupe avec l'avis. Un avis sans
CPV vaut 0 (aucune information, pas de pénalité au-delà).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

GROUP_DIGITS = 3


def cpv_groups(codes: Sequence[str]) -> set[str]:
    return {c[:GROUP_DIGITS] for c in codes if len(c) >= GROUP_DIGITS}


def sector_profile(reference_cpvs: Sequence[Sequence[str]]) -> dict[str, float]:
    """Groupe CPV -> part des références qui le contiennent."""
    if not reference_cpvs:
        return {}
    counts = Counter(g for codes in reference_cpvs for g in cpv_groups(codes))
    return {g: n / len(reference_cpvs) for g, n in counts.items()}


def sector_scores(
    tender_cpvs: Sequence[Sequence[str]], reference_cpvs: Sequence[Sequence[str]]
) -> list[float]:
    profile = sector_profile(reference_cpvs)
    return [
        max((profile.get(g, 0.0) for g in cpv_groups(codes)), default=0.0) for codes in tender_cpvs
    ]


def descriptor_scores(
    tender_descriptors: Sequence[Sequence[str]], declared_sectors: Sequence[str]
) -> list[float]:
    """Domaines déclarés (descripteurs BOAMP) : 1 si l'avis en porte au moins un, sinon 0."""
    wanted = {d.casefold() for d in declared_sectors}
    if not wanted:
        return [0.0] * len(tender_descriptors)
    return [
        1.0 if wanted & {d.casefold() for d in descriptors} else 0.0
        for descriptors in tender_descriptors
    ]
