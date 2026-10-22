"""Workflow d'un dossier de candidature et résultats des contrôles.

Les transitions autorisées sont explicites : l'API refuse toute transition
absente de `ALLOWED_TRANSITIONS` (pas d'état incohérent possible).
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ApplicationStatus(StrEnum):
    CREATED = "created"
    DOCUMENTS_IMPORTED = "documents_imported"
    ANALYZING = "analyzing"
    REQUIREMENTS_EXTRACTED = "requirements_extracted"
    MISSING_INFORMATION = "missing_information"
    READY_FOR_GENERATION = "ready_for_generation"
    GENERATING = "generating"
    DRAFT_GENERATED = "draft_generated"
    IN_REVIEW = "in_review"
    CHECKED = "checked"
    VALIDATED = "validated"
    EXPORTED = "exported"


S = ApplicationStatus

ALLOWED_TRANSITIONS: dict[ApplicationStatus, frozenset[ApplicationStatus]] = {
    S.CREATED: frozenset({S.DOCUMENTS_IMPORTED}),
    S.DOCUMENTS_IMPORTED: frozenset({S.ANALYZING}),
    # Échec d'analyse : retour à l'état précédent, le job garde la trace de l'erreur
    S.ANALYZING: frozenset({S.REQUIREMENTS_EXTRACTED, S.DOCUMENTS_IMPORTED}),
    S.REQUIREMENTS_EXTRACTED: frozenset(
        {S.MISSING_INFORMATION, S.READY_FOR_GENERATION, S.DOCUMENTS_IMPORTED}
    ),
    S.MISSING_INFORMATION: frozenset({S.READY_FOR_GENERATION, S.DOCUMENTS_IMPORTED}),
    S.READY_FOR_GENERATION: frozenset({S.GENERATING, S.MISSING_INFORMATION}),
    S.GENERATING: frozenset({S.DRAFT_GENERATED, S.READY_FOR_GENERATION}),
    S.DRAFT_GENERATED: frozenset({S.IN_REVIEW, S.GENERATING}),
    # Regénération ciblée possible pendant la revue
    S.IN_REVIEW: frozenset({S.CHECKED, S.GENERATING, S.MISSING_INFORMATION}),
    S.CHECKED: frozenset({S.VALIDATED, S.IN_REVIEW}),
    # Toute modification après validation impose une nouvelle revue
    S.VALIDATED: frozenset({S.EXPORTED, S.IN_REVIEW}),
    S.EXPORTED: frozenset({S.IN_REVIEW}),
}


class InvalidTransitionError(ValueError):
    pass


def can_transition(current: ApplicationStatus, target: ApplicationStatus) -> bool:
    return target in ALLOWED_TRANSITIONS[current]


def ensure_transition(current: ApplicationStatus, target: ApplicationStatus) -> None:
    if not can_transition(current, target):
        raise InvalidTransitionError(f"Transition interdite : {current} -> {target}")


class JobStatus(StrEnum):
    """État d'un traitement long (analyse, génération, export), distinct du dossier."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CheckOutcome(StrEnum):
    """Le système distingue explicitement ce qu'il n'a PAS pu vérifier."""

    PASSED = "passed"
    FAILED = "failed"
    NOT_AUTOMATABLE = "not_automatable"
    NEEDS_HUMAN_REVIEW = "needs_human_review"


class CheckResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    check_id: str
    description: str
    outcome: CheckOutcome
    requirement_id: str | None = None
    details: str | None = None


class ExportReadiness(BaseModel):
    """Synthèse avant export. Ne contient volontairement aucun booléen « conforme »."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    results: list[CheckResult] = Field(default_factory=list)

    def count(self, outcome: CheckOutcome) -> int:
        return sum(1 for r in self.results if r.outcome is outcome)

    @property
    def blocking_failures(self) -> int:
        return self.count(CheckOutcome.FAILED)

    @property
    def pending_human_checks(self) -> int:
        return self.count(CheckOutcome.NEEDS_HUMAN_REVIEW) + self.count(
            CheckOutcome.NOT_AUTOMATABLE
        )
