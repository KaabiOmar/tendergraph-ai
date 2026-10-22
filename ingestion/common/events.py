"""Contrat des événements Kafka — source unique de vérité (v1).

Les JSON Schema de `streaming/kafka/schemas/` sont GÉNÉRÉS depuis ces modèles
(`uv run python scripts/export_schemas.py`) ; un test vérifie qu'ils sont à jour.

Règles :
- `tender_uid` = "{source}:{source_id}", stable, clé de partition Kafka ;
- `content_hash` = SHA-256 du payload sérialisé canoniquement : un avis
  recollecté sans changement a le même hash et sera ignoré en aval ;
- `payload` = réponse brute de l'API, jamais modifiée par le collecteur.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.0"

Source = Literal["boamp", "ted"]
TenderEventType = Literal["tender.published", "tender.updated"]


def make_tender_uid(source: Source, source_id: str) -> str:
    """Identifiant interne stable d'un avis."""
    source_id = source_id.strip()
    if not source_id:
        raise ValueError("source_id vide")
    return f"{source}:{source_id}"


def compute_content_hash(payload: dict[str, Any]) -> str:
    """Hash déterministe : indépendant de l'ordre des clés et des espaces."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class TenderEvent(BaseModel):
    """Message des topics `tenders.raw.*`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    event_id: UUID = Field(default_factory=uuid4)
    event_type: TenderEventType
    source: Source
    source_id: str = Field(min_length=1)
    tender_uid: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    collected_at: datetime
    collector_run_id: UUID
    official_url: str | None = None
    payload: dict[str, Any]

    @model_validator(mode="after")
    def _check_consistency(self) -> TenderEvent:
        if self.tender_uid != make_tender_uid(self.source, self.source_id):
            raise ValueError("tender_uid incohérent avec source/source_id")
        if self.content_hash != compute_content_hash(self.payload):
            raise ValueError("content_hash ne correspond pas au payload")
        if self.collected_at.tzinfo is None:
            raise ValueError("collected_at doit être horodaté en UTC (timezone-aware)")
        return self

    @classmethod
    def from_payload(
        cls,
        *,
        source: Source,
        source_id: str,
        payload: dict[str, Any],
        event_type: TenderEventType,
        collector_run_id: UUID,
        official_url: str | None = None,
        collected_at: datetime | None = None,
    ) -> TenderEvent:
        return cls(
            event_type=event_type,
            source=source,
            source_id=source_id.strip(),
            tender_uid=make_tender_uid(source, source_id),
            content_hash=compute_content_hash(payload),
            collected_at=collected_at or datetime.now(UTC),
            collector_run_id=collector_run_id,
            official_url=official_url,
            payload=payload,
        )

    def kafka_key(self) -> bytes:
        return self.tender_uid.encode("utf-8")

    def kafka_value(self) -> bytes:
        return self.model_dump_json().encode("utf-8")


class DeadLetterEvent(BaseModel):
    """Message du topic `tenders.dead-letter`. `original` est brut : il peut être invalide."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    event_id: UUID = Field(default_factory=uuid4)
    failed_at: datetime
    error_type: str = Field(min_length=1)
    error_message: str
    origin_topic: str = Field(min_length=1)
    origin_partition: int = Field(ge=0)
    origin_offset: int = Field(ge=0)
    original_key: str | None = None
    original_value: str
