"""Chargement `silver/tenders` -> PostgreSQL (idempotent).

- `tenders` : upsert sur `tender_uid` ; si la version change, l'embedding et les
  passages de l'avis sont invalidés pour être recalculés ;
- `tender_versions` : une ligne par version connue ;
- doublons entre sources : un avis TED qui a le même identifiant eForms qu'un avis
  BOAMP pointe vers lui (`duplicate_of_id`) et sort du matching ; le lien est
  recalculé à chaque chargement (l'avis BOAMP peut arriver après l'avis TED).

    uv run --env-file .env --group backend python -m storage.loaders.silver_loader
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from sqlalchemy import bindparam, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from storage.database.models import Tender, TenderChunk, TenderVersion
from storage.database.session import session_scope
from storage.lake import layer_path

TENDER_FIELDS = (
    "tender_uid",
    "source",
    "source_id",
    "notice_type",
    "notice_type_label",
    "title",
    "description",
    "buyer_name",
    "published_on",
    "deadline_at",
    "departments",
    "cpv_codes",
    "descriptors",
    "contract_types",
    "procedure",
    "estimated_amount_eur",
    "linked_notices",
    "official_url",
    "notice_identifier",
)


def read_parquet_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return pq.read_table(path).to_pylist()


def to_tender_values(row: dict[str, Any]) -> dict[str, Any]:
    values = {f: row.get(f) for f in TENDER_FIELDS}
    for list_field in ("departments", "cpv_codes", "descriptors", "contract_types"):
        values[list_field] = list(values[list_field] or [])
    values["linked_notices"] = list(values["linked_notices"] or [])
    values["terms"] = json.loads(row["terms_json"]) if row.get("terms_json") else None
    values["current_version_hash"] = row["version_hash"]
    values["version_count"] = int(row.get("version_number") or 1)
    return values


def upsert_tenders(session: Session, rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    stats = {"inserted": 0, "updated": 0, "unchanged": 0}
    # Champs ajoutés au schéma canonique après coup : recopiés sur les avis inchangés
    # sans les traiter comme une nouvelle version (l'embedding reste valable)
    late = {"notice_identifier": "notice_identifier", "terms": "terms"}
    existing = {
        row.tender_uid: row
        for row in session.execute(
            select(
                Tender.tender_uid, Tender.current_version_hash, *(getattr(Tender, c) for c in late)
            )
        ).all()
    }
    batch = []
    changed_uids = []
    backfill: list[dict[str, Any]] = []
    for row in rows:
        known = existing.get(row["tender_uid"])
        previous = known.current_version_hash if known else None
        if previous == row["version_hash"]:
            stats["unchanged"] += 1
            fresh = to_tender_values(row)
            # Valeur absente comprise : un extracteur corrigé peut retirer des termes faux
            if any(getattr(known, c) != fresh[c] for c in late):
                backfill.append({"b_uid": row["tender_uid"], **{f"b_{c}": fresh[c] for c in late}})
            continue
        stats["inserted" if previous is None else "updated"] += 1
        if previous is not None:
            changed_uids.append(row["tender_uid"])
        batch.append(to_tender_values(row))
    for start in range(0, len(batch), 500):
        chunk = batch[start : start + 500]
        stmt = insert(Tender).values(chunk)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Tender.tender_uid],
            set_={
                **{c: stmt.excluded[c] for c in chunk[0] if c != "tender_uid"},
                "updated_at": func.now(),
            },
        )
        session.execute(stmt)
    if backfill:  # une seule requête préparée, exécutée pour toutes les lignes
        table = Tender.__table__
        session.execute(
            update(table)
            .where(table.c.tender_uid == bindparam("b_uid"))
            .values({c: bindparam(f"b_{c}", type_=table.c[c].type) for c in late}),
            backfill,
        )
    if backfill:
        stats["late_fields_backfilled"] = len(backfill)
    if changed_uids:
        # Nouvelle version : embedding et passages à recalculer sur le nouveau texte
        ids = select(Tender.id).where(Tender.tender_uid.in_(changed_uids))
        session.execute(delete(TenderChunk).where(TenderChunk.tender_id.in_(ids)))
        session.execute(
            update(Tender)
            .where(Tender.tender_uid.in_(changed_uids))
            .values(embedding=None, embedding_model=None)
        )
    return stats


def upsert_versions(session: Session, rows: Iterable[dict[str, Any]]) -> int:
    ids = dict(session.execute(select(Tender.tender_uid, Tender.id)).all())
    values = [
        {
            "tender_id": ids[r["tender_uid"]],
            "version_hash": r["version_hash"],
            "collected_at": r["collected_at"],
        }
        for r in rows
        if r["tender_uid"] in ids
    ]
    count = select(func.count()).select_from(TenderVersion)
    before = session.scalar(count) or 0
    for start in range(0, len(values), 1000):
        session.execute(
            insert(TenderVersion)
            .values(values[start : start + 1000])
            .on_conflict_do_nothing(index_elements=["tender_id", "version_hash"])
        )
    return (session.scalar(count) or 0) - before


DEDUPE_SQL = text(
    """
    WITH links AS (
        SELECT t.id, (
            -- même nature : un avis eForms rectificatif garde l'identifiant de l'avis
            -- initial ; un appel d'offres TED ne doit jamais pointer vers lui
            SELECT b.id FROM tenders b
            WHERE b.source = 'boamp' AND b.notice_identifier = t.notice_identifier
              AND b.notice_type IS NOT DISTINCT FROM t.notice_type
            ORDER BY b.published_on, b.tender_uid LIMIT 1
        ) AS target
        FROM tenders t
        WHERE t.source = 'ted'
    )
    UPDATE tenders t SET duplicate_of_id = links.target
    FROM links
    WHERE t.id = links.id AND t.duplicate_of_id IS DISTINCT FROM links.target
    """
)


def link_duplicates(session: Session) -> int:
    """Rattache chaque avis TED à l'avis BOAMP de même identifiant eForms ; renvoie le
    nombre d'avis TED marqués doublons."""
    session.execute(DEDUPE_SQL)
    return (
        session.scalar(
            select(func.count()).select_from(Tender).where(Tender.duplicate_of_id.is_not(None))
        )
        or 0
    )


def load() -> dict[str, Any]:
    latest = read_parquet_rows(layer_path("silver", "tenders", "latest"))
    versions = read_parquet_rows(layer_path("silver", "tenders", "versions"))
    if not latest:
        raise RuntimeError("silver/tenders/latest vide : lancer d'abord `make spark-batch`")
    with session_scope() as session:
        stats = upsert_tenders(session, latest)
        stats["versions_inserted"] = upsert_versions(session, versions)
        stats["ted_duplicates_of_boamp"] = link_duplicates(session)
        stats["tenders_in_db"] = session.scalar(select(func.count()).select_from(Tender))
    return stats


def main() -> int:
    print(json.dumps(load(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
