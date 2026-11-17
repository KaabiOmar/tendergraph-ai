"""Publication des événements vers Kafka (producteur idempotent, clé = tender_uid)."""

from __future__ import annotations

import os
from typing import Protocol

from ingestion.common.events import DeadLetterEvent, TenderEvent
from streaming.kafka.topics import topic

DEAD_LETTER_TOPIC = "tenders.dead-letter"


class EventPublisher(Protocol):
    def publish(self, topic: str, event: TenderEvent) -> None: ...

    def publish_dead_letter(self, event: DeadLetterEvent) -> None: ...

    def flush(self) -> None: ...


class KafkaPublisher:
    """Producteur confluent-kafka. `flush()` lève si un message n'a pas été acquitté."""

    def __init__(self, bootstrap_servers: str | None = None) -> None:
        from confluent_kafka import Producer

        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap_servers
                or os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
                "enable.idempotence": True,
                "broker.address.family": "v4",
                "acks": "all",
                "compression.type": "zstd",
                # Les payloads BOAMP font parfois plusieurs centaines de Ko
                "message.max.bytes": 5_000_000,
            }
        )
        self._errors: list[str] = []

    def _on_delivery(self, err: object, _msg: object) -> None:
        if err is not None:
            self._errors.append(str(err))

    def publish(self, topic: str, event: TenderEvent) -> None:
        self._producer.produce(
            topic, key=event.kafka_key(), value=event.kafka_value(), on_delivery=self._on_delivery
        )
        self._producer.poll(0)

    def publish_dead_letter(self, event: DeadLetterEvent) -> None:
        self._producer.produce(
            topic(DEAD_LETTER_TOPIC),
            key=(event.original_key or "").encode("utf-8") or None,
            value=event.model_dump_json().encode("utf-8"),
            on_delivery=self._on_delivery,
        )
        self._producer.poll(0)

    def flush(self) -> None:
        remaining = self._producer.flush(60)
        if remaining:
            raise RuntimeError(f"{remaining} message(s) Kafka non acquittés après 60 s")
        if self._errors:
            errors, self._errors = self._errors, []
            raise RuntimeError(f"Échec de livraison Kafka : {errors[:3]}")


class InMemoryPublisher:
    """Publisher pour les tests et les exécutions `--no-kafka`."""

    def __init__(self) -> None:
        self.events: list[tuple[str, TenderEvent]] = []
        self.dead_letters: list[DeadLetterEvent] = []

    def publish(self, topic: str, event: TenderEvent) -> None:
        self.events.append((topic, event))

    def publish_dead_letter(self, event: DeadLetterEvent) -> None:
        self.dead_letters.append(event)

    def flush(self) -> None:
        return None
