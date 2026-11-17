"""Fonctions partagées par les jobs batch et streaming (testées sans JVM)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ingestion.common.events import DeadLetterEvent, TenderEvent
from streaming.spark.common import normalize_partition
from streaming.spark.stream_job import parse_event

FIXTURE = Path(__file__).parents[1] / "fixtures/recorded/boamp/export_2026-11-13_sample.json"
COLLECTED = datetime(2026, 11, 17, 18, 0, tzinfo=UTC)


def records() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["records"]


def test_batch_and_stream_inputs_give_the_same_canonical_rows():
    record = records()[0]
    event = TenderEvent.from_payload(
        source="boamp",
        source_id=record["idweb"],
        payload=record,
        event_type="tender.published",
        collector_run_id=uuid4(),
        collected_at=COLLECTED,
    )
    ok, from_stream = parse_event(event.kafka_key(), event.kafka_value(), 0, 42)
    assert ok

    [(_, batch_row)] = normalize_partition([(json.dumps(record), COLLECTED)])
    [(_, stream_row)] = normalize_partition([from_stream])

    assert batch_row == stream_row


def test_invalid_envelope_becomes_a_dead_letter_with_its_origin():
    ok, dead_json = parse_event(b"boamp:1", b'{"schema_version": "1.0"}', 2, 17)

    assert not ok
    dead = DeadLetterEvent.model_validate_json(dead_json)
    assert (dead.origin_topic, dead.origin_partition, dead.origin_offset) == (
        "tenders.raw.boamp",
        2,
        17,
    )
    assert dead.original_key == "boamp:1"


def test_tampered_payload_is_rejected_by_the_content_hash_check():
    record = records()[0]
    event = TenderEvent.from_payload(
        source="boamp",
        source_id=record["idweb"],
        payload=record,
        event_type="tender.published",
        collector_run_id=uuid4(),
    )
    tampered = json.loads(event.kafka_value())
    tampered["payload"]["objet"] = "modifié en transit"

    ok, _ = parse_event(None, json.dumps(tampered).encode(), 0, 0)

    assert not ok


def test_unusable_record_is_rejected_not_dropped():
    bad = {**records()[0], "objet": ""}
    [(ok, reject)] = normalize_partition([(json.dumps(bad), COLLECTED)])

    assert not ok
    assert reject["source_id"] == bad["idweb"]
    assert reject["error_type"] == "ValueError"


def test_non_json_line_is_rejected():
    [(ok, reject)] = normalize_partition([("{pas du json", COLLECTED)])
    assert not ok and reject["source_id"] is None
