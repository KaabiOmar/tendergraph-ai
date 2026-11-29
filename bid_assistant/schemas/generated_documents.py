"""Documents et sections générés, avec provenance et protection des corrections humaines."""

from __future__ import annotations

from enum import IntEnum, StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bid_assistant.schemas.common import FileFormat, SourceReference


class TemplateKind(IntEnum):
    """Priorité des modèles : valeur la plus BASSE = prioritaire (cahier des charges §9.12)."""

    OFFICIAL_MANDATORY = 1  # formulaire officiel dans la version applicable
    BUYER_PROVIDED = 2  # modèle fourni dans le DCE
    COMPANY_CUSTOM = 3  # modèle de l'entreprise
    GENERIC = 4  # modèle générique TenderGraph AI


def select_template(available: list[TemplateKind]) -> TemplateKind:
    if not available:
        raise ValueError("Aucun modèle disponible")
    return min(available)


class SectionOrigin(StrEnum):
    GENERATED = "generated"
    HUMAN_EDITED = "human_edited"
    HUMAN_VALIDATED = "human_validated"


class GeneratedSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: str
    title: str
    content: str = ""
    origin: SectionOrigin = SectionOrigin.GENERATED
    version: int = Field(default=1, ge=1)
    sources: list[SourceReference] = Field(default_factory=list)
    missing_fields: list[str] = Field(
        default_factory=list,
        description="Informations absentes : champs à compléter au lieu d'être inventés",
    )
    requirement_ids: list[str] = Field(default_factory=list)
    prompt_id: str | None = None
    model_id: str | None = None

    @model_validator(mode="after")
    def _generated_content_must_be_sourced(self) -> GeneratedSection:
        # Les champs « À COMPLÉTER » ne sont pas des affirmations : ils n'ont pas besoin de source
        asserted = [
            line
            for line in self.content.splitlines()
            if line.strip() and not line.strip().startswith("[À COMPLÉTER")
        ]
        if self.origin is SectionOrigin.GENERATED and asserted and not self.sources:
            raise ValueError(
                "Une section générée non vide doit citer au moins une source ; "
                "sinon la laisser vide et déclarer missing_fields."
            )
        return self


def can_regenerate(section: GeneratedSection, *, user_confirmed: bool = False) -> bool:
    """Une regénération n'écrase jamais une correction humaine sans confirmation explicite."""
    return section.origin is SectionOrigin.GENERATED or user_confirmed


class DocumentRole(StrEnum):
    SUBMISSION = "submission"  # pièce du dossier de dépôt
    INTERNAL = "internal"  # dossier interne : checklist, sources, historique


class GeneratedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    application_id: str
    name: str
    format: FileFormat
    role: DocumentRole
    template_kind: TemplateKind
    version: int = Field(default=1, ge=1)
    sections: list[GeneratedSection] = Field(default_factory=list)
    storage_key: str | None = None

    @property
    def missing_fields(self) -> list[str]:
        return [f for s in self.sections for f in s.missing_fields]
