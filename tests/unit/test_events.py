"""Fixtures SYNTHÉTIQUES : elles testent le contrat, pas des données métier."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ingestion.common.events import (
    DeadLetterEvent,
    TenderEvent,
    compute_content_hash,
    make_tender_uid,
)
from streaming.kafka.topics import TOPIC_NAMES

SYNTHETIC_PAYLOAD = {"synthetic_fixture": True, "objet": "test", "lots": [1, 2]}


def make_event(**overrides):
    params = {
        "source": "boamp",
        "source_id": "TEST-0001",
        "payload": SYNTHETIC_PAYLOAD,
        "event_type": "tender.published",
        "collector_run_id": uuid4(),
    }
    params.update(overrides)
    return TenderEvent.from_payload(**params)


def test_tender_uid_is_source_prefixed():
    assert make_tender_uid("ted", " 123-2026 ") == "ted:123-2026"


def test_tender_uid_rejects_empty_id():
    with pytest.raises(ValueError):
        make_tender_uid("boamp", "  ")


def test_content_hash_ignores_key_order():
    a = {"b": 1, "a": {"y": 2, "x": 3}}
    b = {"a": {"x": 3, "y": 2}, "b": 1}
    assert compute_content_hash(a) == compute_content_hash(b)


def test_content_hash_detects_changes():
    assert compute_content_hash({"a": 1}) != compute_content_hash({"a": 2})


def test_event_roundtrip_through_kafka_bytes():
    event = make_event()
    restored = TenderEvent.model_validate_json(event.kafka_value())
    assert restored == event
    assert event.kafka_key() == b"boamp:TEST-0001"


def test_tampered_payload_is_rejected():
    data = make_event().model_dump()
    data["payload"] = {"modifie": True}
    with pytest.raises(ValidationError, match="content_hash"):
        TenderEvent.model_validate(data)


def test_inconsistent_uid_is_rejected():
    data = make_event().model_dump()
    data["tender_uid"] = "ted:TEST-0001"
    with pytest.raises(ValidationError, match="tender_uid"):
        TenderEvent.model_validate(data)


def test_naive_datetime_is_rejected():
    with pytest.raises(ValidationError, match="UTC"):
        make_event(collected_at=datetime(2026, 10, 22, 8, 0))


def test_unknown_fields_are_rejected():
    data = make_event().model_dump()
    data["extra_field"] = 1
    with pytest.raises(ValidationError):
        TenderEvent.model_validate(data)


def test_dead_letter_accepts_invalid_original():
    dlq = DeadLetterEvent(
        failed_at=datetime.now(UTC),
        error_type="ValidationError",
        error_message="content_hash ne correspond pas",
        origin_topic="tenders.raw.boamp",
        origin_partition=0,
        origin_offset=42,
        original_value="{not json",
    )
    assert dlq.origin_offset == 42


def test_expected_topics_are_declared():
    assert {
        "tenders.raw.boamp",
        "tenders.raw.ted",
        "tenders.normalized",
        "tenders.enriched",
        "tenders.dead-letter",
        "feedback.received",
        "company.profile.updated",
        "ranking.updated",
        "feedback.dead-letter",
    } == TOPIC_NAMES
