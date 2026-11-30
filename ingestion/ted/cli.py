"""Ligne de commande du collecteur TED.

uv run python -m ingestion.ted.cli backfill --days 30
uv run python -m ingestion.ted.cli incremental
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict
from datetime import date, timedelta

from ingestion.common.publisher import EventPublisher, InMemoryPublisher, KafkaPublisher
from ingestion.common.state import CollectorState
from ingestion.ted.client import TedClient
from ingestion.ted.collector import TedCollector
from storage.lake import layer_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collecte des avis TED (périmètre France)")
    sub = parser.add_subparsers(dest="mode", required=True)
    backfill = sub.add_parser("backfill", help="Collecte historique par tranches d'un jour")
    backfill.add_argument("--days", type=int, help="Nombre de jours jusqu'à aujourd'hui inclus")
    backfill.add_argument("--from", dest="first", type=date.fromisoformat)
    backfill.add_argument("--to", dest="last", type=date.fromisoformat)
    backfill.add_argument("--query", help="Critère de recherche experte TED supplémentaire")
    incremental = sub.add_parser("incremental", help="Depuis la dernière date collectée")
    incremental.add_argument("--query")
    for p in (backfill, incremental):
        p.add_argument("--no-kafka", action="store_true", help="N'émet pas vers Kafka")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    today = date.today()
    publisher: EventPublisher = InMemoryPublisher() if args.no_kafka else KafkaPublisher()
    state = CollectorState(layer_path("_state", "collector.sqlite"))
    client = TedClient()
    try:
        collector = TedCollector(client, publisher, state)
        if args.mode == "incremental":
            report = collector.run_incremental(today, extra_where=args.query)
        else:
            if args.days:
                first, last = today - timedelta(days=args.days - 1), today
            elif args.first:
                first, last = args.first, args.last or today
            else:
                parser.error("--days ou --from requis")
            report = collector.run(first, last, extra_where=args.query)
    finally:
        client.close()
        state.close()
    print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
