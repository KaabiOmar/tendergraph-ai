"""Écarts entre le profil d'une entreprise et SIRENE (fonction pure).

SIRENE évolue (déménagement, changement de forme juridique ou d'activité,
cessation) : un profil rempli à l'onboarding peut devenir faux sans que personne ne
s'en aperçoive. Cette comparaison ne modifie rien : les écarts sont **proposés**,
l'utilisateur choisit ce qu'il applique (même règle qu'à l'onboarding).

Un champ inconnu dans SIRENE (non diffusible, absent) n'est jamais un écart.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from ingestion.sirene.client import SireneCompany

LABELS = {
    "name": "Dénomination",
    "siret": "SIRET du siège",
    "legal_form": "Forme juridique (code INSEE)",
    "naf_code": "Code NAF",
    "size_band": "Catégorie d'entreprise",
    "headquarters": "Siège",
}


@dataclass(frozen=True)
class Difference:
    field: str
    label: str
    profile: str | None
    sirene: str


def snapshot(company: SireneCompany) -> dict[str, Any]:
    """Valeurs publiques vues dans SIRENE, gardées pour comparer sans appel réseau."""
    return asdict(company)


def _headquarters(postal_code: str | None, city: str | None, department: str | None) -> str | None:
    parts = [p for p in (postal_code, city) if p]
    if not parts and not department:
        return None
    return " ".join(parts) or f"département {department}"


def _same(a: str | None, b: str | None) -> bool:
    return (a or "").strip().casefold() == (b or "").strip().casefold()


def differences(
    profile: dict[str, str | None],
    headquarters: tuple[str | None, str | None, str | None] | None,
    sirene: dict[str, Any],
) -> list[Difference]:
    """`profile` : valeurs actuelles des champs d'identité ; `headquarters` :
    (code postal, ville, département) du siège déclaré ou None ; `sirene` : `snapshot`."""
    out: list[Difference] = []
    for field in ("name", "siret", "legal_form", "naf_code", "size_band"):
        value = sirene.get(field)
        if value and not _same(profile.get(field), value):
            out.append(Difference(field, LABELS[field], profile.get(field), str(value)))
    hq_sirene = _headquarters(
        sirene.get("headquarters_postal_code"),
        sirene.get("headquarters_city"),
        sirene.get("headquarters_department"),
    )
    if hq_sirene:
        current = _headquarters(*headquarters) if headquarters else None
        same_place = headquarters is not None and (
            _same(headquarters[0], sirene.get("headquarters_postal_code"))
            if sirene.get("headquarters_postal_code") and headquarters[0]
            else _same(headquarters[2], sirene.get("headquarters_department"))
        )
        if not same_place:
            out.append(Difference("headquarters", LABELS["headquarters"], current, hq_sirene))
    return out
