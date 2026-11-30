"""Collecteur TED (voir `ingestion.common.collector` pour le déroulé commun).

L'identifiant d'un avis est son numéro de publication (`807294-2026`) : un avis
rectificatif (`corr`) a son propre numéro, comme un rectificatif BOAMP a son `idweb`.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from ingestion.common.collector import DailyCollector
from ingestion.ted.client import TedClient

SOURCE = "ted"
RAW_TOPIC = "tenders.raw.ted"


def notice_url(publication_number: str) -> str:
    return f"https://ted.europa.eu/fr/notice/-/detail/{publication_number}"


class TedCollector(DailyCollector):
    SOURCE = SOURCE
    _client: TedClient

    def fetch_day(self, day: date, extra_where: str | None) -> list[dict[str, Any]]:
        return self._client.search_day(day, extra_where)

    def source_id(self, record: dict[str, Any]) -> str:
        number = record.get("publication-number")
        if not isinstance(number, str) or not number.strip():
            raise ValueError("publication-number absent ou vide")
        return number

    def official_url(self, record: dict[str, Any]) -> str | None:
        return notice_url(self.source_id(record))
