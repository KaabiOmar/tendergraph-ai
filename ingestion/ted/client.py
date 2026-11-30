"""Client de la Search API de TED (v3, anonyme, sans clé).

Vérifié sur l'API réelle le 30/11/2026 :
- `POST /v3/notices/search` avec une requête experte et la liste des champs voulus ;
- pagination `page` / `limit` (250 par page) ; `totalNoticeCount` donne le total ;
- environ 400 avis par jour avec un acheteur français ou un lieu d'exécution en France ;
- `notice-identifier` est l'identifiant eForms de l'avis : le même que `cbc:ID` des avis
  BOAMP au format eForms (vérifié sur 26-110512 / 796000-2026), ce qui permet de
  dédoublonner les deux sources.

Seuls des champs sans donnée personnelle sont demandés (aucun contact, ni e-mail, ni
téléphone) ; le nom de l'acheteur est celui d'un organisme public.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Any

from ingestion.common.http import PoliteClient

DEFAULT_BASE_URL = "https://api.ted.europa.eu"
PAGE_SIZE = 250
MAX_PAGES = 60  # 15 000 avis par jour : bien au-delà du volume observé
REQUESTS_PER_SECOND = 1.0
# Périmètre : marchés d'un acheteur français ou exécutés en France
SCOPE = "(organisation-country-buyer=FRA OR place-of-performance=FRA)"
FIELDS = (
    "publication-number",
    "notice-identifier",
    "notice-version",
    "notice-type",
    "publication-date",
    "title-proc",
    "title-lot",
    "description-proc",
    "description-lot",
    "buyer-name",
    "organisation-country-buyer",
    "place-of-performance",
    "place-of-performance-subdiv-lot",
    "place-of-performance-post-code-lot",
    "classification-cpv",
    "contract-nature",
    "procedure-type",
    "deadline-receipt-tender-date-lot",
    "deadline-receipt-tender-time-lot",
    # Procédures restreintes et négociées : date limite des demandes de participation
    "deadline-receipt-request-date-lot",
    "deadline-receipt-request-time-lot",
    "estimated-value-proc",
    "estimated-value-cur-proc",
    "estimated-value-lot",
    "estimated-value-cur-lot",
    # Conditions et critères (lus par ai.extraction.notice_terms)
    "award-criterion-type-lot",
    "award-criterion-name-lot",
    "award-criterion-description-lot",
    "award-criterion-number-lot",
    "award-criterion-number-weight-lot",
    "selection-criterion-description-lot",
    "duration-period-value-lot",
    "duration-period-unit-lot",
    "tender-variant",
    "reserved-procurement-lot",
    "guarantee-required-lot",
    "guarantee-required-description-lot",
)


class TedClient:
    def __init__(self, http: PoliteClient | None = None, base_url: str | None = None) -> None:
        self._http = http or PoliteClient(requests_per_second=REQUESTS_PER_SECOND)
        base = base_url or os.getenv("TED_API_BASE_URL", DEFAULT_BASE_URL)
        self.search_url = f"{base.rstrip('/')}/v3/notices/search"

    def search_day(self, day: date, extra_query: str | None = None) -> list[dict[str, Any]]:
        """Tous les avis du périmètre publiés un jour donné, tels que renvoyés par l'API."""
        query = f"{SCOPE} AND publication-date={day:%Y%m%d}"
        if extra_query:
            query = f"{query} AND ({extra_query})"
        return self.search(query)

    def search(self, query: str) -> list[dict[str, Any]]:
        notices: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            body = {"query": query, "fields": list(FIELDS), "limit": PAGE_SIZE, "page": page}
            payload = self._http.post(self.search_url, json=body).json()
            batch = payload.get("notices") or []
            notices.extend(batch)
            if "totalNoticeCount" not in payload:  # sans total, impossible de savoir si tout est lu
                raise RuntimeError(f"réponse TED sans totalNoticeCount pour « {query} »")
            total = int(payload["totalNoticeCount"])
            if not batch or len(notices) >= total:
                return notices
        raise RuntimeError(f"plus de {MAX_PAGES * PAGE_SIZE} avis pour « {query} »")

    def close(self) -> None:
        self._http.close()
