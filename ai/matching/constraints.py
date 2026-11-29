"""Contraintes du profil appliquées aux appels d'offres candidats (fonctions pures).

Trois niveaux, jamais confondus (§8.4.1) :
- **exclusions explicites** (secteurs, départements exclus) : l'avis est écarté ;
- **critères stricts** choisis par l'entreprise (zone, budget, type de marché) :
  l'avis est écarté seulement si l'information est **connue** et contraire ;
- **préférences souples** : n'écartent rien (elles modulent le score ailleurs).

Une information absente de l'avis ne prouve pas une inéligibilité : un avis
sans département, sans montant ou sans type de marché n'est jamais écarté
pour cette raison.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from ai.matching.scoring import normalize_department


@dataclass(frozen=True)
class Constraints:
    excluded_sectors: frozenset[str] = frozenset()
    excluded_departments: frozenset[str] = frozenset()
    zone_departments: frozenset[str] = frozenset()
    nationwide: bool | None = None
    min_amount_eur: float | None = None
    max_amount_eur: float | None = None
    contract_types: frozenset[str] = frozenset()
    strict: frozenset[str] = field(default_factory=frozenset)


def _norm(values: Sequence[str]) -> set[str]:
    return {v.strip().casefold() for v in values if v and v.strip()}


def exclusion_reason(
    c: Constraints,
    *,
    departments: Sequence[str],
    descriptors: Sequence[str],
    amount_eur: float | None,
    contract_types: Sequence[str],
) -> str | None:
    """Motif d'exclusion de l'avis, ou None s'il reste candidat."""
    tender_deps = {normalize_department(d) for d in departments if d}
    if c.excluded_sectors and _norm(descriptors) & _norm(list(c.excluded_sectors)):
        return "excluded_sector"
    if tender_deps and c.excluded_departments and tender_deps <= set(c.excluded_departments):
        return "excluded_department"
    if (
        "intervention_zone" in c.strict
        and not c.nationwide
        and c.zone_departments
        and tender_deps
        and not tender_deps & set(c.zone_departments)
    ):
        return "outside_zone"
    if amount_eur is not None:
        if (
            "max_amount" in c.strict
            and c.max_amount_eur is not None
            and amount_eur > c.max_amount_eur
        ):
            return "above_max_amount"
        if (
            "min_amount" in c.strict
            and c.min_amount_eur is not None
            and amount_eur < c.min_amount_eur
        ):
            return "below_min_amount"
    if (
        "contract_types" in c.strict
        and c.contract_types
        and contract_types
        and not {t.upper() for t in contract_types} & {t.upper() for t in c.contract_types}
    ):
        return "contract_type"
    return None
