"""Exigences extraites des documents de consultation.

Une extraction automatique n'est JAMAIS considérée comme fiable tant qu'elle
n'a pas été validée par un humain (`validated_by_human`).
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from bid_assistant.schemas.common import FileFormat, SourceReference


class RequirementCategory(StrEnum):
    ADMINISTRATIVE = "administrative"
    TECHNICAL = "technical"
    PRESENTATION = "presentation"
    FINANCIAL = "financial"


class ComplianceStatus(StrEnum):
    """Statuts de la matrice de conformité (cahier des charges §9.6)."""

    IDENTIFIED = "identified"
    INFORMATION_AVAILABLE = "information_available"
    TO_COMPLETE = "to_complete"
    MISSING_DOCUMENT = "missing_document"
    TO_VERIFY = "to_verify"
    PREPARED = "prepared"
    VALIDATED = "validated"


class ConsultationDocumentType(StrEnum):
    RC = "reglement_consultation"
    CCTP = "cctp"
    CCAP = "ccap"
    AE = "acte_engagement"
    BPU = "bpu"
    DPGF = "dpgf"
    DQE = "dqe"
    ANNEX = "annexe"
    RESPONSE_TEMPLATE = "modele_reponse"
    OTHER = "autre"


class DocumentClassification(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str
    document_type: ConsultationDocumentType
    confidence: float = Field(ge=0.0, le=1.0)
    method: str = Field(description="rules | ml | llm | human")


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement_id: str = Field(pattern=r"^REQ-\d{3,}$")
    category: RequirementCategory
    description: str = Field(min_length=1)
    mandatory: bool
    expected_document: str | None = None
    expected_format: FileFormat | None = None
    source: SourceReference
    status: ComplianceStatus = ComplianceStatus.IDENTIFIED
    confidence: float = Field(ge=0.0, le=1.0)
    extraction_method: str = Field(default="unknown", description="rules | nlp | llm | human")
    validated_by_human: bool = False

    @property
    def is_reliable(self) -> bool:
        return self.validated_by_human


class EvaluationCriterion(BaseModel):
    """Critère de jugement. `weight_percent` reste None si le document ne le donne pas :
    une pondération n'est jamais estimée ni inventée."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    weight_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    sub_criteria: list[EvaluationCriterion] = Field(default_factory=list)
    expected_elements: list[str] = Field(default_factory=list)
    source: SourceReference
