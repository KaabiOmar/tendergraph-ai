"""Contrats de l'onboarding et du profil détaillé (§8.2.1, §11.1.1, §12.3.1).

Chaque étape du wizard a son propre schéma ; `PATCH /companies/{id}/onboarding`
reçoit `{step, data}` et remplace le contenu de cette étape (sauvegarde
automatique idempotente). Un champ inconnu reste `null` : jamais 0 ni "" par défaut.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

STEPS = (
    "identity",
    "domains",
    "services",
    "skills",
    "locations",
    "capacity",
    "preferences",
    "references",
    "documents",
    "review",
)
Step = Literal[
    "identity",
    "domains",
    "services",
    "skills",
    "locations",
    "capacity",
    "preferences",
    "references",
    "documents",
    "review",
]
SizeBand = Literal["micro", "pme", "eti", "ge"]
SkillLevel = Literal["notions", "confirmed", "expert"]
LocationKind = Literal["headquarters", "agency", "intervention_zone"]
ContractType = Literal["SERVICES", "TRAVAUX", "FOURNITURES"]
# Critères qui peuvent être déclarés stricts (excluent un avis) ; les exclusions
# explicites (secteurs, départements) sont toujours strictes.
StrictCriterion = Literal["intervention_zone", "max_amount", "min_amount", "contract_types"]
DocumentKind = Literal[
    "kbis",
    "attestation_fiscale",
    "attestation_sociale",
    "assurance",
    "certification",
    "cv",
    "presentation",
    "other",
]

DEPARTMENT_RE = re.compile(r"^(0[1-9]|[1-8]\d|9[0-5]|2A|2B|97[1-6])$")
ShortText = Annotated[str, Field(min_length=1, max_length=300)]
Tag = Annotated[str, Field(min_length=1, max_length=120)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _department(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip().upper()
    if len(value) == 1 and value.isdigit():
        value = value.zfill(2)
    if not DEPARTMENT_RE.match(value):
        raise ValueError(f"département invalide : {value}")
    return value


def _unique(values: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for v in values:
        seen.setdefault(v, None)
    return list(seen)


# --- étapes -----------------------------------------------------------------------------


class IdentityStep(Strict):
    name: ShortText
    siren: str | None = Field(default=None, pattern=r"^\d{9}$")
    siret: str | None = Field(default=None, pattern=r"^\d{14}$")
    legal_form: str | None = Field(default=None, max_length=10)
    naf_code: str | None = Field(default=None, max_length=10)
    size_band: SizeBand | None = None
    website: str | None = Field(default=None, max_length=300, pattern=r"^https?://\S+$")
    description: str | None = Field(default=None, max_length=4000)
    languages: list[Annotated[str, Field(pattern=r"^[a-z]{2}$")]] = Field(
        default_factory=list, max_length=20
    )

    @model_validator(mode="after")
    def siret_matches_siren(self) -> IdentityStep:
        if self.siren and self.siret and not self.siret.startswith(self.siren):
            raise ValueError("le SIRET doit commencer par le SIREN")
        return self


class DomainsStep(Strict):
    sectors: list[Tag] = Field(default_factory=list, max_length=30)
    sub_sectors: list[Tag] = Field(default_factory=list, max_length=50)
    contract_types: list[ContractType] = Field(default_factory=list)

    _dedupe = field_validator("sectors", "sub_sectors", "contract_types")(_unique)


class ServiceIn(Strict):
    name: ShortText
    description: str | None = Field(default=None, max_length=4000)
    deliverables: list[Tag] = Field(default_factory=list, max_length=30)
    technologies: list[Tag] = Field(default_factory=list, max_length=50)
    keywords: list[Tag] = Field(default_factory=list, max_length=50)


class ServicesStep(Strict):
    services: list[ServiceIn] = Field(default_factory=list, max_length=30)


class SkillIn(Strict):
    label: ShortText
    level: SkillLevel | None = None


class SkillsStep(Strict):
    declared: list[SkillIn] = Field(default_factory=list, max_length=100)
    # Compétences déduites automatiquement (marchés remportés) que l'entreprise confirme
    validated_ids: list[uuid.UUID] = Field(default_factory=list)


class LocationIn(Strict):
    kind: LocationKind
    label: str | None = Field(default=None, max_length=300)
    department: str | None = None
    postal_code: str | None = Field(default=None, pattern=r"^\d{5}$")
    city: str | None = Field(default=None, max_length=200)
    radius_km: int | None = Field(default=None, ge=1, le=1000)

    _dep = field_validator("department")(_department)

    @model_validator(mode="after")
    def zone_has_a_place(self) -> LocationIn:
        if self.kind == "intervention_zone" and not self.department:
            raise ValueError("une zone d'intervention indique un département")
        if self.kind != "intervention_zone" and self.radius_km is not None:
            raise ValueError("le rayon ne s'applique qu'aux zones d'intervention")
        return self


class LocationsStep(Strict):
    locations: list[LocationIn] = Field(default_factory=list, max_length=120)
    nationwide: bool | None = None
    remote_ok: bool | None = None
    travel_ok: bool | None = None

    @model_validator(mode="after")
    def one_headquarters(self) -> LocationsStep:
        if sum(1 for loc in self.locations if loc.kind == "headquarters") > 1:
            raise ValueError("un seul siège")
        return self


class CapacityStep(Strict):
    headcount: int | None = Field(default=None, ge=1, le=1_000_000)
    bid_capacity_per_month: int | None = Field(default=None, ge=0, le=1000)
    available_from: date | None = None
    technical_means: str | None = Field(default=None, max_length=4000)


class PreferencesStep(Strict):
    min_amount_eur: float | None = Field(default=None, ge=0)
    max_amount_eur: float | None = Field(default=None, gt=0)
    min_days_before_deadline: int = Field(default=7, ge=0, le=180)
    excluded_sectors: list[Tag] = Field(default_factory=list, max_length=50)
    excluded_departments: list[str] = Field(default_factory=list, max_length=120)
    constraints: str | None = Field(default=None, max_length=4000)
    strict_criteria: list[StrictCriterion] = Field(default_factory=list)

    @field_validator("excluded_departments")
    @classmethod
    def deps(cls, values: list[str]) -> list[str]:
        return _unique([d for d in (_department(v) for v in values) if d])

    @model_validator(mode="after")
    def coherent_budget(self) -> PreferencesStep:
        lo, hi = self.min_amount_eur, self.max_amount_eur
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("montant minimum supérieur au maximum")
        if "max_amount" in self.strict_criteria and hi is None:
            raise ValueError("critère strict « montant maximum » sans montant")
        if "min_amount" in self.strict_criteria and lo is None:
            raise ValueError("critère strict « montant minimum » sans montant")
        return self


class ReferenceIn(Strict):
    title: ShortText
    buyer_name: str | None = Field(default=None, max_length=300)
    awarded_on: date | None = None
    description: str | None = Field(default=None, max_length=4000)
    departments: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("departments")
    @classmethod
    def deps(cls, values: list[str]) -> list[str]:
        return _unique([d for d in (_department(v) for v in values) if d])


class ReferencesStep(Strict):
    """Références déclarées. Les références issues d'avis BOAMP s'importent à part."""

    declared: list[ReferenceIn] = Field(default_factory=list, max_length=100)


class EmptyStep(Strict):
    pass


class IdentityPatch(Strict):
    step: Literal["identity"]
    data: IdentityStep


class DomainsPatch(Strict):
    step: Literal["domains"]
    data: DomainsStep


class ServicesPatch(Strict):
    step: Literal["services"]
    data: ServicesStep


class SkillsPatch(Strict):
    step: Literal["skills"]
    data: SkillsStep


class LocationsPatch(Strict):
    step: Literal["locations"]
    data: LocationsStep


class CapacityPatch(Strict):
    step: Literal["capacity"]
    data: CapacityStep


class PreferencesPatch(Strict):
    step: Literal["preferences"]
    data: PreferencesStep


class ReferencesPatch(Strict):
    step: Literal["references"]
    data: ReferencesStep


class DocumentsPatch(Strict):
    step: Literal["documents"]
    data: EmptyStep = Field(default_factory=EmptyStep)


class ReviewPatch(Strict):
    step: Literal["review"]
    data: EmptyStep = Field(default_factory=EmptyStep)


OnboardingPatch = Annotated[
    IdentityPatch
    | DomainsPatch
    | ServicesPatch
    | SkillsPatch
    | LocationsPatch
    | CapacityPatch
    | PreferencesPatch
    | ReferencesPatch
    | DocumentsPatch
    | ReviewPatch,
    Field(discriminator="step"),
]


class OnboardingPatchBody(Strict):
    # Absent : simple navigation (seule l'étape courante change)
    patch: OnboardingPatch | None = None
    # Étape où reprendre le wizard ; par défaut l'étape enregistrée
    current_step: Step | None = None

    @model_validator(mode="after")
    def something_to_do(self) -> OnboardingPatchBody:
        if self.patch is None and self.current_step is None:
            raise ValueError("ni étape à enregistrer ni étape courante")
        return self


# --- lecture ----------------------------------------------------------------------------


class FieldProvenance(BaseModel):
    source: Literal["declared", "sirene", "boamp_award"]
    validated: bool
    updated_at: datetime


class ServiceOut(ServiceIn):
    model_config = ConfigDict(from_attributes=True, extra="ignore")
    id: uuid.UUID
    source: str
    validated: bool


class SkillOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    label: str
    kind: str
    level: str | None
    source: str
    occurrences: int
    validated: bool


class LocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    label: str | None
    department: str | None
    postal_code: str | None
    city: str | None
    radius_km: int | None
    source: str
    validated: bool


class ReferenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    buyer_name: str | None
    awarded_on: date | None
    description: str | None
    departments: list[str]
    origin: str
    validated: bool
    source_url: str | None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    title: str | None
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    expires_on: date | None
    confidentiality: str
    validated: bool
    created_at: datetime
    expired: bool = False


class SectionCompleteness(BaseModel):
    step: Step
    filled: int
    total: int
    required_missing: list[str]
    impact: str = Field(description="Effet de cette section sur les recommandations")


class Completeness(BaseModel):
    percent: int = Field(ge=0, le=100)
    can_complete: bool
    missing_for_completion: list[str]
    sections: list[SectionCompleteness]


class PreferencesOut(PreferencesStep):
    model_config = ConfigDict(from_attributes=True, extra="ignore")
    contract_types: list[str] = Field(default_factory=list)


class OnboardingState(BaseModel):
    company_id: uuid.UUID
    current_step: Step
    completed_at: datetime | None
    profile_version: int
    identity: IdentityStep
    provenance: dict[str, FieldProvenance]
    domains: DomainsStep
    services: list[ServiceOut]
    skills: list[SkillOut]
    locations: list[LocationOut]
    nationwide: bool | None
    remote_ok: bool | None
    travel_ok: bool | None
    capacity: CapacityStep
    preferences: PreferencesOut
    references: list[ReferenceOut]
    documents: list[DocumentOut]
    completeness: Completeness


class CompleteResult(BaseModel):
    profile_version: int
    new_version: bool
    match_job_id: uuid.UUID | None = Field(
        description="Exécution du matching lancée si une donnée utilisée par le moteur a changé"
    )


class ProfileVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    version: int
    reason: str
    created_at: datetime


# --- SIRENE et références BOAMP ---------------------------------------------------------


class SireneSuggestion(BaseModel):
    """Champs publics proposés au préremplissage ; jamais appliqués sans confirmation."""

    siren: str
    name: str | None
    siret: str | None
    legal_form: str | None
    naf_code: str | None
    naf_note: str = (
        "Le code NAF décrit l'activité déclarée à l'INSEE ; il ne prouve aucune compétence."
    )
    size_band: SizeBand | None
    headquarters_postal_code: str | None
    headquarters_city: str | None
    headquarters_department: str | None
    active: bool
    source_url: str


SireneField = Literal["name", "siret", "legal_form", "naf_code", "size_band", "headquarters"]


class SireneApply(Strict):
    siren: str = Field(pattern=r"^\d{9}$")
    fields: list[SireneField] = Field(min_length=1)


class SireneDifference(BaseModel):
    field: SireneField
    label: str
    profile: str | None = Field(description="Valeur actuelle du profil (None : non renseignée)")
    sirene: str


class SireneCheck(BaseModel):
    """Dernier contrôle du profil contre SIRENE ; les écarts sont proposés, jamais
    appliqués sans confirmation (`POST /companies/{id}/sirene/apply`)."""

    siren: str | None
    checked_at: datetime | None = Field(description="None : jamais contrôlé")
    active: bool | None = Field(description="False : entreprise cessée selon SIRENE")
    differences: list[SireneDifference]
    source_url: str | None


class AwardCandidate(BaseModel):
    """Avis d'attribution BOAMP où l'entreprise apparaît comme titulaire."""

    idweb: str
    title: str
    buyer_name: str | None
    awarded_on: date | None
    departments: list[str]
    official_url: str | None
    awardee_mentions: list[str]
    already_imported: bool


class AwardImport(Strict):
    # Nom recherché : chaque avis importé doit le citer parmi ses titulaires
    name: str = Field(min_length=3, max_length=200)
    idweb: list[Annotated[str, Field(pattern=r"^[0-9A-Za-z_-]{3,40}$")]] = Field(
        min_length=1, max_length=50
    )


class AwardImportResult(BaseModel):
    imported: int
    skipped: int
