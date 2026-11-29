"""Schémas de réponse de l'API v1 (source des types TypeScript du frontend).

`frontend/src/lib/api/openapi.json` est généré depuis ces modèles
(`make api-schema`) ; un test vérifie qu'il est à jour.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ai.interfaces import MatchScore

PipelineStatus = Literal[
    "new", "to_analyze", "relevant", "preparing", "ready", "submitted", "won", "lost", "dismissed"
]
FeedbackValue = Literal["relevant", "not_relevant"]


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Problem(ApiModel):
    """RFC 9457 (`application/problem+json`)."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    request_id: str | None = None


# --- marchés ------------------------------------------------------------------------


class TenderSummary(ApiModel):
    id: uuid.UUID
    tender_uid: str
    title: str
    buyer_name: str | None
    published_on: date
    deadline_at: datetime | None
    departments: list[str]
    descriptors: list[str]
    cpv_codes: list[str]
    estimated_amount_eur: float | None
    notice_type_label: str | None
    procedure: str | None
    official_url: str | None


class TenderDetail(TenderSummary):
    description: str | None
    contract_types: list[str]
    version_count: int
    source: str


# --- explications --------------------------------------------------------------------


class ReferenceLink(ApiModel):
    id: str
    title: str
    buyer_name: str | None
    awarded_on: str | None
    source_url: str | None
    kind: Literal["reference", "declared_reference", "service", "declared_profile"] = Field(
        default="reference",
        description="Ancre du profil rapprochée : marché remporté (BOAMP), référence "
        "déclarée, prestation déclarée, ou domaines/compétences déclarés",
    )


class CitedPassage(ApiModel):
    text: str
    field: Literal["title", "description"]
    char_start: int = Field(description="Position dans le champ `field` de l'avis")
    char_end: int
    similarity: float
    reference: ReferenceLink


class CommonTerm(ApiModel):
    term: str
    char_start: int = Field(
        description=(
            'Position dans `title + "\\n" + (description or "")`, pas dans la description seule'
        )
    )
    char_end: int
    weight: float = Field(description="idf du terme parmi les candidats (rareté)")


class SharedSkill(ApiModel):
    label: str
    kind: str
    source: str


class VerifyItem(ApiModel):
    topic: str
    status: Literal["À vérifier", "Non renseigné"]
    detail: str


class Signals(ApiModel):
    bm25: float
    dense_cosine: float
    cpv_sector: float


class FeatureContribution(ApiModel):
    feature: str
    value: float = Field(description="Valeur de la caractéristique pour cet avis")
    contribution: float = Field(
        description="Modèle linéaire : coefficient x valeur standardisée (positif = rapproche)"
    )
    kind: Literal["linear", "importance"]


class ModelExplanation(ApiModel):
    version: str
    kind: str
    relevance: float = Field(
        ge=0,
        le=100,
        description="Indice de pertinence sur 100 ; ni probabilité de gain, ni éligibilité",
    )
    contributions: list[FeatureContribution]


class Explanation(ApiModel):
    method: str
    signals: Signals
    model: ModelExplanation | None = Field(
        default=None, description="Présent quand le classement vient du modèle entraîné"
    )
    passages: list[CitedPassage]
    common_terms: list[CommonTerm]
    shared_skills: list[SharedSkill]
    to_verify: list[VerifyItem]


# --- recommandations -------------------------------------------------------------------


class RecommendationItem(ApiModel):
    id: uuid.UUID
    rank: int
    score: MatchScore
    tender: TenderSummary
    passage_count: int
    saved: bool


class RecommendationDetail(RecommendationItem):
    tender: TenderDetail  # type: ignore[assignment]
    explanation: Explanation
    match_run_id: uuid.UUID
    feedback: FeedbackValue | None


class MatchRunInfo(ApiModel):
    id: uuid.UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    method: str
    model_id: str
    candidate_count: int
    started_at: datetime
    finished_at: datetime | None


class RecommendationPage(ApiModel):
    items: list[RecommendationItem]
    next_cursor: str | None
    run: MatchRunInfo | None


class MatchJob(ApiModel):
    job_id: uuid.UUID
    status: Literal["queued", "running", "succeeded", "failed"]


# --- entreprise ------------------------------------------------------------------------


class Skill(ApiModel):
    label: str
    kind: str
    source: str
    occurrences: int
    validated: bool


class CompanyReferenceOut(ApiModel):
    id: uuid.UUID
    title: str
    buyer_name: str | None
    awarded_on: date | None
    departments: list[str]
    source_url: str | None


class CompanyProfile(ApiModel):
    id: uuid.UUID
    name: str
    siren: str | None
    description: str | None
    profile_source: str
    departments: list[str]
    skills: list[Skill]
    references: list[CompanyReferenceOut]
    sectors: list[str] = Field(description="Domaines déclarés")
    services: list[str] = Field(description="Prestations déclarées")
    intervention_departments: list[str]
    nationwide: bool | None
    onboarding_completed: bool
    profile_version: int


# --- pipeline et retours --------------------------------------------------------------


class SaveRequest(BaseModel):
    status: PipelineStatus = "new"
    notes: str | None = Field(default=None, max_length=5000)


class OpportunityUpdate(BaseModel):
    status: PipelineStatus | None = None
    notes: str | None = Field(default=None, max_length=5000)


class Opportunity(ApiModel):
    id: uuid.UUID
    status: PipelineStatus
    notes: str | None
    created_at: datetime
    updated_at: datetime
    tender: TenderSummary


class OpportunityPage(ApiModel):
    items: list[Opportunity]
    next_cursor: str | None


class FeedbackRequest(BaseModel):
    recommendation_id: uuid.UUID
    value: FeedbackValue
    comment: str | None = Field(default=None, max_length=2000)


class FeedbackOut(ApiModel):
    id: uuid.UUID
    recommendation_id: uuid.UUID
    value: FeedbackValue
    created_at: datetime


# --- tableau de bord et santé -----------------------------------------------------------


class AmountSummary(ApiModel):
    total_eur: float
    with_amount: int
    without_amount: int


class DashboardOut(ApiModel):
    company_name: str
    open_calls: int
    new_last_7_days: int
    recommendations: int
    priority: int
    priority_threshold: float
    saved: int
    amounts_top: AmountSummary
    upcoming_deadlines: list[RecommendationItem]
    top: list[RecommendationItem]
    run: MatchRunInfo | None
    data_window: DataWindow


class DataWindow(ApiModel):
    first_published: date | None
    last_published: date | None
    last_collected_at: datetime | None
    tenders: int


class Health(ApiModel):
    status: Literal["ok", "degraded"]
    database: bool
    tenders: int | None


DashboardOut.model_rebuild()
