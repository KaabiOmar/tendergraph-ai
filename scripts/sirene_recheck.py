"""Relit SIRENE pour chaque entreprise qui a un SIREN (contrôle périodique).

Ne modifie aucun champ du profil : garde le statut administratif et les valeurs
publiques vues (`companies.sirene_*`) ; les écarts sont affichés sur la page Profil,
où l'utilisateur choisit ce qu'il applique. À planifier (cron, EventBridge) une fois
par semaine : SIRENE change peu et l'API publique est limitée à 7 requêtes/s.

    uv run --env-file .env python -m scripts.sirene_recheck
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

from sqlalchemy import select

from ingestion.sirene import compare
from ingestion.sirene.client import SireneClient, SireneError
from storage.database.models import Company, CompanyLocation
from storage.database.session import session_scope

log = logging.getLogger(__name__)


def recheck(client: SireneClient) -> dict[str, int]:
    stats = {"checked": 0, "ceased": 0, "with_differences": 0, "not_found": 0, "errors": 0}
    with session_scope() as session:
        companies = session.scalars(select(Company).where(Company.siren.is_not(None))).all()
        for company in companies:
            try:
                found = client.lookup(company.siren)
            except (SireneError, ValueError) as exc:
                log.warning("SIRENE en échec pour %s : %s", company.id, exc)
                stats["errors"] += 1
                continue
            if found is None:
                stats["not_found"] += 1
                continue
            company.sirene_active = found.active
            company.sirene_checked_at = datetime.now(UTC)
            company.sirene_snapshot = compare.snapshot(found)
            hq = session.scalar(
                select(CompanyLocation).where(
                    CompanyLocation.company_id == company.id,
                    CompanyLocation.kind == "headquarters",
                )
            )
            diffs = compare.differences(
                {
                    f: getattr(company, f)
                    for f in ("name", "siret", "legal_form", "naf_code", "size_band")
                },
                (hq.postal_code, hq.city, hq.department) if hq else None,
                company.sirene_snapshot,
            )
            stats["checked"] += 1
            stats["ceased"] += not found.active
            stats["with_differences"] += bool(diffs)
    return stats


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    client = SireneClient()
    try:
        stats = recheck(client)
    finally:
        client.close()
    print(json.dumps(stats, ensure_ascii=False))
    return 1 if stats["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
