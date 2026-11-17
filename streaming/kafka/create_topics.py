"""Crée les topics déclarés dans `topics.py` (idempotent : les topics existants sont ignorés).

uv run python -m streaming.kafka.create_topics
"""

from __future__ import annotations

import os
import sys

from streaming.kafka.topics import TOPICS, topic

MAX_MESSAGE_BYTES = "5000000"  # avis BOAMP volumineux (eForms)


def main() -> int:
    from confluent_kafka.admin import AdminClient, NewTopic

    admin = AdminClient(
        {"bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")}
    )
    existing = set(admin.list_topics(timeout=10).topics)
    missing = [t for t in TOPICS if topic(t.name) not in existing]
    for spec in TOPICS:
        if topic(spec.name) in existing:
            print(f"= {topic(spec.name)} (existe déjà)")
    if not missing:
        return 0
    futures = admin.create_topics(
        [
            NewTopic(
                topic(t.name),
                num_partitions=t.partitions,
                replication_factor=1,
                config={
                    "retention.ms": str(t.retention_ms),
                    "max.message.bytes": MAX_MESSAGE_BYTES,
                },
            )
            for t in missing
        ]
    )
    failed = False
    for name, future in futures.items():
        try:
            future.result()
            print(f"+ {name}")
        except Exception as exc:
            print(f"✘ {name}: {exc}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
