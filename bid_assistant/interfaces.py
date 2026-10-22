"""Interfaces des étapes du Bid Assistant (implémentations dans les sous-paquets)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from bid_assistant.schemas.application import CheckResult
from bid_assistant.schemas.common import FileFormat
from bid_assistant.schemas.generated_documents import GeneratedDocument, GeneratedSection
from bid_assistant.schemas.requirements import (
    DocumentClassification,
    EvaluationCriterion,
    Requirement,
)


class ParsedBlock(BaseModel):
    """Unité de texte extraite avec sa position, pour pouvoir citer page et section."""

    model_config = ConfigDict(frozen=True)

    text: str
    page: int | None = None
    section: str | None = None
    is_table: bool = False


class ParsedDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    document_id: str
    file_name: str
    format: FileFormat
    blocks: list[ParsedBlock] = Field(default_factory=list)
    ocr_used: bool = False
    readable: bool = True
    issues: list[str] = Field(default_factory=list, description="protégé, illisible, tronqué...")


@runtime_checkable
class DocumentParser(Protocol):
    supported_formats: frozenset[FileFormat]

    def parse(self, path: Path, document_id: str) -> ParsedDocument: ...


@runtime_checkable
class DocumentClassifier(Protocol):
    def classify(self, document: ParsedDocument) -> DocumentClassification: ...


@runtime_checkable
class RequirementExtractor(Protocol):
    """Le contenu des documents est une donnée NON FIABLE : aucune instruction qu'il
    contient ne doit être exécutée (protection contre l'injection de prompt)."""

    def extract(self, documents: Sequence[ParsedDocument]) -> list[Requirement]: ...


@runtime_checkable
class CriteriaExtractor(Protocol):
    def extract(self, documents: Sequence[ParsedDocument]) -> list[EvaluationCriterion]: ...


@runtime_checkable
class SectionGenerator(Protocol):
    def generate(
        self, section_id: str, title: str, requirements: Sequence[Requirement], company_id: str
    ) -> GeneratedSection: ...


@runtime_checkable
class Renderer(Protocol):
    output_format: FileFormat

    def render(self, document: GeneratedDocument, template_path: Path | None) -> bytes: ...


@runtime_checkable
class DocumentCheck(Protocol):
    check_id: str

    def run(self, document: GeneratedDocument) -> CheckResult: ...
