"""Collecteur BOAMP (voir `ingestion.common.collector` pour le déroulé commun).

L'identifiant d'un avis est `idweb` ; un rectificatif est un avis distinct.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

from ingestion.boamp.client import BoampClient
from ingestion.common.collector import DailyCollector, RunReport
from ingestion.common.collector import bronze_file as _bronze_file

log = logging.getLogger(__name__)

SOURCE = "boamp"
RAW_TOPIC = "tenders.raw.boamp"


def bronze_file(day: date, run_id, lake_uri: str | None = None):
    return _bronze_file(SOURCE, day, run_id, lake_uri)


class BoampCollector(DailyCollector):
    SOURCE = SOURCE
    _client: BoampClient

    def fetch_day(self, day: date, extra_where: str | None) -> list[dict[str, Any]]:
        return self._client.export_day(day, extra_where)

    def source_id(self, record: dict[str, Any]) -> str:
        source_id = record.get("idweb")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("idweb absent ou vide")
        return source_id

    def official_url(self, record: dict[str, Any]) -> str | None:
        return record.get("url_avis")

    def run_query(self, where: str) -> RunReport:
        """Collecte ciblée en un seul export (ex. avis d'attribution d'un titulaire).

        Les avis sont rangés en bronze par date de parution, comme une collecte
        normale ; le curseur de la collecte incrémentale ne bouge pas.
        """
        run_id = uuid4()
        started = time.perf_counter()
        report = RunReport(
            run_id=str(run_id),
            mode="query",
            started_at=datetime.now(UTC).isoformat(),
            first_day="",
            last_day="",
            extra_where=where,
        )
        try:
            records = self._client.export_where(where)
        except Exception as exc:
            log.exception("Échec de la collecte ciblée")
            report.errors.append(f"query: {type(exc).__name__}: {exc}")
            return self._finish(report, started)
        by_day: dict[date, list[dict[str, Any]]] = {}
        undated: list[dict[str, Any]] = []
        for record in records:
            try:
                by_day.setdefault(date.fromisoformat(str(record["dateparution"])[:10]), []).append(
                    record
                )
            except (KeyError, ValueError):
                undated.append(record)
        for day in sorted(by_day):
            self._ingest_day(day, by_day[day], run_id, report, move_cursor=False)
        for index, record in enumerate(undated):
            self._dead_letter(record, index, ValueError("dateparution absente ou invalide"))
            report.dead_letters += 1
        if by_day:
            report.first_day, report.last_day = min(by_day).isoformat(), max(by_day).isoformat()
        return self._finish(report, started)
