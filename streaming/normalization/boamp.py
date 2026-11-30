"""Normalisation BOAMP -> schéma canonique (fonctions pures, sans Spark).

Appelée à l'identique par le job batch (historique `bronze/`) et par le job
Structured Streaming (`tenders.raw.boamp`) : une logique, deux modes.

Règles :
- aucune donnée personnelle ne sort : seuls des champs listés sont recopiés, et
  le texte libre passe par `scrub_text` (e-mails, téléphones) ;
- dates en UTC ; CPV sur 8 chiffres ; montants en float ;
- un champ absent reste `None` (affiché « Non renseigné »), jamais deviné.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any

from ai.extraction.notice_terms import NoticeTerms, extract_boamp
from ingestion.common.events import compute_content_hash, make_tender_uid
from ingestion.common.pii import scrub_text
from streaming.normalization.canonical import CanonicalTender

MAX_TEXT_CHARS = 20_000
_WS = re.compile(r"\s+")
_CPV = re.compile(r"\d{8}")


def clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    text = _WS.sub(" ", scrub_text(str(value))).strip()
    return text or None


def normalize_cpv(value: Any) -> str | None:
    """`45262700`, `45262700-7`, `"45262700 "` -> `45262700` ; sinon None."""
    if value is None:
        return None
    match = _CPV.search(str(value).replace(" ", ""))
    return match.group(0) if match else None


def parse_amount(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).replace("\N{NARROW NO-BREAK SPACE}", "").replace(" ", "").replace(",", ".")
    try:
        amount = float(text)
    except ValueError:
        return None
    return amount if amount > 0 else None


def parse_utc(value: Any) -> datetime | None:
    """Horodatage BOAMP (`2026-12-08T12:00:00+00:00` ou sans fuseau) -> datetime UTC."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    # Sans fuseau, l'heure publiée est interprétée comme UTC (pas d'invention de décalage).
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def parse_day(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def text_of(value: Any) -> str | None:
    """eForms encode le texte en `{"@languageID": "FRA", "#text": "..."}`."""
    if isinstance(value, dict):
        value = value.get("#text")
    if isinstance(value, list):
        value = " ".join(t for t in (text_of(v) for v in value) if t)
    return str(value) if value not in (None, "") else None


def walk(value: Any, *path: str) -> Iterator[Any]:
    """Tous les nœuds atteints par `path`, en traversant les listes."""
    if not path:
        yield value
        return
    for item in as_list(value):
        if isinstance(item, dict) and path[0] in item:
            yield from walk(item[path[0]], *path[1:])


def _extract_fnsimple(root: dict[str, Any]) -> tuple[list[str], list[str], float | None]:
    # Sections observées à côté de `organisme` : `initial` (appel d'offres),
    # `attribution`, `rectificatif`, `annulation`.
    texts: list[str | None] = []
    cpvs: list[Any] = []
    amount: float | None = None
    for name, section in root.items():
        if name == "organisme":
            continue
        texts += [text_of(v) for v in walk(section, "natureMarche", "intitule")]
        texts += [text_of(v) for v in walk(section, "natureMarche", "description")]
        texts += [text_of(v) for v in walk(section, "lots", "lot", "description")]
        cpvs += list(walk(section, "natureMarche", "codeCPV", "objetPrincipal", "classPrincipale"))
        cpvs += list(walk(section, "lots", "lot", "codeCPV", "objetPrincipal", "classPrincipale"))
        if amount is None:
            amount = next(
                (parse_amount(v) for v in walk(section, "natureMarche", "valeurEstimee", "valeur")),
                None,
            )
    return [t for t in texts if t], [c for c in map(normalize_cpv, cpvs) if c], amount


def _extract_mapa(root: dict[str, Any]) -> tuple[list[str], list[str], float | None]:
    # Sections observées : `initial`, `rectificatif`, `annulation`. Sur 614 avis MAPA
    # (19/10-17/11/2026), le CPV n'apparaît que dans `rectificatif` / `annulation`.
    texts: list[str | None] = []
    cpvs: list[Any] = []
    for section in root.values():
        texts += [text_of(v) for v in walk(section, "description", "objet")]
        texts += [text_of(v) for v in walk(section, "caracteristiques", "principales")]
        texts += [text_of(v) for v in walk(section, "lots", "lot", "description")]
        cpvs += list(walk(section, "description", "CPV", "objetPrincipal", "classPrincipale"))
    return [t for t in texts if t], [c for c in map(normalize_cpv, cpvs) if c], None


def _extract_eforms(root: dict[str, Any]) -> tuple[list[str], list[str], float | None]:
    # Racine : ContractNotice, ContractAwardNotice, PriorInformationNotice...
    texts: list[str | None] = []
    cpvs: list[Any] = []
    amount: float | None = None
    for notice in root.values():
        for project in [
            *walk(notice, "cac:ProcurementProject"),
            *walk(notice, "cac:ProcurementProjectLot", "cac:ProcurementProject"),
        ]:
            texts += [text_of(v) for v in walk(project, "cbc:Name")]
            texts += [text_of(v) for v in walk(project, "cbc:Description")]
            for path in (
                "cac:MainCommodityClassification",
                "cac:AdditionalCommodityClassification",
            ):
                cpvs += [text_of(v) for v in walk(project, path, "cbc:ItemClassificationCode")]
            if amount is None:
                amount = next(
                    (
                        parse_amount(text_of(v))
                        for v in walk(
                            project,
                            "cac:RequestedTenderTotal",
                            "cbc:EstimatedOverallContractAmount",
                        )
                    ),
                    None,
                )
    return [t for t in texts if t], [c for c in map(normalize_cpv, cpvs) if c], amount


EXTRACTORS = {"FNSimple": _extract_fnsimple, "MAPA": _extract_mapa, "EFORMS": _extract_eforms}


def parse_donnees(raw: Any) -> tuple[str | None, list[str], list[str], float | None]:
    """(format, textes, CPV, montant) ; un `donnees` illisible donne des listes vides."""
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return None, [], [], None
    if not isinstance(data, dict) or not data:
        return None, [], [], None
    fmt = next(iter(data))
    extractor = EXTRACTORS.get(fmt)
    if extractor is None or not isinstance(data[fmt], dict):
        return fmt, [], [], None
    texts, cpvs, amount = extractor(data[fmt])
    return fmt, texts, cpvs, amount


_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def eforms_notice_id(raw: Any) -> str | None:
    """`cbc:ID` (schemeName `notice-id`) d'un avis eForms : identifiant partagé avec TED."""
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("EFORMS"), dict):
        return None
    for notice in data["EFORMS"].values():
        for ident in as_list(notice.get("cbc:ID") if isinstance(notice, dict) else None):
            if isinstance(ident, dict) and ident.get("@schemeName") != "notice-id":
                continue
            value = (text_of(ident) or "").strip().lower()
            if _UUID.match(value):
                return value
    return None


