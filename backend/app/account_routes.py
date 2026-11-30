"""Routes comptes (`/auth/*`) et profil détaillé / onboarding (`/companies/{id}/...`)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.profiles import awards as award_import
from ai.profiles.completeness import (
    completeness,
    matching_inputs,
    missing_for_completion,
    stable_hash,
)
from backend.app import auth
from backend.app import profile_schemas as ps
from backend.app.deps import current_auth, get_profile_repository, get_session, writer_auth
from backend.app.routes import _execute_match
from ingestion.boamp.client import BoampClient
from ingestion.sirene import compare as sirene_compare
from ingestion.sirene.client import SOURCE_URL as SIRENE_URL
from ingestion.sirene.client import SireneClient, SireneError
from storage import private_files
from storage.database.models import (
    Company,
    CompanyDocument,
    CompanyLocation,
    Organization,
    OrganizationMember,
    User,
)
from storage.repositories.discovery import DiscoveryRepository
from storage.repositories.profile import ProfileRepository

log = logging.getLogger("tendergraph.api")
_PROBLEM = {"content": {"application/problem+json": {}}}
_RESPONSES = {400: _PROBLEM, 401: _PROBLEM, 403: _PROBLEM, 404: _PROBLEM, 409: _PROBLEM}
router = APIRouter(prefix="/api/v1", responses=_RESPONSES)

ONBOARDING_SOURCE = "Profil déclaré par l'entreprise (onboarding), validé par elle."


# --- comptes ----------------------------------------------------------------------------


class SignupRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=auth.MIN_PASSWORD_LENGTH, max_length=auth.MAX_PASSWORD_LENGTH)
    organization_name: str = Field(min_length=2, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=auth.MAX_PASSWORD_LENGTH)


class Me(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str | None
    organization_id: uuid.UUID
    organization_name: str
    role: str
    company_id: uuid.UUID | None
    onboarding_completed: bool
    onboarding_step: str | None


def _me(db: Session, ctx: auth.AuthContext) -> Me:
    user = db.get(User, ctx.user_id)
    org = db.get(Organization, ctx.organization_id)
    company = db.scalar(
        select(Company)
        .where(Company.organization_id == ctx.organization_id)
        .order_by(Company.created_at)
    )
    if user is None or org is None:  # garanti par la session ; jamais atteint
        raise HTTPException(status_code=401, detail="session invalide")
    return Me(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        organization_id=org.id,
        organization_name=org.name,
        role=ctx.role,
        company_id=company.id if company else None,
        onboarding_completed=bool(company and company.onboarding_completed_at),
        onboarding_step=company.onboarding_step if company else None,
    )


def _ctx(db: Session, token: str) -> auth.AuthContext:
    ctx = auth.resolve_session(db, token)
    if ctx is None:
        raise HTTPException(status_code=500, detail="session non créée")
    return ctx


@router.post("/auth/signup", response_model=Me, status_code=201, tags=["auth"])
def signup(body: SignupRequest, response: Response, db: Session = Depends(get_session)) -> Me:
    email = auth.normalize_email(body.email)
    if not auth.valid_email(email):
        raise HTTPException(status_code=422, detail="adresse e-mail invalide")
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="un compte existe déjà pour cette adresse")
    user = User(
        email=email,
        password_hash=auth.hash_password(body.password),
        display_name=body.display_name,
    )
    org = Organization(name=body.organization_name.strip())
    db.add_all([user, org])
    db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="owner"))
    company = Company(
        organization_id=org.id,
        name=body.organization_name.strip(),
        profile_source=ONBOARDING_SOURCE,
        departments=[],
        provenance={},
        onboarding_step="identity",
    )
    db.add(company)
    db.flush()
    token = auth.open_session(db, user.id, org.id)
    auth.audit(db, "auth.signup", organization_id=org.id, user_id=user.id)
    db.flush()
    auth.set_session_cookie(response, token)
    return _me(db, _ctx(db, token))


@router.post("/auth/login", response_model=Me, tags=["auth"])
def login(body: LoginRequest, response: Response, db: Session = Depends(get_session)) -> Me:
    email = auth.normalize_email(body.email)
    if auth.too_many_failures(db, email):
        raise HTTPException(
            status_code=429, detail="trop de tentatives : réessayer dans quelques minutes"
        )
    user = db.scalar(select(User).where(User.email == email, User.is_active.is_(True)))
    if not auth.verify_password(user.password_hash if user else None, body.password):
        auth.record_failure(db, email)
        db.commit()  # l'échec est compté même si la réponse est une erreur
        raise HTTPException(status_code=401, detail="adresse ou mot de passe incorrect")
    if user is None:  # verify_password a déjà refusé
        raise HTTPException(status_code=401, detail="adresse ou mot de passe incorrect")
    membership = db.scalar(
        select(OrganizationMember)
        .where(OrganizationMember.user_id == user.id)
        .order_by(OrganizationMember.created_at)
    )
    if membership is None:
        raise HTTPException(status_code=403, detail="compte rattaché à aucune organisation")
    auth.clear_failures(db, email)
    token = auth.open_session(db, user.id, membership.organization_id)
    auth.audit(db, "auth.login", organization_id=membership.organization_id, user_id=user.id)
    db.flush()
    auth.set_session_cookie(response, token)
    return _me(db, _ctx(db, token))


@router.post("/auth/logout", status_code=204, tags=["auth"])
def logout(request: Request, db: Session = Depends(get_session)) -> Response:
    auth.revoke_session(db, request.cookies.get(auth.SESSION_COOKIE))
    response = Response(status_code=204)
    auth.clear_session_cookie(response)
    return response


@router.get("/auth/me", response_model=Me, tags=["auth"])
def me(ctx: auth.AuthContext = Depends(current_auth), db: Session = Depends(get_session)) -> Me:
    return _me(db, ctx)


# --- onboarding -------------------------------------------------------------------------


def _company(repo: ProfileRepository, company_id: uuid.UUID, *, lock: bool = False) -> Company:
    company = repo.company(company_id, lock=lock)
    if company is None:
        raise HTTPException(status_code=404, detail="entreprise introuvable")
    return company


def _state(repo: ProfileRepository, company: Company) -> ps.OnboardingState:
    snap = repo.snapshot(company)
    pref = repo.preferences(company.id)
    today = date.today()
    documents = []
    for d in repo.documents(company.id):
        out = ps.DocumentOut.model_validate(d)
        out.expired = d.expires_on is not None and d.expires_on < today
        documents.append(out)
    return ps.OnboardingState(
        company_id=company.id,
        current_step=company.onboarding_step,  # type: ignore[arg-type]
        completed_at=company.onboarding_completed_at,
        profile_version=company.profile_version,
        identity=ps.IdentityStep.model_validate(
            {k: v for k, v in snap["identity"].items() if v is not None} | {"name": company.name}
        ),
        provenance={k: ps.FieldProvenance(**v) for k, v in (company.provenance or {}).items()},
        domains=ps.DomainsStep(
            sectors=snap["domains"]["sectors"],
            sub_sectors=snap["domains"]["sub_sectors"],
            contract_types=[t for t in snap["domains"]["contract_types"] if t in _CONTRACT_TYPES],
        ),
        services=[ps.ServiceOut.model_validate(s) for s in repo.services(company.id)],
        skills=[ps.SkillOut.model_validate(k) for k in repo.skills(company.id)],
        locations=[ps.LocationOut.model_validate(loc) for loc in repo.locations(company.id)],
        nationwide=pref.nationwide,
        remote_ok=pref.remote_ok,
        travel_ok=pref.travel_ok,
        capacity=ps.CapacityStep.model_validate(
            {k: v for k, v in snap["capacity"].items() if v is not None}
        ),
        preferences=ps.PreferencesOut.model_validate(pref),
        references=[ps.ReferenceOut.model_validate(r) for r in repo.references(company.id)],
        documents=documents,
        completeness=ps.Completeness.model_validate(completeness(snap)),
    )


_CONTRACT_TYPES = {"SERVICES", "TRAVAUX", "FOURNITURES"}


@router.get(
    "/companies/{company_id}/onboarding", response_model=ps.OnboardingState, tags=["onboarding"]
)
def get_onboarding(
    company_id: uuid.UUID, repo: ProfileRepository = Depends(get_profile_repository)
) -> ps.OnboardingState:
    return _state(repo, _company(repo, company_id))


@router.patch(
    "/companies/{company_id}/onboarding", response_model=ps.OnboardingState, tags=["onboarding"]
)
def patch_onboarding(
    company_id: uuid.UUID,
    body: ps.OnboardingPatchBody,
    ctx: auth.AuthContext = Depends(writer_auth),
    repo: ProfileRepository = Depends(get_profile_repository),
) -> ps.OnboardingState:
    # Verrou de ligne : deux sauvegardes concurrentes d'une même étape s'exécutent
    # l'une après l'autre (pas de doublons dans les étapes « remplacer »)
    company = _company(repo, company_id, lock=True)
    patch = body.patch
    if patch is not None:
        data = patch.data.model_dump()
        match patch.step:
            case "identity":
                repo.update_identity(company, data)
            case "domains":
                repo.update_domains(company, data)
            case "services":
                repo.replace_services(company, data["services"])
            case "skills":
                repo.replace_declared_skills(company, data["declared"], data["validated_ids"])
            case "locations":
                repo.replace_locations(company, data)
            case "capacity":
                repo.update_capacity(company, data)
            case "preferences":
                repo.update_preferences(company, data)
            case "references":
                repo.replace_declared_references(company, data["declared"])
            case "documents" | "review":
                pass
        auth.audit(
            repo.session,
            "profile.update",
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            target=str(company.id),
            details={"step": patch.step},
        )
    company.onboarding_step = body.current_step or (
        patch.step if patch else company.onboarding_step
    )
    repo.session.flush()
    return _state(repo, company)


@router.get(
    "/companies/{company_id}/profile-completeness",
    response_model=ps.Completeness,
    tags=["onboarding"],
)
def profile_completeness(
    company_id: uuid.UUID, repo: ProfileRepository = Depends(get_profile_repository)
) -> ps.Completeness:
    company = _company(repo, company_id)
    return ps.Completeness.model_validate(completeness(repo.snapshot(company)))


@router.post(
    "/companies/{company_id}/onboarding/complete",
    response_model=ps.CompleteResult,
    tags=["onboarding"],
)
def complete_onboarding(
    company_id: uuid.UUID,
    background: BackgroundTasks,
    ctx: auth.AuthContext = Depends(writer_auth),
    repo: ProfileRepository = Depends(get_profile_repository),
) -> ps.CompleteResult:
    """Valide le profil : nouvelle version si quelque chose a changé, et relance du
    matching si une donnée lue par le moteur a changé."""
    company = _company(repo, company_id)
    snap = repo.snapshot(company)
    missing = missing_for_completion(snap)
    if missing:
        raise HTTPException(status_code=422, detail="profil incomplet : " + " ; ".join(missing))
    snap_hash, relevant_hash = stable_hash(snap), stable_hash(matching_inputs(snap))
    latest = repo.latest_version(company.id)
    new_version = latest is None or latest.snapshot_hash != snap_hash
    if new_version:
        reason = "onboarding_completed" if company.onboarding_completed_at is None else "edit"
        repo.add_version(company, snap, snap_hash, relevant_hash, reason, ctx.user_id)
    if company.onboarding_completed_at is None:
        company.onboarding_completed_at = datetime.now(UTC)
    company.onboarding_step = "review"
    job_id = None
    if latest is None or latest.matching_relevant_hash != relevant_hash:
        run = DiscoveryRepository(repo.session, ctx.organization_id).create_run(company.id)
        run.profile_version = company.profile_version
        job_id = run.id
    if new_version:
        from backend.app.feedback_service import outbox

        outbox(
            repo.session,
            "company.profile.updated",
            ctx.organization_id,
            company.id,
            {
                "profile_version": company.profile_version,
                "matching_inputs_changed": job_id is not None,
                "match_job_id": str(job_id) if job_id else None,
            },
        )
    auth.audit(
        repo.session,
        "profile.complete",
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        target=str(company.id),
        details={"version": company.profile_version, "rematch": job_id is not None},
    )
    repo.session.commit()
    if job_id is not None:
        background.add_task(_execute_match, ctx.organization_id, company.id, job_id)
    return ps.CompleteResult(
        profile_version=company.profile_version, new_version=new_version, match_job_id=job_id
    )


@router.get(
    "/companies/{company_id}/profile-versions",
    response_model=list[ps.ProfileVersionOut],
    tags=["onboarding"],
)
def profile_versions(
    company_id: uuid.UUID, repo: ProfileRepository = Depends(get_profile_repository)
) -> list[ps.ProfileVersionOut]:
    company = _company(repo, company_id)
    return [ps.ProfileVersionOut.model_validate(v) for v in repo.versions(company.id)]


# --- SIRENE -----------------------------------------------------------------------------


def sirene_client() -> SireneClient:
    return SireneClient()


def _lookup(client: SireneClient, siren: str):
    try:
        found = client.lookup(siren)
    except SireneError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        client.close()
    if found is None:
        raise HTTPException(status_code=404, detail="SIREN introuvable dans SIRENE")
    return found


def _remember_sirene(company: Company, found) -> None:
    """Garde le statut administratif et les valeurs publiques vues dans SIRENE."""
    company.sirene_active = found.active
    company.sirene_checked_at = datetime.now(UTC)
    company.sirene_snapshot = sirene_compare.snapshot(found)


def _sirene_check(repo: ProfileRepository, company: Company) -> ps.SireneCheck:
    hq = (
        repo.session.query(CompanyLocation)
        .filter(
            CompanyLocation.company_id == company.id,
            CompanyLocation.organization_id == repo.organization_id,
            CompanyLocation.kind == "headquarters",
        )
        .first()
    )
    snapshot = company.sirene_snapshot or {}
    # Le contrôle porte sur le SIREN vu lors de la vérification : un SIREN changé depuis
    # rend l'ancien contrôle caduc
    stale = not snapshot or snapshot.get("siren") != company.siren
    found = (
        []
        if stale
        else sirene_compare.differences(
            {
                f: getattr(company, f)
                for f in ("name", "siret", "legal_form", "naf_code", "size_band")
            },
            (hq.postal_code, hq.city, hq.department) if hq else None,
            snapshot,
        )
    )
    return ps.SireneCheck(
        siren=company.siren,
        checked_at=None if stale else company.sirene_checked_at,
        active=None if stale else company.sirene_active,
        differences=[ps.SireneDifference(**d.__dict__) for d in found],
        source_url=SIRENE_URL.format(siren=company.siren) if company.siren else None,
    )


@router.get(
    "/companies/{company_id}/sirene/check",
    response_model=ps.SireneCheck,
    tags=["onboarding"],
)
def sirene_check_status(
    company_id: uuid.UUID,
    _: auth.AuthContext = Depends(current_auth),
    repo: ProfileRepository = Depends(get_profile_repository),
) -> ps.SireneCheck:
    """Dernier contrôle connu, sans appel à SIRENE."""
    return _sirene_check(repo, _company(repo, company_id))


@router.post(
    "/companies/{company_id}/sirene/check",
    response_model=ps.SireneCheck,
    tags=["onboarding"],
)
def sirene_check(
    company_id: uuid.UUID,
    _: auth.AuthContext = Depends(writer_auth),
    repo: ProfileRepository = Depends(get_profile_repository),
    client: SireneClient = Depends(sirene_client),
) -> ps.SireneCheck:
    """Relit SIRENE pour le SIREN du profil ; ne modifie aucun champ du profil."""
    company = _company(repo, company_id)
    if not company.siren:
        raise HTTPException(status_code=422, detail="Renseigner d'abord le SIREN de l'entreprise")
    _remember_sirene(company, _lookup(client, company.siren))
    repo.session.flush()
    return _sirene_check(repo, company)


@router.get("/sirene/{siren}", response_model=ps.SireneSuggestion, tags=["onboarding"])
def sirene_lookup(
    siren: str,
    _: auth.AuthContext = Depends(current_auth),
    client: SireneClient = Depends(sirene_client),
) -> ps.SireneSuggestion:
    if not (len(siren) == 9 and siren.isdigit()):
        raise HTTPException(status_code=422, detail="SIREN : 9 chiffres")
    c = _lookup(client, siren)
    return ps.SireneSuggestion(
        siren=c.siren,
        name=c.name,
        siret=c.siret,
        legal_form=c.legal_form,
        naf_code=c.naf_code,
        size_band=c.size_band,  # type: ignore[arg-type]
        headquarters_postal_code=c.headquarters_postal_code,
        headquarters_city=c.headquarters_city,
        headquarters_department=c.headquarters_department,
        active=c.active,
        source_url=c.source_url,
    )


@router.post(
    "/companies/{company_id}/sirene/apply",
    response_model=ps.OnboardingState,
    tags=["onboarding"],
)
def sirene_apply(
    company_id: uuid.UUID,
    body: ps.SireneApply,
    ctx: auth.AuthContext = Depends(writer_auth),
    repo: ProfileRepository = Depends(get_profile_repository),
    client: SireneClient = Depends(sirene_client),
) -> ps.OnboardingState:
    """Applique les champs confirmés par l'utilisateur, relus côté serveur dans SIRENE."""
    company = _company(repo, company_id)
    c = _lookup(client, body.siren)
    applied: list[str] = ["siren"]
    company.siren = c.siren
    _remember_sirene(company, c)
    if company.siret and not company.siret.startswith(c.siren):
        # SIRET d'une autre entreprise : il devient inconnu plutôt qu'incohérent
        company.siret = None
        company.provenance = {k: v for k, v in (company.provenance or {}).items() if k != "siret"}
    for field in body.fields:
        if field == "headquarters":
            if c.headquarters_department is None:
                continue
            repo.session.query(CompanyLocation).filter(
                CompanyLocation.company_id == company.id,
                CompanyLocation.organization_id == repo.organization_id,
                CompanyLocation.kind == "headquarters",
            ).delete()
            repo.session.add(
                CompanyLocation(
                    organization_id=repo.organization_id,
                    company_id=company.id,
                    kind="headquarters",
                    label="Siège (SIRENE)",
                    department=c.headquarters_department,
                    postal_code=c.headquarters_postal_code,
                    city=c.headquarters_city,
                    source="sirene",
                    validated=True,
                )
            )
            continue
        value = getattr(c, field)
        if value is not None:
            setattr(company, field, value)
            applied.append(field)
    repo.set_provenance(company, applied, "sirene")
    auth.audit(
        repo.session,
        "profile.sirene_apply",
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        target=str(company.id),
        details={"fields": body.fields},
    )
    repo.session.flush()
    return _state(repo, company)


