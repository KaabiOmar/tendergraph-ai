"""Dépôt du profil détaillé : toutes les lectures et écritures filtrent par organisation.

Les étapes du wizard remplacent leur contenu en entier (idempotent) ; les
données d'une autre provenance (compétences déduites de marchés remportés,
références BOAMP) ne sont jamais écrasées par une étape déclarative.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from storage.database.models import (
    Company,
    CompanyCertification,
    CompanyDocument,
    CompanyLocation,
    CompanyPreference,
    CompanyReference,
    CompanyService,
    CompanySkill,
    ProfileVersion,
)

DECLARED_SOURCE = "Déclaré par l'entreprise (onboarding)"
IDENTITY_FIELDS = (
    "name",
    "siren",
    "siret",
    "legal_form",
    "naf_code",
    "size_band",
    "website",
    "description",
    "languages",
)
CAPACITY_FIELDS = ("headcount", "bid_capacity_per_month", "available_from", "technical_means")


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date | datetime) else value


class ProfileRepository:
    def __init__(self, session: Session, organization_id: uuid.UUID) -> None:
        self.session = session
        self.organization_id = organization_id

    # --- lecture -------------------------------------------------------------------------

    def company(self, company_id: uuid.UUID, *, lock: bool = False) -> Company | None:
        stmt = select(Company).where(
            Company.id == company_id, Company.organization_id == self.organization_id
        )
        return self.session.scalar(stmt.with_for_update() if lock else stmt)

    def first_company(self) -> Company | None:
        return self.session.scalar(
            select(Company)
            .where(Company.organization_id == self.organization_id)
            .order_by(Company.created_at)
        )

    def _rows(self, model, company_id: uuid.UUID, *order) -> list:
        return list(
            self.session.scalars(
                select(model)
                .where(
                    model.company_id == company_id, model.organization_id == self.organization_id
                )
                .order_by(*order)
            )
        )

    def services(self, company_id: uuid.UUID) -> list[CompanyService]:
        return self._rows(CompanyService, company_id, CompanyService.position)

    def skills(self, company_id: uuid.UUID) -> list[CompanySkill]:
        return self._rows(
            CompanySkill, company_id, CompanySkill.kind, CompanySkill.occurrences.desc()
        )

    def locations(self, company_id: uuid.UUID) -> list[CompanyLocation]:
        return self._rows(CompanyLocation, company_id, CompanyLocation.kind, CompanyLocation.label)

    def references(self, company_id: uuid.UUID) -> list[CompanyReference]:
        return self._rows(
            CompanyReference, company_id, CompanyReference.awarded_on.desc().nulls_last()
        )

    def documents(self, company_id: uuid.UUID) -> list[CompanyDocument]:
        return self._rows(CompanyDocument, company_id, CompanyDocument.created_at)

    def document(self, company_id: uuid.UUID, document_id: uuid.UUID) -> CompanyDocument | None:
        return self.session.scalar(
            select(CompanyDocument).where(
                CompanyDocument.id == document_id,
                CompanyDocument.company_id == company_id,
                CompanyDocument.organization_id == self.organization_id,
            )
        )

    def certifications(self, company_id: uuid.UUID) -> list[CompanyCertification]:
        return self._rows(CompanyCertification, company_id, CompanyCertification.name)

    def preferences(self, company_id: uuid.UUID) -> CompanyPreference:
        query = select(CompanyPreference).where(
            CompanyPreference.company_id == company_id,
            CompanyPreference.organization_id == self.organization_id,
        )
        pref = self.session.scalar(query)
        if pref is None:
            # Création idempotente : deux requêtes simultanées (pages chargées en
            # parallèle) ne doivent pas échouer sur l'unicité de company_id
            self.session.execute(
                pg_insert(CompanyPreference)
                .values(
                    id=uuid.uuid4(),
                    organization_id=self.organization_id,
                    company_id=company_id,
                    departments=[],
                    min_days_before_deadline=7,
                    contract_types=[],
                    excluded_sectors=[],
                    excluded_departments=[],
                    strict_criteria=[],
                )
                .on_conflict_do_nothing(index_elements=["company_id"])
            )
            pref = self.session.scalar(query)
        return pref

    def versions(self, company_id: uuid.UUID) -> list[ProfileVersion]:
        return self._rows(ProfileVersion, company_id, ProfileVersion.version.desc())

    def latest_version(self, company_id: uuid.UUID) -> ProfileVersion | None:
        versions = self.versions(company_id)
        return versions[0] if versions else None

    def snapshot(self, company: Company) -> dict[str, Any]:
        """Profil complet, sérialisable en JSON (versionné tel quel)."""
        pref = self.preferences(company.id)
        return {
            "identity": {f: _iso(getattr(company, f)) for f in IDENTITY_FIELDS},
            "domains": {
                "sectors": list(company.sectors or []),
                "sub_sectors": list(company.sub_sectors or []),
                "contract_types": list(pref.contract_types or []),
            },
            "services": [
                {
                    "id": str(s.id),
                    "name": s.name,
                    "description": s.description,
                    "deliverables": list(s.deliverables or []),
                    "technologies": list(s.technologies or []),
                    "keywords": list(s.keywords or []),
                    "source": s.source,
                    "validated": s.validated,
                }
                for s in self.services(company.id)
            ],
            "skills": [
                {
                    "id": str(k.id),
                    "label": k.label,
                    "kind": k.kind,
                    "level": k.level,
                    "source": k.source,
                    "occurrences": k.occurrences,
                    "validated": k.validated,
                }
                for k in self.skills(company.id)
            ],
            "locations": [
                {
                    "id": str(loc.id),
                    "kind": loc.kind,
                    "label": loc.label,
                    "department": loc.department,
                    "postal_code": loc.postal_code,
                    "city": loc.city,
                    "radius_km": loc.radius_km,
                    "source": loc.source,
                    "validated": loc.validated,
                }
                for loc in self.locations(company.id)
            ],
            "nationwide": pref.nationwide,
            "remote_ok": pref.remote_ok,
            "travel_ok": pref.travel_ok,
            "capacity": {f: _iso(getattr(company, f)) for f in CAPACITY_FIELDS},
            "preferences": {
                "min_amount_eur": pref.min_amount_eur,
                "max_amount_eur": pref.max_amount_eur,
                "min_days_before_deadline": pref.min_days_before_deadline,
                "excluded_sectors": list(pref.excluded_sectors or []),
                "excluded_departments": list(pref.excluded_departments or []),
                "constraints": pref.constraints,
                "strict_criteria": list(pref.strict_criteria or []),
            },
            "references": [
                {
                    "id": str(r.id),
                    "title": r.title,
                    "buyer_name": r.buyer_name,
                    "awarded_on": _iso(r.awarded_on),
                    "description": r.description,
                    "departments": list(r.departments or []),
                    "origin": r.origin,
                    "validated": r.validated,
                    "source_url": r.source_url,
                }
                for r in self.references(company.id)
            ],
            "documents": [
                {
                    "id": str(d.id),
                    "kind": d.kind,
                    "title": d.title,
                    "filename": d.filename,
                    "sha256": d.sha256,
                    "expires_on": _iso(d.expires_on),
                    "validated": d.validated,
                }
                for d in self.documents(company.id)
            ],
        }

    # --- écriture ------------------------------------------------------------------------

    def set_provenance(self, company: Company, fields: list[str], source: str) -> None:
        now = datetime.now(UTC).isoformat()
        prov = dict(company.provenance or {})
        for f in fields:
            prov[f] = {"source": source, "validated": True, "updated_at": now}
        company.provenance = prov

    def update_identity(self, company: Company, data: dict[str, Any]) -> None:
        """Un champ modifié à la main devient « déclaré » ; un champ inchangé garde sa
        provenance (par exemple SIRENE) ; un champ vidé n'a plus de provenance."""
        prov = dict(company.provenance or {})
        declared = []
        for f in IDENTITY_FIELDS:
            new = data.get(f) or ([] if f == "languages" else None)
            if new in (None, []):
                prov.pop(f, None)
            elif getattr(company, f) != new or f not in prov:
                declared.append(f)
            setattr(company, f, new)
        company.provenance = prov
        self.set_provenance(company, declared, "declared")

    def update_domains(self, company: Company, data: dict[str, Any]) -> None:
        company.sectors = data["sectors"]
        company.sub_sectors = data["sub_sectors"]
        self.preferences(company.id).contract_types = data["contract_types"]

    def replace_services(self, company: Company, services: list[dict[str, Any]]) -> None:
        existing = {(s.name, s.description): s for s in self.services(company.id)}
        keep: set[uuid.UUID] = set()
        for position, item in enumerate(services):
            row = existing.get((item["name"], item.get("description")))
            if row is None:
                row = CompanyService(
                    organization_id=self.organization_id, company_id=company.id, source="declared"
                )
                self.session.add(row)
            text_changed = (row.name, row.description, row.keywords, row.technologies) != (
                item["name"],
                item.get("description"),
                item["keywords"],
                item["technologies"],
            )
            row.position = position
            row.name = item["name"]
            row.description = item.get("description")
            row.deliverables = item["deliverables"]
            row.technologies = item["technologies"]
            row.keywords = item["keywords"]
            row.validated = True
            if text_changed:
                row.embedding, row.embedding_model = None, None
            self.session.flush()
            keep.add(row.id)
        self.session.execute(
            delete(CompanyService).where(
                CompanyService.company_id == company.id,
                CompanyService.organization_id == self.organization_id,
                CompanyService.id.not_in(keep) if keep else CompanyService.id.is_not(None),
            )
        )

    def replace_declared_skills(
        self, company: Company, declared: list[dict[str, Any]], validated_ids: list[uuid.UUID]
    ) -> None:
        all_skills = self.skills(company.id)
        derived = [k for k in all_skills if k.kind != "declared"]
        by_label = {k.label.casefold(): k for k in derived}
        validated = set(validated_ids)
        for k in derived:
            k.validated = k.id in validated
        self.session.execute(
            delete(CompanySkill).where(
                CompanySkill.company_id == company.id,
                CompanySkill.organization_id == self.organization_id,
                CompanySkill.kind == "declared",
            )
        )
        self.session.flush()
        seen: set[str] = set()
        for item in declared:
            key = item["label"].casefold()
            if key in seen:
                continue
            seen.add(key)
            if key in by_label:  # même libellé qu'une compétence déduite : on la confirme
                by_label[key].validated = True
                by_label[key].level = item.get("level")
                continue
            self.session.add(
                CompanySkill(
                    organization_id=self.organization_id,
                    company_id=company.id,
                    label=item["label"],
                    kind="declared",
                    level=item.get("level"),
                    source=DECLARED_SOURCE,
                    occurrences=1,
                    validated=True,
                )
            )

    def replace_locations(self, company: Company, data: dict[str, Any]) -> None:
        self.session.execute(
            delete(CompanyLocation).where(
                CompanyLocation.company_id == company.id,
                CompanyLocation.organization_id == self.organization_id,
                CompanyLocation.source == "declared",
            )
        )
        for loc in data["locations"]:
            self.session.add(
                CompanyLocation(
                    organization_id=self.organization_id,
                    company_id=company.id,
                    source="declared",
                    validated=True,
                    **loc,
                )
            )
        pref = self.preferences(company.id)
        pref.nationwide = data.get("nationwide")
        pref.remote_ok = data.get("remote_ok")
        pref.travel_ok = data.get("travel_ok")
        zones = sorted(
            {loc["department"] for loc in data["locations"] if loc["kind"] == "intervention_zone"}
        )
        pref.departments = zones

    def update_capacity(self, company: Company, data: dict[str, Any]) -> None:
        for f in CAPACITY_FIELDS:
            setattr(company, f, data.get(f))

    def update_preferences(self, company: Company, data: dict[str, Any]) -> None:
        pref = self.preferences(company.id)
        for f in (
            "min_amount_eur",
            "max_amount_eur",
            "min_days_before_deadline",
            "excluded_sectors",
            "excluded_departments",
            "constraints",
            "strict_criteria",
        ):
            setattr(pref, f, data.get(f))

    def replace_declared_references(self, company: Company, refs: list[dict[str, Any]]) -> None:
        existing = {
            (r.title, r.buyer_name, r.awarded_on): r
            for r in self.references(company.id)
            if r.origin == "declared"
        }
        keep: set[uuid.UUID] = set()
        for item in refs:
            key = (item["title"], item.get("buyer_name"), item.get("awarded_on"))
            row = existing.get(key)
            if row is None:
                row = CompanyReference(
                    organization_id=self.organization_id,
                    company_id=company.id,
                    origin="declared",
                    source_notice_uid=f"declared:{uuid.uuid4()}",
                    cpv_codes=[],
                    descriptors=[],
                )
                self.session.add(row)
            if (row.title, row.description) != (item["title"], item.get("description")):
                row.embedding = None
            row.title = item["title"]
            row.buyer_name = item.get("buyer_name")
            row.awarded_on = item.get("awarded_on")
            row.description = item.get("description")
            row.departments = item.get("departments") or []
            # Déclarée par l'entreprise, non vérifiée par une source officielle
            row.validated = False
            self.session.flush()
            keep.add(row.id)
        stmt = delete(CompanyReference).where(
            CompanyReference.company_id == company.id,
            CompanyReference.organization_id == self.organization_id,
            CompanyReference.origin == "declared",
        )
        if keep:
            stmt = stmt.where(CompanyReference.id.not_in(keep))
        self.session.execute(stmt)

    def add_version(
        self,
        company: Company,
        snapshot: dict[str, Any],
        snapshot_hash: str,
        relevant_hash: str,
        reason: str,
        user_id: uuid.UUID | None,
    ) -> ProfileVersion:
        current = self.session.scalar(
            select(func.max(ProfileVersion.version)).where(
                ProfileVersion.company_id == company.id,
                ProfileVersion.organization_id == self.organization_id,
            )
        )
        version = ProfileVersion(
            organization_id=self.organization_id,
            company_id=company.id,
            version=(current or 0) + 1,
            snapshot=snapshot,
            snapshot_hash=snapshot_hash,
            matching_relevant_hash=relevant_hash,
            reason=reason,
            created_by=user_id,
        )
        self.session.add(version)
        company.profile_version = version.version
        self.session.flush()
        return version