def _terms_json(terms: NoticeTerms | None) -> str | None:
    return terms.model_dump_json() if terms is not None else None


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for item in items:
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def normalize_boamp(record: dict[str, Any], collected_at: datetime) -> CanonicalTender:
    """Avis brut BOAMP -> version canonique. Lève `ValueError` si l'avis est inexploitable."""
    source_id = record.get("idweb")
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("idweb absent ou vide")
    title = clean_text(record.get("objet"))
    if not title:
        raise ValueError(f"avis {source_id} sans objet")
    published = parse_day(record.get("dateparution"))
    if published is None:
        raise ValueError(f"avis {source_id} sans date de parution valide")

    fmt, raw_texts, cpvs, amount = parse_donnees(record.get("donnees"))
    paragraphs = _dedupe([t for t in (clean_text(x) for x in raw_texts) if t and t != title])
    description = "\n\n".join(paragraphs)[:MAX_TEXT_CHARS] or None

    return CanonicalTender(
        tender_uid=make_tender_uid("boamp", source_id),
        source="boamp",
        source_id=source_id.strip(),
        version_hash=compute_content_hash(record),
        collected_at=collected_at.astimezone(UTC),
        notice_type=record.get("nature"),
        notice_type_label=record.get("nature_libelle"),
        payload_format=fmt,
        title=title,
        description=description,
        buyer_name=clean_text(record.get("nomacheteur")),
        published_on=published,
        deadline_at=parse_utc(record.get("datelimitereponse")),
        departments=sorted({str(d).strip() for d in as_list(record.get("code_departement")) if d}),
        cpv_codes=sorted(set(cpvs)),
        descriptors=_dedupe([str(d) for d in as_list(record.get("descripteur_libelle")) if d]),
        contract_types=_dedupe([str(t) for t in as_list(record.get("type_marche")) if t]),
        procedure=record.get("procedure_libelle"),
        estimated_amount_eur=amount,
        linked_notices=sorted({str(a) for a in as_list(record.get("annonce_lie")) if a}),
        official_url=record.get("url_avis"),
        notice_identifier=eforms_notice_id(record.get("donnees")) if fmt == "EFORMS" else None,
        terms_json=_terms_json(extract_boamp(record.get("donnees"))),
    )
