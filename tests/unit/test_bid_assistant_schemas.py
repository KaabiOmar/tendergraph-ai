"""Fixtures SYNTHÉTIQUES : elles testent les règles du contrat, pas un marché réel."""

import itertools

import pytest
from pydantic import ValidationError

from bid_assistant.schemas.application import (
    ALLOWED_TRANSITIONS,
    ApplicationStatus,
    CheckOutcome,
    CheckResult,
    ExportReadiness,
    InvalidTransitionError,
    can_transition,
    ensure_transition,
)
from bid_assistant.schemas.common import SourceReference
from bid_assistant.schemas.generated_documents import (
    GeneratedSection,
    SectionOrigin,
    TemplateKind,
    can_regenerate,
    select_template,
)
from bid_assistant.schemas.requirements import (
    ComplianceStatus,
    EvaluationCriterion,
    Requirement,
    RequirementCategory,
)

SRC = SourceReference(document_id="doc-synthetic", document_name="RC_synthetique.pdf", page=12)


def make_requirement(**overrides):
    data = {
        "requirement_id": "REQ-001",
        "category": RequirementCategory.TECHNICAL,
        "description": "Présenter la méthodologie du projet",
        "mandatory": True,
        "expected_document": "memoire_technique",
        "expected_format": "DOCX",
        "source": SRC,
        "confidence": 0.92,
    }
    data.update(overrides)
    return Requirement(**data)


# --- Exigences -------------------------------------------------------------


def test_requirement_defaults_are_conservative():
    req = make_requirement()
    assert req.status is ComplianceStatus.IDENTIFIED
    assert req.is_reliable is False  # jamais fiable sans validation humaine


@pytest.mark.parametrize("bad", [{"confidence": 1.5}, {"requirement_id": "R1"}, {"source": None}])
def test_requirement_rejects_invalid_values(bad):
    with pytest.raises(ValidationError):
        make_requirement(**bad)


def test_criterion_weight_absent_stays_none():
    assert EvaluationCriterion(name="Valeur technique", source=SRC).weight_percent is None


def test_criterion_weight_bounded():
    with pytest.raises(ValidationError):
        EvaluationCriterion(name="Prix", weight_percent=120, source=SRC)


# --- Workflow ----------------------------------------------------------------


def test_every_status_has_transition_rules():
    assert set(ALLOWED_TRANSITIONS) == set(ApplicationStatus)


def test_happy_path_is_allowed():
    path = [
        "created",
        "documents_imported",
        "analyzing",
        "requirements_extracted",
        "ready_for_generation",
        "generating",
        "draft_generated",
        "in_review",
        "checked",
        "validated",
        "exported",
    ]
    for current, target in itertools.pairwise(path):
        ensure_transition(ApplicationStatus(current), ApplicationStatus(target))


def test_cannot_export_without_validation():
    assert not can_transition(ApplicationStatus.DRAFT_GENERATED, ApplicationStatus.EXPORTED)
    with pytest.raises(InvalidTransitionError):
        ensure_transition(ApplicationStatus.CHECKED, ApplicationStatus.EXPORTED)


def test_failed_generation_can_be_retried():
    assert can_transition(ApplicationStatus.GENERATING, ApplicationStatus.READY_FOR_GENERATION)


# --- Sections générées -------------------------------------------------------


def test_generated_content_without_source_is_rejected():
    with pytest.raises(ValidationError, match="source"):
        GeneratedSection(section_id="s1", title="Méthodologie", content="Texte non sourcé")


def test_missing_information_becomes_fields_not_text():
    section = GeneratedSection(
        section_id="s1", title="Références", missing_fields=["références clients validées"]
    )
    assert section.content == ""
    assert section.missing_fields


def test_human_edits_are_protected_from_regeneration():
    edited = GeneratedSection(
        section_id="s1", title="Méthodologie", content="Corrigé", origin=SectionOrigin.HUMAN_EDITED
    )
    assert can_regenerate(edited) is False
    assert can_regenerate(edited, user_confirmed=True) is True


def test_official_template_has_priority():
    assert (
        select_template([TemplateKind.GENERIC, TemplateKind.OFFICIAL_MANDATORY])
        is TemplateKind.OFFICIAL_MANDATORY
    )


# --- Contrôles -----------------------------------------------------------------


def test_export_readiness_counts_unverifiable_checks():
    readiness = ExportReadiness(
        results=[
            CheckResult(check_id="c1", description="format", outcome=CheckOutcome.PASSED),
            CheckResult(
                check_id="c2", description="signature", outcome=CheckOutcome.NOT_AUTOMATABLE
            ),
            CheckResult(check_id="c3", description="pages", outcome=CheckOutcome.FAILED),
        ]
    )
    assert readiness.blocking_failures == 1
    assert readiness.pending_human_checks == 1
    assert not hasattr(readiness, "is_compliant")
