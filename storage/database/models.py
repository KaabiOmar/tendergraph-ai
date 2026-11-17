"""Modèle PostgreSQL du prototype (sous-ensemble de `docs/data/postgres-model.md`).

Deux familles de tables :
- **publiques** (`tenders`, `tender_versions`, `tender_chunks`) : avis officiels,
  partagés par toutes les organisations ;
- **privées** : chaque ligne porte `organization_id`, et les dépôts
  (`storage/repositories/`) filtrent toujours dessus.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    Boolean,
    Computed,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 384  # intfloat/multilingual-e5-small


class Base(DeclarativeBase):
    pass


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )


# --- Organisation et entreprise (privé) -------------------------------------------


class Organization(Timestamped, Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(200))


class Company(Timestamped, Base):
    __tablename__ = "companies"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(300))
    siren: Mapped[str | None] = mapped_column(String(9))
    description: Mapped[str | None] = mapped_column(Text)
    # D'où vient le profil (ex. « marchés publics remportés, avis BOAMP ») : affiché tel quel
    profile_source: Mapped[str] = mapped_column(Text)
    departments: Mapped[list[str]] = mapped_column(ARRAY(String(3)), default=list)


class CompanySkill(Timestamped, Base):
    __tablename__ = "company_skills"
    __table_args__ = (UniqueConstraint("company_id", "label"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(30))  # descriptor | cpv | declared
    source: Mapped[str] = mapped_column(Text)  # provenance vérifiable
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    validated: Mapped[bool] = mapped_column(Boolean, default=False)


class CompanyReference(Timestamped, Base):
    """Marché réellement remporté (référence vérifiable)."""

    __tablename__ = "company_references"
    __table_args__ = (UniqueConstraint("company_id", "source_notice_uid"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    buyer_name: Mapped[str | None] = mapped_column(Text)
    awarded_on: Mapped[date | None] = mapped_column(Date)
    departments: Mapped[list[str]] = mapped_column(ARRAY(String(3)), default=list)
    cpv_codes: Mapped[list[str]] = mapped_column(ARRAY(String(8)), default=list)
    descriptors: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    source_notice_uid: Mapped[str] = mapped_column(String(100))
    source_url: Mapped[str | None] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))


class CompanyPreference(Timestamped, Base):
    __tablename__ = "company_preferences"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), unique=True
    )
    departments: Mapped[list[str]] = mapped_column(ARRAY(String(3)), default=list)
    min_amount_eur: Mapped[float | None] = mapped_column(Float)
    max_amount_eur: Mapped[float | None] = mapped_column(Float)
    min_days_before_deadline: Mapped[int] = mapped_column(Integer, default=7)


# --- Marchés (public) ----------------------------------------------------------------


class Tender(Timestamped, Base):
    __tablename__ = "tenders"
    __table_args__ = (
        Index("ix_tenders_search", "search_tsv", postgresql_using="gin"),
        Index(
            "ix_tenders_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_tenders_open", "notice_type", "deadline_at"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    tender_uid: Mapped[str] = mapped_column(String(100), unique=True)
    source: Mapped[str] = mapped_column(String(10))
    source_id: Mapped[str] = mapped_column(String(80))
    current_version_hash: Mapped[str] = mapped_column(String(64))
    version_count: Mapped[int] = mapped_column(Integer, default=1)
    notice_type: Mapped[str | None] = mapped_column(String(40))
    notice_type_label: Mapped[str | None] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    buyer_name: Mapped[str | None] = mapped_column(Text)
    published_on: Mapped[date] = mapped_column(Date, index=True)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    departments: Mapped[list[str]] = mapped_column(ARRAY(String(3)), default=list)
    cpv_codes: Mapped[list[str]] = mapped_column(ARRAY(String(8)), default=list)
    descriptors: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    contract_types: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    procedure: Mapped[str | None] = mapped_column(Text)
    estimated_amount_eur: Mapped[float | None] = mapped_column(Float)
    linked_notices: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    official_url: Mapped[str | None] = mapped_column(Text)
    search_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('fr_unaccent', coalesce(title, '')), 'A') || "
            "setweight(to_tsvector('fr_unaccent', coalesce(description, '')), 'B')",
            persisted=True,
        ),
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(String(100))


class TenderVersion(Base):
    __tablename__ = "tender_versions"
    __table_args__ = (UniqueConstraint("tender_id", "version_hash"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    version_hash: Mapped[str] = mapped_column(String(64))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TenderChunk(Base):
    """Passage du texte réel d'un avis, avec son emplacement exact (citations)."""

    __tablename__ = "tender_chunks"
    __table_args__ = (
        UniqueConstraint("tender_id", "chunk_index"),
        Index(
            "ix_tender_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer)
    field: Mapped[str] = mapped_column(String(20))  # title | description
    char_start: Mapped[int] = mapped_column(Integer)
    char_end: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    version_hash: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))


# --- Matching (privé) --------------------------------------------------------------


class MatchRun(Base):
    __tablename__ = "match_runs"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE")
    )
    method: Mapped[str] = mapped_column(String(200))
    model_id: Mapped[str] = mapped_column(String(100))
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="running")
    candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Recommendation(Base):
    __tablename__ = "recommendations"
    __table_args__ = (UniqueConstraint("match_run_id", "tender_id"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    match_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("match_runs.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE")
    )
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE")
    )
    rank: Mapped[int] = mapped_column(Integer)
    score_skills: Mapped[float] = mapped_column(Float)
    score_geography: Mapped[float | None] = mapped_column(Float)
    score_deadline: Mapped[float | None] = mapped_column(Float)
    score_administrative: Mapped[float | None] = mapped_column(Float)
    score_overall: Mapped[float] = mapped_column(Float)
    explanation: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SavedOpportunity(Timestamped, Base):
    __tablename__ = "saved_opportunities"
    __table_args__ = (UniqueConstraint("organization_id", "tender_id"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(String(30), default="new")
    notes: Mapped[str | None] = mapped_column(Text)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    recommendation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recommendations.id", ondelete="CASCADE"), index=True
    )
    value: Mapped[str] = mapped_column(String(20))  # relevant | not_relevant
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
