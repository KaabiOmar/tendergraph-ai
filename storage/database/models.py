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
    CheckConstraint,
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
    text,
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
    """Entreprise suivie par une organisation.

    Les champs d'identité peuvent venir de SIRENE (`provenance[champ].source ==
    "sirene"`) ou être déclarés. Un champ inconnu reste NULL, jamais 0 ni "".
    `provenance` : champ -> {source, validated, updated_at}.
    """

    __tablename__ = "companies"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(300))
    siren: Mapped[str | None] = mapped_column(String(9))
    description: Mapped[str | None] = mapped_column(Text)
    # D'où vient le profil (ex. « marchés publics remportés, avis BOAMP ») : affiché tel quel
    profile_source: Mapped[str] = mapped_column(Text)
    departments: Mapped[list[str]] = mapped_column(ARRAY(String(3)), default=list)
    # --- identité (onboarding) ---
    siret: Mapped[str | None] = mapped_column(String(14))
    legal_form: Mapped[str | None] = mapped_column(String(10))  # code nature juridique INSEE
    naf_code: Mapped[str | None] = mapped_column(String(10))  # jamais une preuve de compétence
    size_band: Mapped[str | None] = mapped_column(String(20))  # micro | pme | eti | ge
    website: Mapped[str | None] = mapped_column(String(300))
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(5)), default=list)
    # --- domaines ---
    sectors: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)  # descripteurs BOAMP
    sub_sectors: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    # --- capacité ---
    headcount: Mapped[int | None] = mapped_column(Integer)
    bid_capacity_per_month: Mapped[int | None] = mapped_column(Integer)
    available_from: Mapped[date | None] = mapped_column(Date)
    technical_means: Mapped[str | None] = mapped_column(Text)
    # --- onboarding et versions ---
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # --- dernier contrôle SIRENE (statut administratif, valeurs publiques vues) ---
    sirene_active: Mapped[bool | None] = mapped_column(Boolean)
    sirene_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sirene_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    onboarding_step: Mapped[str] = mapped_column(String(30), default="identity")
    onboarding_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    profile_version: Mapped[int] = mapped_column(Integer, default=0)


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
    level: Mapped[str | None] = mapped_column(String(20))  # notions | confirmed | expert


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
    # Montant et type de marché de l'avis : caractéristiques du modèle de classement
    estimated_amount_eur: Mapped[float | None] = mapped_column(Float)
    contract_types: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    # boamp_award : avis d'attribution officiel ; declared : saisie de l'entreprise
    origin: Mapped[str] = mapped_column(String(20), default="boamp_award")
    validated: Mapped[bool] = mapped_column(Boolean, default=True)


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
    contract_types: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    excluded_sectors: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    excluded_departments: Mapped[list[str]] = mapped_column(ARRAY(String(3)), default=list)
    remote_ok: Mapped[bool | None] = mapped_column(Boolean)
    travel_ok: Mapped[bool | None] = mapped_column(Boolean)
    nationwide: Mapped[bool | None] = mapped_column(Boolean)  # « partout en France » déclaré
    constraints: Mapped[str | None] = mapped_column(Text)
    # Critères stricts (excluent un avis) ; les autres sont des préférences souples
    strict_criteria: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list)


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
    # Identifiant eForms, commun à BOAMP et TED pour un avis publié aux deux
    notice_identifier: Mapped[str | None] = mapped_column(String(64), index=True)
    # Avis TED déjà publié au BOAMP : écarté du matching au profit de l'avis BOAMP
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="SET NULL")
    )
    # Conditions de participation et critères d'attribution lus dans l'avis (NoticeTerms)
    terms: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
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
    profile_version: Mapped[int | None] = mapped_column(Integer)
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
    # Valeurs du modèle global au moment du matching ; `rank` et `score_*` ci-dessus
    # sont les valeurs courantes, recalculées par le modèle personnalisé après un retour
    initial_rank: Mapped[int | None] = mapped_column(Integer)
    initial_score_overall: Mapped[float | None] = mapped_column(Float)
    initial_score_skills: Mapped[float | None] = mapped_column(Float)
    # Caractéristiques vues par le modèle (RankingFeatures) : l'apprentissage
    # incrémental réutilise exactement ce vecteur
    features: Mapped[list[float] | None] = mapped_column(ARRAY(Float))
    personalized_version: Mapped[int | None] = mapped_column(Integer)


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


