"""Normalisation TED -> schéma canonique (fonctions pures, sans Spark).

Mêmes règles que BOAMP (`streaming.normalization.boamp`) : aucun contact recopié,
texte libre nettoyé (`scrub_text`), dates en UTC, CPV sur 8 chiffres, montant en euros
seulement, un champ absent reste `None`.

Alignements sur BOAMP, pour que le matching traite les deux sources pareil :
- `notice_type` : type eForms traduit en nature BOAMP (`cn-standard` -> `APPEL_OFFRE`,
  `can-standard` -> `ATTRIBUTION`...) ; le type d'origine reste dans `payload_format`
  et son libellé français dans `notice_type_label` ;
- `procedure` : libellés BOAMP (`Procédure Ouverte`...) ;
- `departments` : code postal du lieu d'exécution (exact), sinon code NUTS 3 traduit
  par la table apprise sur les avis BOAMP eForms (`data/nuts3_departments.json`),
  sinon rien (jamais deviné) ;
- `deadline_at` : la plus proche des dates limites des lots (offres, sinon demandes de
  participation) ; sans heure publiée,
  minuit du jour (prudent : l'avis disparaît des recommandations le jour même).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
from functools import cache
from pathlib import Path
from typing import Any

from ai.extraction.notice_terms import extract_ted
from ingestion.common.events import compute_content_hash, make_tender_uid
from ingestion.ted.collector import notice_url
from streaming.normalization.boamp import (
    MAX_TEXT_CHARS,
    _dedupe,
    _terms_json,
    as_list,
    clean_text,
    normalize_cpv,
    parse_amount,
)
from streaming.normalization.canonical import CanonicalTender

NUTS_TABLE = Path(__file__).parent / "data" / "nuts3_departments.json"
LANGUAGES = ("fra", "eng")

# Type eForms -> (nature BOAMP, libellé)
NOTICE_TYPES: dict[str, tuple[str, str]] = {
    "cn-standard": ("APPEL_OFFRE", "Avis de marché"),
    "cn-social": ("APPEL_OFFRE", "Avis de marché (services sociaux et spécifiques)"),
    "cn-desg": ("APPEL_OFFRE", "Avis de concours"),
    "subco": ("APPEL_OFFRE", "Avis de sous-traitance"),
    "qu-sy": ("APPEL_OFFRE", "Système de qualification"),
    "pin-cfc-standard": ("APPEL_OFFRE", "Avis de préinformation valant mise en concurrence"),
    "pin-cfc-social": ("APPEL_OFFRE", "Avis de préinformation valant mise en concurrence"),
    "can-standard": ("ATTRIBUTION", "Avis d'attribution"),
    "can-social": ("ATTRIBUTION", "Avis d'attribution (services sociaux et spécifiques)"),
    "can-desg": ("ATTRIBUTION", "Résultats de concours"),
    "can-tran": ("ATTRIBUTION", "Avis d'attribution (transport public)"),
    "can-modif": ("MODIFICATION", "Avis de modification"),
    "veat": ("EX_ANTE_VOLONTAIRE", "Avis de transparence ex ante volontaire"),
    "pin-only": ("PRE-INFORMATION", "Avis de préinformation"),
    "pin-buyer": ("PRE-INFORMATION", "Avis de préinformation (profil d'acheteur)"),
    "pin-rtl": ("PRE-INFORMATION", "Avis de préinformation (réduction des délais)"),
    "pin-tran": ("PRE-INFORMATION", "Avis de préinformation (transport public)"),
    "pmc": ("PRE-INFORMATION", "Consultation préalable du marché"),
    "corr": ("RECTIFICATIF", "Avis rectificatif"),
}
PROCEDURES = {
    "open": "Procédure Ouverte",
    "restricted": "Procédure Restreinte",
    "neg-w-call": "Procédure Négociée",
    "neg-wo-call": "Procédure Négociée",
    "comp-dial": "Procédure Dialogue compétitif",
    "innovation": "Procédure Partenariat innovation",
    "comp-tend": "Mise en concurrence (accord-cadre)",
    "oth-single": "Autre procédure",
    "oth-mult": "Autre procédure",
}
CONTRACT_TYPES = {"services": "SERVICES", "works": "TRAVAUX", "supplies": "FOURNITURES"}


@cache
def nuts_departments() -> dict[str, str]:
    if not NUTS_TABLE.exists():
        return {}
    return json.loads(NUTS_TABLE.read_text(encoding="utf-8"))["departments"]


def localized(value: Any) -> list[str]:
    """`{"fra": "..."}` ou `{"fra": [...]}` -> textes en français, sinon anglais, sinon la
    première langue disponible."""
    if value is None:
        return []
    if isinstance(value, dict):
        lang = next((lang for lang in LANGUAGES if value.get(lang)), next(iter(value), None))
        value = value.get(lang) if lang else None
    return [str(v) for v in as_list(value) if v not in (None, "")]


def department_of_postcode(code: Any) -> str | None:
    """Code postal français -> département (`75008` -> `75`, `20090` -> `2A`, `97400` -> `974`)."""
    text = str(code or "").replace(" ", "")
    if len(text) != 5 or not text.isdigit():
        return None
    if text.startswith("97"):
        return text[:3] if text[:3] in {"971", "972", "973", "974", "976"} else None
    if text.startswith("20"):
        return "2A" if text[2] in "01" else "2B" if text[2] in "26" else None
    if text.startswith(("00", "98", "99")):
        return None
    return text[:2]


def departments(record: dict[str, Any]) -> list[str]:
    places = [str(p) for p in as_list(record.get("place-of-performance")) if p]
    # Code postal pris seulement si tous les lieux d'exécution sont en France
    if places and all(p.startswith("FR") for p in places):
        found = {
            d
            for d in map(
                department_of_postcode, as_list(record.get("place-of-performance-post-code-lot"))
            )
            if d
        }
        if found:
            return sorted(found)
    table = nuts_departments()
    nuts = {str(p) for p in [*places, *as_list(record.get("place-of-performance-subdiv-lot"))]}
    return sorted({table[n] for n in nuts if n in table})


def parse_ted_day(value: Any) -> date | None:
    """`2026-11-20+01:00` -> 2026-11-20 (date publiée, fuseau ignoré)."""
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _earliest(days: list[Any], times: list[Any]) -> datetime | None:
    out = []
    for i, raw in enumerate(days):
        day = parse_ted_day(raw)
        if day is None:
            continue
        offset = str(raw)[10:] or "+00:00"
        clock = str(times[i]) if i < len(times) and times[i] else f"00:00:00{offset}"
        try:
            moment = datetime.fromisoformat(f"{day.isoformat()}T{clock}")
        except ValueError:
            moment = datetime.combine(day, time(0), tzinfo=UTC)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        out.append(moment.astimezone(UTC))
    return min(out) if out else None


def deadline(record: dict[str, Any]) -> datetime | None:
    """Date limite des offres ; à défaut (procédure restreinte ou négociée), celle des
    demandes de participation, comme `datelimitereponse` côté BOAMP."""
    for kind in ("tender", "request"):
        found = _earliest(
            as_list(record.get(f"deadline-receipt-{kind}-date-lot")),
            as_list(record.get(f"deadline-receipt-{kind}-time-lot")),
        )
        if found:
            return found
    return None


def amount(record: dict[str, Any]) -> float | None:
    """Valeur estimée en euros : celle de la procédure, sinon la somme des lots."""

    def eur(currencies: Any) -> bool:
        values = {str(c).upper() for c in as_list(currencies) if c}
        return values == {"EUR"}

    if eur(record.get("estimated-value-cur-proc")):
        value = next((parse_amount(v) for v in as_list(record.get("estimated-value-proc"))), None)
        if value:
            return value
    lots = [parse_amount(v) for v in as_list(record.get("estimated-value-lot"))]
    if lots and all(lots) and eur(record.get("estimated-value-cur-lot")):
        return float(sum(lots))
    return None


def normalize_ted(record: dict[str, Any], collected_at: datetime) -> CanonicalTender:
    """Avis brut TED -> version canonique. Lève `ValueError` si l'avis est inexploitable."""
    source_id = record.get("publication-number")
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("publication-number absent ou vide")
    title = clean_text(
        next(iter(localized(record.get("title-proc")) or localized(record.get("title-lot"))), None)
    )
    if not title:
        raise ValueError(f"avis {source_id} sans titre")
    published = parse_ted_day(record.get("publication-date"))
    if published is None:
        raise ValueError(f"avis {source_id} sans date de publication valide")

    texts = [
        *localized(record.get("description-proc")),
        *localized(record.get("title-lot")),
        *localized(record.get("description-lot")),
    ]
    paragraphs = _dedupe([t for t in (clean_text(x) for x in texts) if t and t != title])
    raw_type = str(record.get("notice-type") or "")
    nature, label = NOTICE_TYPES.get(raw_type, (raw_type.upper() or None, raw_type or None))
    identifier = str(record.get("notice-identifier") or "").strip().lower() or None
    buyers = _dedupe([b for b in (clean_text(x) for x in localized(record.get("buyer-name"))) if b])
    contracts = [CONTRACT_TYPES.get(str(c).lower()) for c in as_list(record.get("contract-nature"))]

    return CanonicalTender(
        tender_uid=make_tender_uid("ted", source_id),
        source="ted",
        source_id=source_id.strip(),
        version_hash=compute_content_hash(record),
        collected_at=collected_at.astimezone(UTC),
        notice_type=nature,
        notice_type_label=label,
        payload_format=raw_type or None,
        title=title,
        description="\n\n".join(paragraphs)[:MAX_TEXT_CHARS] or None,
        buyer_name=" ; ".join(buyers) or None,
        published_on=published,
        deadline_at=deadline(record),
        departments=departments(record),
        cpv_codes=sorted(
            {c for c in map(normalize_cpv, as_list(record.get("classification-cpv"))) if c}
        ),
        descriptors=[],
        contract_types=_dedupe([c for c in contracts if c]),
        procedure=PROCEDURES.get(str(record.get("procedure-type") or "")),
        estimated_amount_eur=amount(record),
        linked_notices=[],
        official_url=notice_url(source_id.strip()),
        notice_identifier=identifier,
        terms_json=_terms_json(extract_ted(record)),
    )
