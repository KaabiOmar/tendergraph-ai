"""Types partagés par les schémas du Bid Assistant."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class FileFormat(StrEnum):
    DOCX = "DOCX"
    DOC = "DOC"  # Word 97-2003 : converti en DOCX par LibreOffice pour être lu ou rempli
    PDF = "PDF"
    XLSX = "XLSX"
    ZIP = "ZIP"
    TXT = "TXT"
    OTHER = "OTHER"


class SourceReference(BaseModel):
    """Lien vers le passage d'un document qui justifie une information.

    Toute exigence extraite et toute section générée en dépend : c'est ce qui
    rend une affirmation vérifiable par l'utilisateur.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str = Field(min_length=1, description="Identifiant interne du document stocké")
    document_name: str = Field(min_length=1, description="Nom de fichier d'origine, ex. RC.pdf")
    page: int | None = Field(default=None, ge=1)
    section: str | None = None
    excerpt: str | None = Field(default=None, max_length=2000)
