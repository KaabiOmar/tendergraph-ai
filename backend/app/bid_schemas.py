"""Contrats d'API du Bid Assistant, partie analyse (§12.4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas import TenderSummary

DocType = Literal[
    "reglement_consultation",
    "cctp",
    "ccap",
    "acte_engagement",
    "bpu",
    "dpgf",
    "dqe",
    "annexe",
    "modele_reponse",
    "autre",
]
ComplianceStatus = Literal[
    "identified",
    "information_available",
    "to_complete",
    "missing_document",
    "to_verify",
    "prepared",
    "validated",
]
RequirementKind = Literal["piece", "constraint", "plan", "criterion"]
Category = Literal["administrative", "technical", "financial", "presentation", "evaluation"]


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tender_id: uuid.UUID


class ApplicationOut(BaseModel):
    id: uuid.UUID
    status: str
    tender: TenderSummary
    files: int
    requirements: int
    validated: int
    analyzed_at: datetime | None
    analysis_method: str | None
    created_at: datetime
    updated_at: datetime


class ApplicationPage(BaseModel):
    items: list[ApplicationOut]


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    filename: str
    archive_path: str | None
    format: str
    size_bytes: int
    sha256: str
    readable: bool
    issues: list[str]
    doc_type: DocType
    doc_type_confidence: float
    doc_type_method: str
    blocks_count: int
    created_at: datetime


class ImportOut(BaseModel):
    files: list[FileOut]
    duplicates: list[str]
    skipped: list[str]


class FilePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_type: DocType


class AnalyzeOut(BaseModel):
    extracted: int
    kept: int = Field(
        description="Exigences validées, modifiées ou saisies, conservées telles quelles"
    )
    status: str


class RequirementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    code: str
    kind: RequirementKind
    category: Category
    description: str
    mandatory: bool
    expected_document: str | None
    expected_format: str | None
    data: dict[str, Any]
    source_file_id: uuid.UUID | None
    source_name: str | None
    source_page: int | None
    source_section: str | None
    excerpt: str | None
    confidence: float
    method: str
    status: ComplianceStatus
    validated: bool
    edited: bool
    rejected: bool
    notes: str | None


class RequirementPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    mandatory: bool | None = None
    status: ComplianceStatus | None = None
    validated: bool | None = None
    rejected: bool | None = None
    notes: str | None = Field(default=None, max_length=4000)


class RequirementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: RequirementKind = "piece"
    category: Category
    description: str = Field(min_length=1, max_length=2000)
    mandatory: bool = True
    expected_document: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=4000)


class MatrixRowOut(BaseModel):
    requirement: RequirementOut
    status: ComplianceStatus
    suggested_status: ComplianceStatus
    evidence: str


class MatrixOut(BaseModel):
    rows: list[MatrixRowOut]
    summary: dict[str, int] = Field(description="Nombre d'exigences par statut")
    blocking: int = Field(description="Exigences obligatoires sans information disponible")


# --- production des pièces (§12.3.1, §12.4) ------------------------------------------

Mode = Literal["imposed_file", "imposed_plan", "template", "blocked"]


class TemplateInfo(BaseModel):
    code: str
    version: str
    title: str
    description: str
    sections: list[str]


class PieceOut(BaseModel):
    piece: str
    label: str
    mode: Mode
    reason: str
    obligation: str | None
    file_id: str | None
    file_name: str | None
    plan: list[dict[str, Any]]
    template_code: str | None
    max_pages: int | None
    document_id: uuid.UUID | None
    document_status: str | None
    document_version: int | None


class TemplatesOut(BaseModel):
    pieces: list[PieceOut]
    library: list[TemplateInfo] = Field(description="Trames TenderGraph (mode 3)")


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    piece: str = Field(max_length=40)
    template_code: str | None = Field(default=None, max_length=80)
    overwrite_human: bool = Field(
        default=False, description="Remplacer aussi les sections corrigées à la main"
    )


class SectionOut(BaseModel):
    id: str
    number: str | None = None
    title: str
    content: str
    origin: str
    sources: list[dict[str, Any]] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


class FidelityCheckOut(BaseModel):
    id: str
    label: str
    outcome: Literal["passed", "failed", "not_verifiable", "needs_human"]
    detail: str = ""


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    version: int
    origin: str
    note: str | None
    sha256: str
    size_bytes: int
    created_at: datetime


class GeneratedOut(BaseModel):
    id: uuid.UUID
    piece: str
    name: str
    mode: str
    template_ref: str | None
    format: str
    status: Literal["draft", "validated"]
    current_version: int
    page_count: int | None
    sections: list[SectionOut]
    mapping: list[dict[str, Any]] = Field(
        description="Zones du fichier imposé : valeur, source, statut"
    )
    fidelity: list[FidelityCheckOut]
    remaining: int = Field(description="Champs « À COMPLÉTER » ou prix restants")
    versions: list[VersionOut]
    validated_at: datetime | None


class SectionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    content: str = Field(max_length=50_000)


class GeneratedPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sections: list[SectionPatch] | None = None
    values: dict[str, str | float | None] | None = Field(
        default=None, description="Zone -> valeur saisie (null : effacer) ; prix en euros HT"
    )
    status: Literal["validated", "draft"] | None = None


class CheckOut(BaseModel):
    id: str
    label: str
    outcome: Literal["passed", "failed", "not_verifiable", "needs_human"]
    detail: str
    blocking: bool
    requirement: str | None


class ChecksOut(BaseModel):
    checks: list[CheckOut]
    summary: dict[str, int]
    ready: bool = Field(description="Aucun contrôle bloquant (jamais une garantie de conformité)")


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["submission", "internal"]
    draft: bool = False


class ExportOut(BaseModel):
    id: uuid.UUID
    kind: str
    draft: bool
    filename: str
    size_bytes: int
    sha256: str
    manifest: list[dict[str, Any]]
    checks: dict[str, Any]
    created_at: datetime
    download_url: str = Field(description="Lien valable 15 minutes, pour l'utilisateur connecté")
