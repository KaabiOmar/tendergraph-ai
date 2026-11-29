"""Complétude du profil et données utilisées par le matching (fonctions pures).

Entrée : l'instantané JSON du profil (`ProfileRepository.snapshot`), celui-là
même qui est versionné dans `profile_versions`.

Minimum pour terminer l'onboarding (§11.1.1) : une identité, au moins un service
ou un domaine, et une zone d'intervention ou une préférence explicite
(« partout en France »). Les documents ne sont jamais exigés.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

IMPACT = {
    "identity": "Identifie l'entreprise ; le SIREN permet le préremplissage public (SIRENE).",
    "domains": "Les domaines rapprochent l'entreprise des avis portant les mêmes descripteurs.",
    "services": "Chaque prestation sert de requête au moteur : c'est le signal le plus fort "
    "quand l'entreprise n'a pas encore de marché public remporté.",
    "skills": "Les compétences reconnues sont citées dans les explications des recommandations.",
    "locations": "Les zones d'intervention alimentent le score géographique ; si elles sont "
    "déclarées strictes, les avis hors zone sont écartés.",
    "capacity": "Servira à estimer la faisabilité (charge, disponibilité) ; non utilisé "
    "par le moteur actuel.",
    "preferences": "Les exclusions écartent des avis ; les critères stricts aussi ; les "
    "préférences souples ne font que moduler.",
    "references": "Les marchés remportés sont les preuves les plus fiables : ils servent de "
    "requêtes et de sources aux explications.",
    "documents": "Facultatif : réutilisé plus tard par l'assistant de candidature.",
    "review": "Récapitulatif avant validation.",
}


def _filled(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str | list | dict):
        return len(value) > 0
    return True


def missing_for_completion(p: dict[str, Any]) -> list[str]:
    missing = []
    if not _filled(p["identity"].get("name")):
        missing.append("Nom de l'entreprise")
    if not p["services"] and not p["domains"]["sectors"]:
        missing.append("Au moins une prestation ou un domaine d'activité")
    zones = [loc for loc in p["locations"] if loc["kind"] == "intervention_zone"]
    if not zones and p.get("nationwide") is not True:
        missing.append("Une zone d'intervention, ou « partout en France »")
    return missing


def completeness(p: dict[str, Any]) -> dict[str, Any]:
    ident, caps, prefs = p["identity"], p["capacity"], p["preferences"]
    zones = [loc for loc in p["locations"] if loc["kind"] == "intervention_zone"]
    checks: dict[str, list[tuple[str, bool]]] = {
        "identity": [
            ("Nom", _filled(ident.get("name"))),
            ("SIREN", _filled(ident.get("siren"))),
            ("Taille", _filled(ident.get("size_band"))),
            ("Site web", _filled(ident.get("website"))),
            ("Présentation", _filled(ident.get("description"))),
        ],
        "domains": [
            ("Domaines", _filled(p["domains"]["sectors"])),
            ("Types de marchés", _filled(p["domains"]["contract_types"])),
        ],
        "services": [("Au moins une prestation", bool(p["services"]))],
        "skills": [("Au moins une compétence", bool(p["skills"]))],
        "locations": [
            ("Siège", any(loc["kind"] == "headquarters" for loc in p["locations"])),
            ("Zone d'intervention", bool(zones) or p.get("nationwide") is True),
            ("Télétravail / déplacements", p.get("remote_ok") is not None),
        ],
        "capacity": [
            ("Effectif", _filled(caps.get("headcount"))),
            ("Capacité de réponse", _filled(caps.get("bid_capacity_per_month"))),
        ],
        "preferences": [
            (
                "Budget",
                _filled(prefs.get("min_amount_eur")) or _filled(prefs.get("max_amount_eur")),
            ),
        ],
        "references": [("Au moins une référence", bool(p["references"]))],
    }
    required = {
        "identity": ["Nom"],
        "services": [],
        "locations": ["Zone d'intervention"],
    }
    sections = []
    for step, items in checks.items():
        sections.append(
            {
                "step": step,
                "filled": sum(ok for _, ok in items),
                "total": len(items),
                "required_missing": [
                    label for label, ok in items if not ok and label in required.get(step, [])
                ],
                "impact": IMPACT[step],
            }
        )
    filled = sum(s["filled"] for s in sections)
    total = sum(s["total"] for s in sections)
    missing = missing_for_completion(p)
    return {
        "percent": round(100 * filled / total),
        "can_complete": not missing,
        "missing_for_completion": missing,
        "sections": sections,
    }


def matching_inputs(p: dict[str, Any]) -> dict[str, Any]:
    """Sous-ensemble du profil lu par le moteur de matching."""
    return {
        "domains": p["domains"],
        "services": [
            {k: s[k] for k in ("name", "description", "deliverables", "technologies", "keywords")}
            for s in p["services"]
        ],
        "skills": sorted(
            (s["label"], s["level"])
            for s in p["skills"]
            if s["validated"] or s["kind"] == "declared"
        ),
        "locations": sorted(
            (loc["kind"], loc["department"] or "", loc["radius_km"] or 0) for loc in p["locations"]
        ),
        "nationwide": p.get("nationwide"),
        "preferences": p["preferences"],
        # Le texte d'une référence déclarée peut changer sans changer d'identifiant
        "references": sorted(
            (r["id"], r["title"], r.get("description") or "", tuple(r.get("departments") or []))
            for r in p["references"]
        ),
    }


def stable_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()
