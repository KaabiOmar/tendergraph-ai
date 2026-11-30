"""Collecteur générique d'une source d'avis : API -> bronze (brut, non modifié) -> Kafka.

Commun à BOAMP et TED ; chaque source fournit la récupération d'un jour, l'identifiant
de l'avis et son lien officiel.

Une exécution :
1. récupère les avis jour par jour (historique : plage donnée ; incrémental :
   depuis la dernière date collectée, avec recouvrement pour rattraper les
   publications tardives) ;
2. écrit la réponse brute dans `bronze/<source>/date=AAAA-MM-JJ/<run_id>.jsonl` ;
3. émet `tender.published` (avis inconnu) ou `tender.updated` (hash différent)
   sur `tenders.raw.<source>` ; un avis inchangé ne produit rien ;
4. route vers `tenders.dead-letter` tout enregistrement inexploitable ;
5. écrit un rapport d'exécution dans `_reports/<source>/`.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError

from ingestion.common.events import (
    DeadLetterEvent,
    TenderEvent,
    compute_content_hash,
    make_tender_uid,
)
from ingestion.common.publisher import EventPublisher
from ingestion.common.state import CollectorState
from storage.lake import layer_path
from streaming.kafka.topics import topic

log = logging.getLogger(__name__)

INCREMENTAL_OVERLAP_DAYS = 2


@dataclass
class RunReport:
    run_id: str
    mode: str
    started_at: str
    first_day: str
    last_day: str
    extra_where: str | None = None
    days: int = 0
    records: int = 0
    published: int = 0
    updated: int = 0
    unchanged: int = 0
    dead_letters: int = 0
    errors: list[str] = field(default_factory=list)
    duration_s: float = 0.0


def bronze_file(source: str, day: date, run_id: UUID, lake_uri: str | None = None) -> Path:
    return layer_path("bronze", source, f"date={day.isoformat()}", f"{run_id}.jsonl", uri=lake_uri)


class DailyCollector:
    """À fournir par chaque source : `SOURCE`, `fetch_day`, `source_id`, `official_url`."""

    SOURCE: str = ""

    @property
    def raw_topic(self) -> str:
        return f"tenders.raw.{self.SOURCE}"

    def fetch_day(self, day: date, extra_where: str | None) -> list[dict[str, Any]]:
        raise NotImplementedError

    def source_id(self, record: dict[str, Any]) -> str:
        """Identifiant de l'avis ; `ValueError` s'il est absent."""
        raise NotImplementedError

    def official_url(self, record: dict[str, Any]) -> str | None:
        return None

    def build_event(
        self, record: dict[str, Any], change: str, run_id: UUID, collected_at: datetime
    ) -> TenderEvent:
        return TenderEvent.from_payload(
            source=self.SOURCE,
            source_id=self.source_id(record),
            payload=record,
            event_type="tender.published" if change == "new" else "tender.updated",
            collector_run_id=run_id,
            official_url=self.official_url(record),
            collected_at=collected_at,
        )

    def __init__(
        self,
        client: Any,
        publisher: EventPublisher,
        state: CollectorState,
        lake_uri: str | None = None,
    ) -> None:
        self._client = client
        self._publisher = publisher
        self._state = state
        self._lake_uri = lake_uri

    def run_incremental(self, today: date, extra_where: str | None = None) -> RunReport:
        last = self._state.last_day(self.SOURCE)
        if last is None:
            raise RuntimeError(
                "Aucune collecte précédente : lancer d'abord une collecte historique"
            )
        start = last - timedelta(days=INCREMENTAL_OVERLAP_DAYS)
        return self.run(start, today, mode="incremental", extra_where=extra_where)

    def run(
        self,
        first_day: date,
        last_day: date,
        *,
        mode: str = "backfill",
        extra_where: str | None = None,
    ) -> RunReport:
        if first_day > last_day:
            raise ValueError("first_day > last_day")
        run_id = uuid4()
        started = time.perf_counter()
        report = RunReport(
            run_id=str(run_id),
            mode=mode,
            started_at=datetime.now(UTC).isoformat(),
            first_day=first_day.isoformat(),
            last_day=last_day.isoformat(),
            extra_where=extra_where,
        )
        day = first_day
        while day <= last_day:
            try:
                records = self.fetch_day(day, extra_where)
                self._ingest_day(day, records, run_id, report, move_cursor=extra_where is None)
            except Exception as exc:  # une journée en échec ne bloque pas les suivantes
                log.exception("Échec de la collecte du %s", day)
                report.errors.append(f"{day.isoformat()}: {type(exc).__name__}: {exc}")
            day += timedelta(days=1)
        return self._finish(report, started)

    def _finish(self, report: RunReport, started: float) -> RunReport:
        self._publisher.flush()
        report.duration_s = round(time.perf_counter() - started, 2)
        self._write_report(report)
        return report

    def _ingest_day(
        self,
        day: date,
        records: list[dict[str, Any]],
        run_id: UUID,
        report: RunReport,
        *,
        move_cursor: bool,
    ) -> None:
        collected_at = datetime.now(UTC)
        if records:
            path = bronze_file(self.SOURCE, day, run_id, self._lake_uri)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8") as fh:
                for record in records:
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        report.days += 1
        report.records += len(records)

        sent: list[TenderEvent] = []
        for index, record in enumerate(records):
            try:
                change = self._state.classify(
                    make_tender_uid(self.SOURCE, self.source_id(record)),
                    compute_content_hash(record),
                )
                if change == "unchanged":
                    report.unchanged += 1
                    continue
                event = self.build_event(record, change, run_id, collected_at)
            except (ValueError, ValidationError) as exc:
                self._dead_letter(record, index, exc)
                report.dead_letters += 1
                continue
            self._publisher.publish(topic(self.raw_topic), event)
            sent.append(event)
        # L'état n'avance qu'après acquittement de Kafka : un échec de livraison
        # fait réémettre ces avis à la prochaine exécution (au moins une fois).
        self._publisher.flush()
        for event in sent:
            self._state.remember(event.tender_uid, event.content_hash)
            if event.event_type == "tender.published":
                report.published += 1
            else:
                report.updated += 1
        if move_cursor:
            self._state.set_last_day(self.SOURCE, day)

    def _dead_letter(self, record: dict[str, Any], index: int, exc: Exception) -> None:
        self._publisher.publish_dead_letter(
            DeadLetterEvent(
                failed_at=datetime.now(UTC),
                error_type=type(exc).__name__,
                error_message=str(exc)[:2000],
                origin_topic=f"collector.{self.SOURCE}",
                origin_partition=0,
                origin_offset=index,
                original_key=None,
                original_value=json.dumps(record, ensure_ascii=False)[:100_000],
            )
        )

    def _write_report(self, report: RunReport) -> None:
        path = layer_path("_reports", self.SOURCE, f"{report.run_id}.json", uri=self._lake_uri)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2), encoding="utf-8")