# --- références BOAMP -------------------------------------------------------------------


def boamp_client() -> BoampClient:
    return BoampClient()


@router.get(
    "/companies/{company_id}/award-candidates",
    response_model=list[ps.AwardCandidate],
    tags=["onboarding"],
)
def award_candidates(
    company_id: uuid.UUID,
    name: str,
    repo: ProfileRepository = Depends(get_profile_repository),
    client: BoampClient = Depends(boamp_client),
) -> list[ps.AwardCandidate]:
    company = _company(repo, company_id)
    try:
        found = award_import.search(client, name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        log.exception("Recherche BOAMP en échec")
        raise HTTPException(status_code=502, detail="API BOAMP injoignable") from exc
    finally:
        client.close()
    imported = {r.source_notice_uid for r in repo.references(company.id)}
    return [
        ps.AwardCandidate(
            idweb=t.source_id,
            title=t.title,
            buyer_name=t.buyer_name,
            awarded_on=t.published_on,
            departments=t.departments,
            official_url=t.official_url,
            awardee_mentions=mentions,
            already_imported=t.tender_uid in imported,
        )
        for t, mentions in found
    ]


@router.post(
    "/companies/{company_id}/award-imports",
    response_model=ps.AwardImportResult,
    tags=["onboarding"],
)
def import_awards(
    company_id: uuid.UUID,
    body: ps.AwardImport,
    ctx: auth.AuthContext = Depends(writer_auth),
    repo: ProfileRepository = Depends(get_profile_repository),
    client: BoampClient = Depends(boamp_client),
) -> ps.AwardImportResult:
    company = _company(repo, company_id)
    wanted = set(body.idweb)
    try:
        found = award_import.search(client, body.name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        log.exception("Recherche BOAMP en échec")
        raise HTTPException(status_code=502, detail="API BOAMP injoignable") from exc
    finally:
        client.close()
    # Seuls les avis qui citent bien ce nom parmi les titulaires sont importables
    selected = [t for t, _ in found if t.source_id in wanted]
    imported, skipped = award_import.import_selected(
        repo.session, ctx.organization_id, company.id, selected
    )
    auth.audit(
        repo.session,
        "profile.award_import",
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        target=str(company.id),
        details={"imported": imported, "requested": len(wanted)},
    )
    return ps.AwardImportResult(imported=imported, skipped=skipped + len(wanted) - len(selected))


@router.delete(
    "/companies/{company_id}/references/{reference_id}", status_code=204, tags=["onboarding"]
)
def delete_reference(
    company_id: uuid.UUID,
    reference_id: uuid.UUID,
    ctx: auth.AuthContext = Depends(writer_auth),
    repo: ProfileRepository = Depends(get_profile_repository),
) -> Response:
    company = _company(repo, company_id)
    ref = next((r for r in repo.references(company.id) if r.id == reference_id), None)
    if ref is None:
        raise HTTPException(status_code=404, detail="référence introuvable")
    repo.session.delete(ref)
    if ref.origin == "boamp_award":
        repo.session.flush()
        award_import.refresh_derived_skills(repo.session, ctx.organization_id, company.id)
    return Response(status_code=204)


# --- documents --------------------------------------------------------------------------


@router.post(
    "/companies/{company_id}/documents",
    response_model=ps.DocumentOut,
    status_code=201,
    tags=["onboarding"],
)
async def upload_document(
    company_id: uuid.UUID,
    kind: ps.DocumentKind = Form(...),
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=300),
    expires_on: date | None = Form(default=None),
    ctx: auth.AuthContext = Depends(writer_auth),
    repo: ProfileRepository = Depends(get_profile_repository),
) -> ps.DocumentOut:
    company = _company(repo, company_id)
    data = await file.read(private_files.MAX_DOCUMENT_BYTES + 1)
    filename = private_files.safe_display_name(file.filename or "document")
    try:
        content_type = private_files.sniff_content_type(data, filename)
        key, digest = private_files.store(data, ctx.organization_id, company.id)
    except private_files.RejectedFileError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    existing = repo.session.scalar(
        select(CompanyDocument).where(
            CompanyDocument.company_id == company.id,
            CompanyDocument.organization_id == ctx.organization_id,
            CompanyDocument.sha256 == digest,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="ce document est déjà enregistré")
    doc = CompanyDocument(
        organization_id=ctx.organization_id,
        company_id=company.id,
        kind=kind,
        title=title,
        filename=filename,
        content_type=content_type,
        size_bytes=len(data),
        sha256=digest,
        storage_key=key,
        expires_on=expires_on,
        confidentiality="restricted",
        uploaded_by=ctx.user_id,
        validated=False,
    )
    repo.session.add(doc)
    repo.session.flush()
    auth.audit(
        repo.session,
        "document.upload",
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        target=str(doc.id),
        details={"kind": kind, "size": len(data)},
    )
    out = ps.DocumentOut.model_validate(doc)
    out.expired = expires_on is not None and expires_on < date.today()
    return out


@router.get("/companies/{company_id}/documents/{document_id}/content", tags=["onboarding"])
def download_document(
    company_id: uuid.UUID,
    document_id: uuid.UUID,
    repo: ProfileRepository = Depends(get_profile_repository),
) -> RawResponse:
    company = _company(repo, company_id)
    doc = repo.document(company.id, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="document introuvable")
    try:
        content = private_files.read(doc.storage_key)
    except FileNotFoundError as exc:
        log.error("Fichier absent du stockage privé pour le document %s", doc.id)
        raise HTTPException(status_code=404, detail="fichier introuvable") from exc
    return RawResponse(
        content=content,
        media_type=doc.content_type,
        headers={
            "Content-Disposition": private_files.content_disposition(doc.filename),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete(
    "/companies/{company_id}/documents/{document_id}", status_code=204, tags=["onboarding"]
)
def delete_document(
    company_id: uuid.UUID,
    document_id: uuid.UUID,
    ctx: auth.AuthContext = Depends(writer_auth),
    repo: ProfileRepository = Depends(get_profile_repository),
) -> Response:
    company = _company(repo, company_id)
    doc = repo.document(company.id, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="document introuvable")
    key = doc.storage_key
    repo.session.delete(doc)
    auth.audit(
        repo.session,
        "document.delete",
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        target=str(document_id),
    )
    # Le fichier n'est supprimé qu'une fois la suppression en base validée
    repo.session.commit()
    private_files.delete(key)
    return Response(status_code=204)


# --- taxonomie (domaines) ---------------------------------------------------------------


class Descriptor(BaseModel):
    label: str
    tenders: int


@router.get("/taxonomy/descriptors", response_model=list[Descriptor], tags=["onboarding"])
def descriptors(
    _: auth.AuthContext = Depends(current_auth), db: Session = Depends(get_session)
) -> list[Descriptor]:
    """Descripteurs BOAMP réellement présents dans les avis collectés (vocabulaire des domaines)."""
    from sqlalchemy import func

    from storage.database.models import Tender

    label = func.unnest(Tender.descriptors).label("label")
    sub = select(label).subquery()
    rows = db.execute(
        select(sub.c.label, func.count().label("n"))
        .group_by(sub.c.label)
        .order_by(func.count().desc())
        .limit(500)
    ).all()
    return [Descriptor(label=r.label, tenders=r.n) for r in rows]
