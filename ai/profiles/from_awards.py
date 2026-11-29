"""Profil de démonstration construit à partir de marchés publics **réellement remportés**.

Le profil n'est pas déclaré par l'entreprise : il est déduit des avis
d'attribution BOAMP où elle figure parmi les titulaires (données publiques).
L'interface l'affiche comme tel. Aucune compétence n'est inventée : chaque
compétence est un descripteur BOAMP ou un code CPV de ces marchés, avec le
nombre d'avis qui la justifient.

    uv run --env-file .env --group backend python -m ai.profiles.from_awards --titulaire ADIMEO
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ai.profiles.completeness import matching_inputs, stable_hash
from storage.database.models import (
    Company,
    CompanyPreference,
    CompanyReference,
    CompanySkill,
    Organization,
    OrganizationMember,
    User,
)
from storage.database.session import session_scope
from storage.lake import layer_path
from storage.repositories.profile import ProfileRepository
from streaming.normalization.boamp import as_list, normalize_boamp
from streaming.normalization.canonical import CanonicalTender

PROFILE_SOURCE = (
    "Profil déduit des avis d'attribution BOAMP où l'entreprise figure parmi les "
    "titulaires (données publiques). Non déclaré par l'entreprise."
)


def _is_awardee(record: dict[str, Any], name: str) -> bool:
    pattern = re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE)
    return any(pattern.search(str(t)) for t in as_list(record.get("titulaire")))


def find_awards(name: str, bronze: Path | None = None) -> list[CanonicalTender]:
    """Avis d'attribution de `bronze/boamp` dont un titulaire correspond à `name`."""
    bronze = bronze or layer_path("bronze", "boamp")
    seen: dict[str, CanonicalTender] = {}
    for path in sorted(bronze.glob("date=*/*.jsonl")):
        for line in path.read_text(encoding="utf-8").split("\n"):  # pas splitlines() : U+2028
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("nature") != "ATTRIBUTION" or not _is_awardee(record, name):
                continue
            tender = normalize_boamp(record, datetime.now(UTC))
            seen.setdefault(tender.tender_uid, tender)
    return sorted(seen.values(), key=lambda t: t.published_on)


def derive_skills(awards: list[CanonicalTender]) -> list[dict[str, Any]]:
    descriptors = Counter(d for a in awards for d in set(a.descriptors))
    cpvs = Counter(c for a in awards for c in set(a.cpv_codes))
    skills = [
        {"label": d, "kind": "descriptor", "occurrences": n} for d, n in descriptors.most_common()
    ]
    skills += [{"label": c, "kind": "cpv", "occurrences": n} for c, n in cpvs.most_common()]
    for skill in skills:
        n = skill["occurrences"]
        skill["source"] = f"{n} avis d'attribution BOAMP remporté{'s' if n > 1 else ''}"
    return skills


def build(name: str, organization_name: str) -> dict[str, Any]:
    awards = find_awards(name)
    if not awards:
        raise RuntimeError(f"Aucun avis d'attribution pour {name!r} en bronze : collecter d'abord")
    departments = Counter(d for a in awards for d in a.departments)
    with session_scope() as session:
        org = session.scalar(select(Organization).where(Organization.name == organization_name))
        if org is None:
            org = Organization(name=organization_name)
            session.add(org)
            session.flush()
        company = session.scalar(select(Company).where(Company.organization_id == org.id))
        if company is None:
            company = Company(organization_id=org.id, name=name, profile_source=PROFILE_SOURCE)
            session.add(company)
        company.name = name
        company.profile_source = PROFILE_SOURCE
        company.description = None  # rien de déclaré : affiché « Non renseigné »
        company.departments = [d for d, _ in departments.most_common()]
        session.flush()

        for award in awards:
            stmt = insert(CompanyReference).values(
                organization_id=org.id,
                company_id=company.id,
                title=award.title,
                description=award.description,
                buyer_name=award.buyer_name,
                awarded_on=award.published_on,
                departments=award.departments,
                cpv_codes=award.cpv_codes,
                descriptors=award.descriptors,
                source_notice_uid=award.tender_uid,
                source_url=award.official_url,
                estimated_amount_eur=award.estimated_amount_eur,
                contract_types=award.contract_types,
            )
            # Relance : complète les colonnes ajoutées depuis (montant, type de marché)
            session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["company_id", "source_notice_uid"],
                    set_={
                        "estimated_amount_eur": stmt.excluded.estimated_amount_eur,
                        "contract_types": stmt.excluded.contract_types,
                    },
                )
            )
        for skill in derive_skills(awards):
            stmt = insert(CompanySkill).values(
                organization_id=org.id, company_id=company.id, validated=False, **skill
            )
            session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["company_id", "label"],
                    set_={"occurrences": stmt.excluded.occurrences, "source": stmt.excluded.source},
                )
            )
        session.execute(
            insert(CompanyPreference)
            .values(organization_id=org.id, company_id=company.id, departments=[])
            .on_conflict_do_nothing(index_elements=["company_id"])
        )
        session.flush()
        account = ensure_demo_account(session, org.id)
        repo = ProfileRepository(session, org.id)
        snap = repo.snapshot(company)
        latest = repo.latest_version(company.id)
        if latest is None or latest.snapshot_hash != stable_hash(snap):
            repo.add_version(
                company,
                snap,
                stable_hash(snap),
                stable_hash(matching_inputs(snap)),
                "demo_from_awards",
                None,
            )
        # Profil déduit de données publiques, présenté comme tel : l'onboarding est
        # considéré comme fait pour arriver directement sur les recommandations.
        if company.onboarding_completed_at is None:
            company.onboarding_completed_at = datetime.now(UTC)
            company.onboarding_step = "review"
        return {
            "demo_account": account,
            "organization_id": str(org.id),
            "company_id": str(company.id),
            "company": name,
            "awards": len(awards),
            "first_award": awards[0].published_on.isoformat(),
            "last_award": awards[-1].published_on.isoformat(),
            "top_departments": departments.most_common(5),
        }


def ensure_demo_account(session, organization_id) -> str | None:
    """Compte de connexion du profil de démonstration, si `DEMO_USER_EMAIL` et
    `DEMO_USER_PASSWORD` sont définis (jamais de mot de passe dans le code)."""
    import os

    from backend.app.auth import hash_password, normalize_email

    email, password = os.getenv("DEMO_USER_EMAIL"), os.getenv("DEMO_USER_PASSWORD")
    if not email or not password:
        return None
    email = normalize_email(email)
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, password_hash=hash_password(password), display_name="Démo")
        session.add(user)
        session.flush()
    member = session.scalar(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.organization_id == organization_id,
        )
    )
    if member is None:
        session.add(
            OrganizationMember(organization_id=organization_id, user_id=user.id, role="owner")
        )
    return email


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--titulaire", required=True)
    parser.add_argument("--organization", default="Démonstration TenderGraph")
    args = parser.parse_args(argv)
    print(json.dumps(build(args.titulaire, args.organization), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
