"""Import des marchés remportés depuis le BOAMP (avis d'attribution, données publiques).

1. `search` : avis d'attribution dont un titulaire correspond au nom donné
   (recherche plein texte BOAMP puis contrôle sur mots entiers) ;
2. l'entreprise choisit les avis qui la concernent vraiment (homonymes) ;
3. `import_selected` : chaque avis devient une référence `boamp_award` validée,
   et les compétences déduites (descripteurs, codes CPV) sont recalculées sur
   l'ensemble des références BOAMP, avec le nombre d'avis qui les justifient.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ingestion.boamp.client import BoampClient
from storage.database.models import CompanyReference, CompanySkill
from streaming.normalization.boamp import as_list, normalize_boamp
from streaming.normalization.canonical import CanonicalTender

MAX_RESULTS = 200
_ODSQL_UNSAFE = re.compile(r"[\"'\\]")


def odsql_where(name: str) -> str:
    """Filtre ODSQL : avis d'attribution dont le champ titulaire contient `name`."""
    cleaned = _ODSQL_UNSAFE.sub(" ", name).strip()
    if len(cleaned) < 3:
        raise ValueError("nom trop court pour une recherche (3 caractères minimum)")
    return f"nature='ATTRIBUTION' and search(titulaire, \"{cleaned}\")"


def awardee_mentions(record: dict[str, Any], name: str) -> list[str]:
    pattern = re.compile(rf"\b{re.escape(name.strip())}\b", re.IGNORECASE)
    return [str(t) for t in as_list(record.get("titulaire")) if pattern.search(str(t))]


def search(client: BoampClient, name: str) -> list[tuple[CanonicalTender, list[str]]]:
    records = client.export_where(odsql_where(name))
    out: dict[str, tuple[CanonicalTender, list[str]]] = {}
    now = datetime.now(UTC)
    for record in records:
        mentions = awardee_mentions(record, name)
        if not mentions:
            continue
        tender = normalize_boamp(record, now)
        out.setdefault(tender.source_id, (tender, mentions))
    ranked = sorted(out.values(), key=lambda x: x[0].published_on, reverse=True)
    return ranked[:MAX_RESULTS]


def import_selected(
    session: Session,
    organization_id: uuid.UUID,
    company_id: uuid.UUID,
    awards: list[CanonicalTender],
) -> tuple[int, int]:
    imported = skipped = 0
    for award in awards:
        result = session.execute(
            insert(CompanyReference)
            .values(
                organization_id=organization_id,
                company_id=company_id,
                title=award.title,
                description=award.description,
                buyer_name=award.buyer_name,
                awarded_on=award.published_on,
                departments=award.departments,
                cpv_codes=award.cpv_codes,
                descriptors=award.descriptors,
                source_notice_uid=award.tender_uid,
                source_url=award.official_url,
                estimated_amount_eur=award.estimated_amount_eur,
                contract_types=award.contract_types,
                origin="boamp_award",
                validated=True,
            )
            .on_conflict_do_nothing(index_elements=["company_id", "source_notice_uid"])
        )
        if result.rowcount:
            imported += 1
        else:
            skipped += 1
    refresh_derived_skills(session, organization_id, company_id)
    return imported, skipped


def refresh_derived_skills(
    session: Session, organization_id: uuid.UUID, company_id: uuid.UUID
) -> None:
    """Compétences déduites = descripteurs et CPV des références BOAMP, comptés par avis."""
    refs = session.scalars(
        select(CompanyReference).where(
            CompanyReference.organization_id == organization_id,
            CompanyReference.company_id == company_id,
            CompanyReference.origin == "boamp_award",
        )
    ).all()
    counts: list[tuple[str, str, int]] = [
        (label, "descriptor", n)
        for label, n in Counter(d for r in refs for d in set(r.descriptors or [])).most_common()
    ] + [
        (label, "cpv", n)
        for label, n in Counter(c for r in refs for c in set(r.cpv_codes or [])).most_common()
    ]
    # Une compétence qui n'est plus justifiée par aucune référence BOAMP disparaît
    stale = delete(CompanySkill).where(
        CompanySkill.organization_id == organization_id,
        CompanySkill.company_id == company_id,
        CompanySkill.kind.in_(("descriptor", "cpv")),
    )
    if counts:
        stale = stale.where(CompanySkill.label.not_in([label for label, _, _ in counts]))
    session.execute(stale)
    for label, kind, n in counts:
        source = f"{n} avis d'attribution BOAMP remporté{'s' if n > 1 else ''}"
        stmt = insert(CompanySkill).values(
            organization_id=organization_id,
            company_id=company_id,
            label=label,
            kind=kind,
            source=source,
            occurrences=n,
            validated=False,
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=["company_id", "label"],
                set_={"occurrences": stmt.excluded.occurrences, "source": stmt.excluded.source},
                where=CompanySkill.kind != "declared",
            )
        )
