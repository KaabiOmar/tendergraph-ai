"""Relais de la transactional outbox vers Kafka (§7.2.1).

Les événements sont écrits dans `outbox_events` dans la même transaction que la
donnée qu'ils décrivent ; ce relais les publie ensuite (au moins une fois, clé =
`organization_id:company_id` pour ordonner les événements d'un profil). Échec :
nouvel essai avec attente exponentielle ; après `MAX_ATTEMPTS`, l'événement part
dans `feedback.dead-letter` avec l'erreur. Les consommateurs dédoublonnent par
`event_id`. Le chemin interactif (retour -> nouveau classement) n'attend jamais
ce relais.

    uv run --env-file .env python -m streaming.kafka.outbox_relay          # en continu
    uv run --env-file .env python -m streaming.kafka.outbox_relay --once
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session, aliased

from storage.database.models import OutboxEvent
from storage.database.session import session_scope
from streaming.kafka.topics import topic

log = logging.getLogger("tendergraph.outbox")
MAX_ATTEMPTS = 5
BATCH = 200
DEAD_LETTER = "feedback.dead-letter"


class Producer(Protocol):
    def produce(self, topic: str, key: bytes, value: bytes, on_delivery: Callable) -> None: ...

    def flush(self, timeout: float) -> int: ...


def kafka_producer() -> Producer:
    from confluent_kafka import Producer as KafkaProducer

    return KafkaProducer(
        {
            "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
            "enable.idempotence": True,
            "acks": "all",
            "broker.address.family": "v4",
            "message.timeout.ms": 10_000,
        }
    )


def backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(2**attempts, 300))


def _record(outcome: dict[str, str | None], event_id: str):
    def callback(err, _msg) -> None:
        outcome[event_id] = None if err is None else str(err)

    return callback


def relay_once(producer: Producer, session: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    older = aliased(OutboxEvent)
    pending = session.scalars(
        select(OutboxEvent)
        .where(OutboxEvent.published_at.is_(None), OutboxEvent.dead_lettered.is_(False))
        .where(or_(OutboxEvent.next_attempt_at.is_(None), OutboxEvent.next_attempt_at <= now))
        # Ordre par clé (profil) : jamais un événement tant qu'un plus ancien de la même
        # clé attend une nouvelle tentative
        .where(
            ~exists().where(
                and_(
                    older.key == OutboxEvent.key,
                    older.created_at < OutboxEvent.created_at,
                    older.published_at.is_(None),
                    older.dead_lettered.is_(False),
                    older.next_attempt_at.is_not(None),
                    older.next_attempt_at > now,
                )
            )
        )
        .order_by(OutboxEvent.created_at)
        .limit(BATCH)
        .with_for_update(skip_locked=True)  # plusieurs relais possibles sans double envoi
    ).all()
    outcome: dict[str, str | None] = {}
    for ev in pending:
        producer.produce(
            topic(ev.topic),
            key=ev.key.encode(),
            value=json.dumps(ev.payload, ensure_ascii=False).encode(),
            on_delivery=_record(outcome, str(ev.id)),
        )
    if pending:
        producer.flush(15)
    stats = {"published": 0, "retried": 0, "dead_lettered": 0}
    to_dead_letter = []
    for ev in pending:
        error = outcome.get(str(ev.id), "pas d'accusé de réception du broker")
        if error is None:
            ev.published_at = datetime.now(UTC)
            stats["published"] += 1
            continue
        ev.attempts += 1
        ev.last_error = error[:1000]
        ev.next_attempt_at = now + backoff(ev.attempts)
        if ev.attempts >= MAX_ATTEMPTS:
            to_dead_letter.append(ev)
        else:
            stats["retried"] += 1
    # Mise en dead-letter seulement si la copie y est réellement publiée ; sinon
    # l'événement reste en file (une panne du broker ne perd jamais un événement)
    dead_outcome: dict[str, str | None] = {}
    for ev in to_dead_letter:
        producer.produce(
            topic(DEAD_LETTER),
            key=ev.key.encode(),
            value=json.dumps(
                {"original_topic": ev.topic, "error": ev.last_error, "event": ev.payload},
                ensure_ascii=False,
            ).encode(),
            on_delivery=_record(dead_outcome, str(ev.id)),
        )
    if to_dead_letter:
        producer.flush(15)
    for ev in to_dead_letter:
        if dead_outcome.get(str(ev.id), "pas d'accusé") is None:
            ev.dead_lettered = True
            stats["dead_lettered"] += 1
        else:
            stats["retried"] += 1
    return stats


def run(interval: float = 1.0, once: bool = False) -> int:
    producer = kafka_producer()
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    failures = 0
    while not stopping:
        try:
            with session_scope() as session:
                stats = relay_once(producer, session)
            failures = 0
        except Exception:  # base ou broker indisponible : on attend et on recommence
            failures += 1
            log.exception("Relais de l'outbox en échec (essai %d)", failures)
            time.sleep(min(2**failures, 60))
            continue
        if any(stats.values()):
            log.info("outbox : %s", stats)
        if once:
            print(json.dumps(stats))
            return 0
        time.sleep(interval)
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=1.0)
    args = parser.parse_args(argv)
    return run(args.interval, args.once)


if __name__ == "__main__":
    sys.exit(main())
