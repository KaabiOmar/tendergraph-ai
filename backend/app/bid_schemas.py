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