class FeedbackEvent(Base):
    """Retour d'un utilisateur sur une recommandation (FeedbackEvents).

    Le score initial, la note souhaitée, les motifs, les caractéristiques et les
    versions des modèles sont conservés tels qu'au moment du retour. `status` :
    received -> applied | ignored (note entre les seuils, ou doublon) | failed ;
    puis éventuellement undone."""

    __tablename__ = "feedback_events"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key"),
        Index("ix_feedback_events_company_created", "company_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE")
    )
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recommendations.id", ondelete="SET NULL"), index=True
    )
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    idempotency_key: Mapped[str] = mapped_column(String(100))
    label: Mapped[str | None] = mapped_column(String(20))  # relevant | not_relevant
    desired_score: Mapped[int | None] = mapped_column(Integer)  # 0-100
    training_label: Mapped[int | None] = mapped_column(Integer)  # 1, 0 ou NULL (incertain)
    reason_codes: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list)
    comment: Mapped[str | None] = mapped_column(Text)
    initial_score: Mapped[float] = mapped_column(Float)
    features: Mapped[list[float] | None] = mapped_column(ARRAY(Float))
    # Caractéristiques dont le poids a pu bouger (motifs x caractéristiques variables) :
    # figé à l'application pour que le rejeu (annulation) soit exactement reproductible
    learned_features: Mapped[list[str] | None] = mapped_column(ARRAY(String(40)))
    global_model_version: Mapped[str | None] = mapped_column(String(80))
    personalized_version_before: Mapped[int | None] = mapped_column(Integer)
    personalized_version_after: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="received")
    detail: Mapped[str | None] = mapped_column(Text)
    changes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[float | None] = mapped_column(Float)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PersonalizedModel(Base):
    """Poids du modèle personnalisé d'une entreprise (PersonalizedWeights).

    Copie du modèle global ajustée par `partial_fit` sur les seuls retours de
    l'entreprise ; `version` sert de verrou optimiste et de numéro de version."""

    __tablename__ = "personalized_models"
    __table_args__ = (UniqueConstraint("company_id"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE")
    )
    global_version: Mapped[str] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(Integer, default=0)
    coef: Mapped[list[float]] = mapped_column(ARRAY(Float))
    intercept: Mapped[float] = mapped_column(Float)
    t: Mapped[float] = mapped_column(Float)  # compteur du pas d'apprentissage SGD
    updates: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class OutboxEvent(Base):
    """Transactional outbox : écrit dans la même transaction que la donnée, publié
    ensuite dans Kafka par `streaming/kafka/outbox_relay.py` (au moins une fois ;
    les consommateurs dédoublonnent par `id` = event_id)."""

    __tablename__ = "outbox_events"
    __table_args__ = (Index("ix_outbox_pending", "published_at", "next_attempt_at"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    topic: Mapped[str] = mapped_column(String(100))
    key: Mapped[str] = mapped_column(String(200))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    dead_lettered: Mapped[bool] = mapped_column(Boolean, default=False)


# --- Comptes et sessions -------------------------------------------------------------


class User(Timestamped, Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(String(320), unique=True)  # minuscules
    password_hash: Mapped[str] = mapped_column(Text)  # Argon2id
    display_name: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class OrganizationMember(Timestamped, Base):
    __tablename__ = "organization_members"
    __table_args__ = (UniqueConstraint("organization_id", "user_id"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(20), default="owner")  # owner | admin | member


class UserSession(Base):
    """Session de connexion. Seul le hash SHA-256 du jeton est stocké."""

    __tablename__ = "user_sessions"
    id: Mapped[uuid.UUID] = _uuid_pk()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    organization_id: Mapped[uuid.UUID] = _org_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginAttempt(Base):
    """Tentatives de connexion échouées (limitation par adresse e-mail)."""

    __tablename__ = "login_attempts"
    __table_args__ = (Index("ix_login_attempts_email_at", "email", "attempted_at"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(String(320))
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str | None] = mapped_column(String(200))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- Profil détaillé (onboarding) -----------------------------------------------------


def _company_fk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )


class CompanyService(Timestamped, Base):
    """Prestation proposée. Sert de « requête » au matching comme une référence."""

    __tablename__ = "company_services"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = _company_fk()
    position: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    deliverables: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    technologies: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    keywords: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    source: Mapped[str] = mapped_column(String(30), default="declared")
    validated: Mapped[bool] = mapped_column(Boolean, default=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(String(100))


class CompanyLocation(Timestamped, Base):
    __tablename__ = "company_locations"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = _company_fk()
    kind: Mapped[str] = mapped_column(String(20))  # headquarters | agency | intervention_zone
    label: Mapped[str | None] = mapped_column(String(300))
    department: Mapped[str | None] = mapped_column(String(3))
    postal_code: Mapped[str | None] = mapped_column(String(5))
    city: Mapped[str | None] = mapped_column(String(200))
    radius_km: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(30), default="declared")
    validated: Mapped[bool] = mapped_column(Boolean, default=True)


class CompanyCertification(Timestamped, Base):
    __tablename__ = "company_certifications"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = _company_fk()
    name: Mapped[str] = mapped_column(String(300))
    issuer: Mapped[str | None] = mapped_column(String(300))
    obtained_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("company_documents.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(String(30), default="declared")
    validated: Mapped[bool] = mapped_column(Boolean, default=False)


class CompanyDocument(Timestamped, Base):
    """Document privé de l'entreprise. Le fichier est stocké hors base, sous un
    chemin propre à l'organisation ; jamais exposé publiquement."""

    __tablename__ = "company_documents"
    __table_args__ = (UniqueConstraint("company_id", "sha256"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = _company_fk()
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str | None] = mapped_column(String(300))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(Text)
    expires_on: Mapped[date | None] = mapped_column(Date)
    confidentiality: Mapped[str] = mapped_column(String(20), default="restricted")
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    validated: Mapped[bool] = mapped_column(Boolean, default=False)


class ProfileVersion(Base):
    """Instantané du profil à chaque validation (traçabilité des recommandations)."""

    __tablename__ = "profile_versions"
    __table_args__ = (UniqueConstraint("company_id", "version"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = _company_fk()
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    snapshot_hash: Mapped[str] = mapped_column(String(64))
    matching_relevant_hash: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(60))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- Modèles de classement ----------------------------------------------------------


class RankingModelVersion(Base):
    """Version d'un modèle de classement entraîné (fichiers dans `MODEL_STORE_URI`).

    Une seule version globale est active à la fois ; l'activation précédente
    reste disponible pour un retour arrière (`ai/ranking/registry.py`)."""

    __tablename__ = "ranking_model_versions"
    __table_args__ = (
        Index(
            "uq_ranking_model_active",
            "active",
            unique=True,
            postgresql_where=text("active"),
        ),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    version: Mapped[str] = mapped_column(String(80), unique=True)
    kind: Mapped[str] = mapped_column(String(30))
    path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    features_version: Mapped[str] = mapped_column(String(10))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    dataset: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    mlflow_run_id: Mapped[str | None] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Bid Assistant (privé) ---------------------------------------------------------


class Application(Timestamped, Base):
    """Dossier de candidature à un appel d'offres (workflow `bid_assistant.schemas`)."""

    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("organization_id", "tender_id"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    company_id: Mapped[uuid.UUID] = _company_fk()
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(String(30), default="created")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    analysis_method: Mapped[str | None] = mapped_column(String(40))


class ApplicationFile(Base):
    """Fichier du DCE importé (original immuable dans le stockage privé)."""

    __tablename__ = "application_files"
    __table_args__ = (UniqueConstraint("application_id", "sha256"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    archive_path: Mapped[str | None] = mapped_column(Text)  # chemin dans le ZIP d'origine
    format: Mapped[str] = mapped_column(String(10))
    content_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(Text)
    readable: Mapped[bool] = mapped_column(Boolean, default=True)
    issues: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    doc_type: Mapped[str] = mapped_column(String(30), default="autre")
    doc_type_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    doc_type_method: Mapped[str] = mapped_column(String(20), default="rules")
    blocks_count: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentBlock(Base):
    """Passage extrait d'un fichier du DCE, avec page et section (citations)."""

    __tablename__ = "document_blocks"
    __table_args__ = (UniqueConstraint("file_id", "position"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application_files.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(Text)
    is_table: Mapped[bool] = mapped_column(Boolean, default=False)
    text: Mapped[str] = mapped_column(Text)


class TenderRequirement(Timestamped, Base):
    """Exigence d'un dossier (TenderRequirements) : extraite (à valider) ou saisie.

    `kind` : piece | constraint | plan | criterion. Une extraction n'est fiable
    qu'après validation humaine (`validated`). Une nouvelle analyse ne remplace
    jamais une exigence validée ou modifiée à la main (`edited`)."""

    __tablename__ = "tender_requirements"
    __table_args__ = (UniqueConstraint("application_id", "code"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(20))  # REQ-001
    kind: Mapped[str] = mapped_column(String(20))
    category: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text)
    mandatory: Mapped[bool] = mapped_column(Boolean, default=True)
    expected_document: Mapped[str | None] = mapped_column(String(40))
    expected_format: Mapped[str | None] = mapped_column(String(10))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    source_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application_files.id", ondelete="SET NULL")
    )
    source_name: Mapped[str | None] = mapped_column(String(255))
    source_page: Mapped[int | None] = mapped_column(Integer)
    source_section: Mapped[str | None] = mapped_column(Text)
    excerpt: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    method: Mapped[str] = mapped_column(String(20), default="rules-v1")
    status: Mapped[str] = mapped_column(String(30), default="identified")
    validated: Mapped[bool] = mapped_column(Boolean, default=False)
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    rejected: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(Text)


class GeneratedDocument(Timestamped, Base):
    """Pièce produite pour un dossier (une par pièce attendue).

    `mode` : imposed_file (fichier de l'acheteur rempli) | imposed_plan | template.
    `sections` : parties rédigées (modes plan et trame) ; `mapping` : zones du
    fichier imposé et leur valeur, avec la source (TemplateFields/TemplateMappings) ;
    `fidelity` : contrôles de fidélité à l'original. Toute modification après
    validation remet la pièce en brouillon."""

    __tablename__ = "generated_documents"
    __table_args__ = (UniqueConstraint("application_id", "piece"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    piece: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(255))
    mode: Mapped[str] = mapped_column(String(20))
    template_ref: Mapped[str | None] = mapped_column(String(120))
    source_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application_files.id", ondelete="SET NULL")
    )
    format: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | validated
    current_version: Mapped[int] = mapped_column(Integer, default=0)
    sections: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    mapping: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    fidelity: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    page_count: Mapped[int | None] = mapped_column(Integer)
    storage_key: Mapped[str | None] = mapped_column(Text)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class DocumentVersion(Base):
    """Historique immuable des versions d'une pièce produite (DocumentVersions)."""

    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "version"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("generated_documents.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    origin: Mapped[str] = mapped_column(String(20))  # generated | regenerated | human_edit | filled
    sections: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    mapping: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    storage_key: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApplicationExport(Base):
    """Archive exportée : dossier de dépôt (pièces à transmettre) ou dossier interne."""

    __tablename__ = "application_exports"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))  # submission | internal
    draft: Mapped[bool] = mapped_column(Boolean, default=False)
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    manifest: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    checks: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- Annotation (évaluation humaine du classement, protocole d'évaluation point 4) ---


class AnnotationCampaign(Base):
    """Campagne d'annotation : un jeu d'avis à juger, propre à une organisation."""

    __tablename__ = "annotation_campaigns"
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(200))
    # Paramètres de construction (méthodes, profondeur, graine, modèle) : reproductible
    protocol: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnnotationItem(Base):
    """Un avis à juger pour une entreprise ; méthode et issue réelle cachées aux annotateurs."""

    __tablename__ = "annotation_items"
    __table_args__ = (UniqueConstraint("campaign_id", "company_ref", "tender_uid"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("annotation_campaigns.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)  # ordre de présentation
    company_ref: Mapped[str] = mapped_column(String(32))  # identifiant haché, jamais un nom
    company_label: Mapped[str] = mapped_column(String(50))
    profile: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    tender_uid: Mapped[str] = mapped_column(String(100))
    notice: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    ranks: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)  # méthode -> rang
    won: Mapped[bool] = mapped_column(Boolean, default=False)


class AnnotationJudgment(Timestamped, Base):
    """Note d'un annotateur : 0 hors sujet, 1 adjacent, 2 pertinent, 3 cœur de métier."""

    __tablename__ = "annotation_judgments"
    __table_args__ = (
        UniqueConstraint("item_id", "user_id"),
        CheckConstraint("grade BETWEEN 0 AND 3", name="ck_annotation_grade"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("annotation_items.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    grade: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(Text)


class AnnotationLlmJudgment(Base):
    """Note donnée par un modèle de langue (« LLM juge »), gardée À PART des notes
    humaines : les mesures humaines n'en dépendent jamais."""

    __tablename__ = "annotation_llm_judgments"
    __table_args__ = (
        UniqueConstraint("item_id", "model", "rubric_version"),
        CheckConstraint("grade BETWEEN 0 AND 3", name="ck_annotation_llm_grade"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    organization_id: Mapped[uuid.UUID] = _org_fk()
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("annotation_items.id", ondelete="CASCADE"), index=True
    )
    model: Mapped[str] = mapped_column(String(100))
    rubric_version: Mapped[str] = mapped_column(String(40))
    grade: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
