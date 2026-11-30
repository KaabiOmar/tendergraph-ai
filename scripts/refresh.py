"""Boucle incrémentale du prototype : nouveaux avis -> recommandations à jour.

    collecte incrémentale BOAMP et TED (bronze + tenders.raw.{boamp,ted})
      -> Spark Structured Streaming (silver + tenders.normalized)
      -> chargement PostgreSQL (seules les versions nouvelles ou modifiées ; avis TED
         déjà publiés au BOAMP rattachés à l'avis BOAMP)
      -> embeddings manquants
      -> matching de l'entreprise configurée

    uv run --env-file .env --group streaming --group ai python -m scripts.refresh
    uv run --env-file .env --group streaming --group ai python -m scripts.refresh --every 3600

Planification locale : `--every` (processus qui reste actif) ou une tâche cron /
launchd qui appelle la commande sans `--every`. Sur AWS, ce rôle reviendra à
EventBridge Scheduler (hors périmètre du prototype).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

log = logging.getLogger("tendergraph.refresh")
ROOT = Path(__file__).resolve().parents[1]


def _java_env() -> dict[str, str]:
    env = dict(os.environ)
    if "JAVA_HOME" not in env and Path("/usr/libexec/java_home").exists():
        found = subprocess.run(
            ["/usr/libexec/java_home", "-v", "17"], capture_output=True, text=True, check=False
        )
        if found.returncode == 0:
            env["JAVA_HOME"] = found.stdout.strip()
    return env


FIRST_RUN_DAYS = 30


def refresh_once() -> dict[str, object]:
    from ai.embeddings.e5 import E5Embedder
    from ai.embeddings.indexer import index_chunks, index_references, index_tenders
    from ai.matching.cli import main as run_match
    from ingestion.boamp.client import BoampClient
    from ingestion.boamp.collector import BoampCollector
    from ingestion.common.publisher import KafkaPublisher
    from ingestion.common.state import CollectorState
    from ingestion.ted.client import TedClient
    from ingestion.ted.collector import TedCollector
    from storage.lake import layer_path
    from storage.loaders.silver_loader import load

    started = time.perf_counter()
    summary: dict[str, object] = {"started_at": datetime.now(UTC).isoformat()}

    state = CollectorState(layer_path("_state", "collector.sqlite"))
    publisher = KafkaPublisher()
    summary["collect"] = {}
    try:
        for name, collector_cls, client in (
            ("boamp", BoampCollector, BoampClient()),
            ("ted", TedCollector, TedClient()),
        ):
            collector = collector_cls(client, publisher, state)
            try:
                if state.last_day(name) is None:  # première collecte de cette source
                    today = date.today()
                    report = collector.run(today - timedelta(days=FIRST_RUN_DAYS - 1), today)
                else:
                    report = collector.run_incremental(date.today())
            finally:
                client.close()
            summary["collect"][name] = {
                "days": report.days,
                "records": report.records,
                "published": report.published,
                "updated": report.updated,
                "unchanged": report.unchanged,
                "dead_letters": report.dead_letters,
                "errors": report.errors,
            }
    finally:
        state.close()

    stream = subprocess.run(
        [sys.executable, "-m", "streaming.spark.stream_job"],
        cwd=ROOT,
        env=_java_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    if stream.returncode != 0:
        raise RuntimeError(f"job Spark en échec : {stream.stderr[-2000:]}")
    batches = [
        json.loads(line[line.index("{") :])
        for line in stream.stdout.replace("\r", "\n").splitlines()
        if '"batch_id"' in line
    ]
    summary["stream"] = {
        "micro_batches": len(batches),
        "new_versions": sum(b["new_versions"] for b in batches),
        "dead_letters": sum(b["dead_letters"] for b in batches),
    }

    summary["load"] = load()
    embedder = E5Embedder()
    summary["index"] = {
        "tenders": index_tenders(embedder),
        "chunks": index_chunks(embedder),
        "references": index_references(embedder),
    }
    summary["match_exit_code"] = run_match()
    summary["duration_s"] = round(time.perf_counter() - started, 1)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Boucle incrémentale TenderGraph")
    parser.add_argument("--every", type=int, help="Relance toutes les N secondes")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    while True:
        try:
            print(json.dumps(refresh_once(), ensure_ascii=False, indent=2, default=str), flush=True)
        except Exception:
            log.exception("Rafraîchissement en échec")
            if not args.every:
                return 1
        if not args.every:
            return 0
        time.sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())
