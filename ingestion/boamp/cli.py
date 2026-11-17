"""Ligne de commande du collecteur BOAMP.

    uv run python -m ingestion.boamp.cli backfill --days 30
    uv run python -m ingestion.boamp.cli query \\
        --where "nature='ATTRIBUTION' and search(titulaire, 'ADIMEO')"
    uv run python -m ingestion.boamp.cli incremental
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict
from datetime import date, timedelta

from ingestion.boamp.client import BoampClient
from ingestion.boamp.collector import BoampCollector
from ingestion.common.publisher import EventPublisher, InMemoryPublisher, KafkaPublisher
from ingestion.common.state import CollectorState
from storage.lake import layer_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collecte des avis BOAMP")
    sub = parser.add_subparsers(dest="mode", required=True)
    backfill = sub.add_parser("backfill", help="Collecte historique par tranches d'un jour")
    backfill.add_argument("--days", type=int, help="Nombre de jours jusqu'à aujourd'hui inclus")
    backfill.add_argument("--from", dest="first", type=date.fromisoformat)
    backfill.add_argument("--to", dest="last", type=date.fromisoformat)
    backfill.add_argument("--where", help="Filtre ODSQL supplémentaire (collecte ciblée)")
    incremental = sub.add_parser("incremental", help="Depuis la dernière date collectée")
    incremental.add_argument("--where")
    query = sub.add_parser("query", help="Collecte ciblée en un seul export (filtre ODSQL)")
    query.add_argument("--where", required=True)
    for p in (backfill, incremental, query):
        p.add_argument("--no-kafka", action="store_true", help="N'émet pas vers Kafka")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    today = date.today()
    publisher: EventPublisher = InMemoryPublisher() if args.no_kafka else KafkaPublisher()
    state = CollectorState(layer_path("_state", "collector.sqlite"))
    client = BoampClient()
    try:
        collector = BoampCollector(client, publisher, state)
        if args.mode == "incremental":
            report = collector.run_incremental(today, extra_where=args.where)
        elif args.mode == "query":
            report = collector.run_query(args.where)
        else:
            if args.days:
                first, last = today - timedelta(days=args.days - 1), today
            elif args.first:
                first, last = args.first, args.last or today
            else:
                parser.error("--days ou --from requis")
            report = collector.run(first, last, extra_where=args.where)
    finally:
        client.close()
        state.close()
    print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
