"""Routes de l'API v1 nécessaires au prototype Discovery (préfixe `/api/v1`)."""

from __future__ import annotations

import base64
import logging
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy import func, select, text

from ai.interfaces import MatchScore
from ai.matching.engine import purge_old_runs, run_matching
from backend.app import schemas as s
from backend.app.deps import get_repository, get_session
from storage.database.models import MatchRun, Recommendation, SavedOpportunity, Tender
from storage.database.session import session_scope
from storage.repositories.discovery import DiscoveryRepository
from storage.repositories.profile import ProfileRepository

log = logging.getLogger("tendergraph.api")
_PROBLEM = {"model": s.Problem, "content": {"application/problem+json": {}}}
router = APIRouter(
    prefix="/api/v1",
    responses={
        400: _PROBLEM,
        401: _PROBLEM,
        404: _PROBLEM,
        409: _PROBLEM,
        422: _PROBLEM,
        500: _PROBLEM,
    },
)

PRIORITY_THRESHOLD = 0.6
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


# --- utilitaires ------------------------------------------------------------------------


def encode_cursor(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> str | None:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        return base64.b64decode(padded, altchars=b"-_", validate=True).decode()
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="curseur invalide") from exc


def score_of(rec: Recommendation) -> MatchScore:
    return MatchScore(
        skills=rec.score_skills,
        geography=rec.score_geography,
        deadline_feasibility=rec.score_deadline,
        administrative=rec.score_administrative,
        overall=rec.score_overall,
    )


def to_item(
    rec: Recommendation,
    tender: Tender,
    saved: set[uuid.UUID],
    judgments: dict[uuid.UUID, tuple[str | None, int | None]] | None = None,
) -> s.RecommendationItem:
    judgment, desired = (judgments or {}).get(tender.id, (None, None))
    return s.RecommendationItem(
        user_judgment=judgment,  # type: ignore[arg-type]
        user_desired_score=desired,
        id=rec.id,
        rank=rec.rank,
        score=score_of(rec),
        tender=s.TenderSummary.model_validate(tender),
        passage_count=len(rec.explanation.get("passages", [])),
        saved=tender.id in saved,
        initial_rank=rec.initial_rank,
        initial_overall=rec.initial_score_overall,
        personalized_version=rec.personalized_version,
    )


def run_info(run: MatchRun | None) -> s.MatchRunInfo | None:
    return s.MatchRunInfo.model_validate(run) if run else None


def require_company(repo: DiscoveryRepository):
    company = repo.company()
    if company is None:
        raise HTTPException(status_code=404, detail="aucune entreprise pour cette organisation")
    return company


# --- santé ------------------------------------------------------------------------------


@router.get("/health", response_model=s.Health, tags=["system"])
def health(session=Depends(get_session)) -> s.Health:
    try:
        session.execute(text("SELECT 1"))
        count = session.scalar(select(func.count()).select_from(Tender))
        return s.Health(status="ok", database=True, tenders=count)
    except Exception:
        log.exception("Base indisponible")
        return s.Health(status="degraded", database=False, tenders=None)


# --- entreprise -------------------------------------------------------------------------


@router.get("/companies/me", response_model=s.CompanyProfile, tags=["companies"])
def my_company(repo: DiscoveryRepository = Depends(get_repository)) -> s.CompanyProfile:
    company = require_company(repo)
    profile = ProfileRepository(repo.session, repo.organization_id)
    pref = profile.preferences(company.id)
    return s.CompanyProfile(
        id=company.id,
        name=company.name,
        siren=company.siren,
        description=company.description,
        profile_source=company.profile_source,
        departments=company.departments or [],
        skills=[s.Skill.model_validate(k) for k in repo.skills(company.id)],
        references=[s.CompanyReferenceOut.model_validate(r) for r in repo.references(company.id)],
        sectors=list(company.sectors or []),
        services=[sv.name for sv in profile.services(company.id)],
        intervention_departments=list(pref.departments or []),
        nationwide=pref.nationwide,
        onboarding_completed=company.onboarding_completed_at is not None,
        profile_version=company.profile_version,
    )


# --- recommandations --------------------------------------------------------------------


@router.get("/recommendations", response_model=s.RecommendationPage, tags=["discovery"])
def list_recommendations(
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    cursor: str | None = None,
    repo: DiscoveryRepository = Depends(get_repository),
) -> s.RecommendationPage:
    run = repo.latest_run()
    if run is None:
        return s.RecommendationPage(items=[], next_cursor=None, run=None)
    raw = decode_cursor(cursor)
    try:
        after = int(raw.removeprefix("rank:")) if raw else 0
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="curseur invalide") from exc
    rows = repo.recommendations(run.id, after_rank=after, limit=limit + 1)
    saved = repo.saved_tender_ids()
    judgments = repo.judgments()
    items = [to_item(r, t, saved, judgments) for r, t in rows[:limit]]
    next_cursor = encode_cursor(f"rank:{items[-1].rank}") if len(rows) > limit else None
    return s.RecommendationPage(items=items, next_cursor=next_cursor, run=run_info(run))


@router.get("/recommendations/{rec_id}", response_model=s.RecommendationDetail, tags=["discovery"])
def get_recommendation(
    rec_id: uuid.UUID, repo: DiscoveryRepository = Depends(get_repository)
) -> s.RecommendationDetail:
    found = repo.recommendation(rec_id)
    if found is None:
        raise HTTPException(status_code=404, detail="recommandation introuvable")
    rec, tender = found
    feedback = repo.feedback_for(rec.id)
    judgment, desired = repo.judgments().get(tender.id, (None, None))
    return s.RecommendationDetail(
        user_judgment=judgment,  # type: ignore[arg-type]
        user_desired_score=desired,
        id=rec.id,
        rank=rec.rank,
        score=score_of(rec),
        tender=s.TenderDetail.model_validate(tender),
        passage_count=len(rec.explanation.get("passages", [])),
        saved=tender.id in repo.saved_tender_ids(),
        explanation=s.Explanation.model_validate(rec.explanation),
        match_run_id=rec.match_run_id,
        feedback=feedback.label if feedback else None,  # type: ignore[arg-type]
        initial_rank=rec.initial_rank,
        initial_overall=rec.initial_score_overall,
        personalized_version=rec.personalized_version,
    )


def _execute_match(organization_id: uuid.UUID, company_id: uuid.UUID, run_id: uuid.UUID) -> None:
    """Tâche de fond : sa propre session (celle de la requête est fermée)."""
    try:
        with session_scope() as session:
            run = session.get(MatchRun, run_id)
            run_matching(session, organization_id, company_id, run=run)
            purge_old_runs(session, organization_id)
    except Exception:
        log.exception("Échec du matching %s", run_id)
        with session_scope() as session:
            run = session.get(MatchRun, run_id)
            if run is not None:
                run.status, run.finished_at = "failed", datetime.now(UTC)
        return
    # Retours appliqués pendant le matching : rattrapés sur le nouveau classement.
    # Un échec ici ne rend pas le matching (déjà réussi et enregistré) en échec.
    try:
        from backend.app.feedback_service import refresh_after_run

        refresh_after_run(organization_id, company_id, run_id)
    except Exception:
        log.exception("Rattrapage des retours après le matching %s en échec", run_id)


@router.post("/matches/run", response_model=s.MatchJob, status_code=202, tags=["discovery"])
def start_match(
    background: BackgroundTasks, repo: DiscoveryRepository = Depends(get_repository)
) -> s.MatchJob:
    company = require_company(repo)
    run = repo.create_run(company.id)
    repo.session.commit()
    background.add_task(_execute_match, repo.organization_id, company.id, run.id)
    return s.MatchJob(job_id=run.id, status="queued")


@router.get("/matches/{job_id}", response_model=s.MatchRunInfo, tags=["discovery"])
def match_status(
    job_id: uuid.UUID, repo: DiscoveryRepository = Depends(get_repository)
) -> s.MatchRunInfo:
    run = repo.run(job_id)
    if run is None:
        raise HTTPException(status_code=404, detail="exécution introuvable")
    return s.MatchRunInfo.model_validate(run)


# --- pipeline -----------------------------------------------------------------------------


def to_opportunity(saved: SavedOpportunity, tender: Tender) -> s.Opportunity:
    return s.Opportunity(
        id=saved.id,
        status=saved.status,  # type: ignore[arg-type]
        notes=saved.notes,
        created_at=saved.created_at,
        updated_at=saved.updated_at,
        tender=s.TenderSummary.model_validate(tender),
    )


@router.get("/opportunities", response_model=s.OpportunityPage, tags=["pipeline"])
def list_opportunities(
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    cursor: str | None = None,
    repo: DiscoveryRepository = Depends(get_repository),
) -> s.OpportunityPage:
    raw = decode_cursor(cursor)
    try:
        after = datetime.fromisoformat(raw) if raw else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="curseur invalide") from exc
    rows = repo.saved(after=after, limit=limit + 1)
    items = [to_opportunity(o, t) for o, t in rows[:limit]]
    next_cursor = encode_cursor(items[-1].created_at.isoformat()) if len(rows) > limit else None
    return s.OpportunityPage(items=items, next_cursor=next_cursor)


@router.post(
    "/opportunities/{tender_id}/save",
    response_model=s.Opportunity,
    status_code=201,
    tags=["pipeline"],
    responses={200: {"model": s.Opportunity, "description": "Déjà dans le pipeline"}},
)
def save_opportunity(
    tender_id: uuid.UUID,
    response: Response,
    body: s.SaveRequest | None = None,
    repo: DiscoveryRepository = Depends(get_repository),
) -> s.Opportunity:
    tender = repo.tender(tender_id)
    if tender is None:
        raise HTTPException(status_code=404, detail="marché introuvable")
    body = body or s.SaveRequest()
    saved, created = repo.save_tender(tender_id, body.status, body.notes)
    if not created:
        response.status_code = 200
    return to_opportunity(saved, tender)


@router.patch("/opportunities/{saved_id}", response_model=s.Opportunity, tags=["pipeline"])
def update_opportunity(
    saved_id: uuid.UUID,
    body: s.OpportunityUpdate,
    repo: DiscoveryRepository = Depends(get_repository),
) -> s.Opportunity:
    saved = repo.saved_one(saved_id)
    if saved is None:
        raise HTTPException(status_code=404, detail="opportunité introuvable")
    if body.status is not None:
        saved.status = body.status
    if "notes" in body.model_fields_set:
        saved.notes = body.notes
    repo.session.flush()
    repo.session.refresh(saved)
    tender = repo.tender(saved.tender_id)
    assert tender is not None  # noqa: S101 — clé étrangère
    return to_opportunity(saved, tender)


# --- marchés (publics) --------------------------------------------------------------------


@router.get("/tenders/{tender_id}", response_model=s.TenderDetail, tags=["tenders"])
def get_tender(
    tender_id: uuid.UUID, repo: DiscoveryRepository = Depends(get_repository)
) -> s.TenderDetail:
    tender = repo.tender(tender_id)
    if tender is None:
        raise HTTPException(status_code=404, detail="marché introuvable")
    return s.TenderDetail.model_validate(tender)


# --- tableau de bord ----------------------------------------------------------------------


@router.get("/dashboard", response_model=s.DashboardOut, tags=["discovery"])
def dashboard(repo: DiscoveryRepository = Depends(get_repository)) -> s.DashboardOut:
    company = require_company(repo)
    now = datetime.now(UTC)
    stats = repo.corpus_stats(now)
    run = repo.latest_run()
    rows = repo.recommendations(run.id, after_rank=0, limit=MAX_LIMIT) if run else []
    saved = repo.saved_tender_ids()
    items = [to_item(r, t, saved, repo.judgments()) for r, t in rows]
    soon = now + timedelta(days=14)
    upcoming = sorted(
        (
            i
            for i in items
            if i.tender.deadline_at
            and now < i.tender.deadline_at <= soon
            and i.user_judgment != "not_relevant"  # écarté par l'entreprise
        ),
        key=lambda i: i.tender.deadline_at,  # type: ignore[arg-type,return-value]
    )
    top = items[:10]
    amounts = [i.tender.estimated_amount_eur for i in top]
    return s.DashboardOut(
        company_name=company.name,
        open_calls=stats["open_calls"],
        new_last_7_days=stats["new_last_7_days"],
        recommendations=len(items),
        priority=sum(1 for i in items if i.score.overall >= PRIORITY_THRESHOLD),
        priority_threshold=PRIORITY_THRESHOLD,
        saved=len(saved),
        amounts_top=s.AmountSummary(
            total_eur=sum(a for a in amounts if a is not None),
            with_amount=sum(1 for a in amounts if a is not None),
            without_amount=sum(1 for a in amounts if a is None),
        ),
        upcoming_deadlines=upcoming[:5],
        top=top[:5],
        run=run_info(run),
        data_window=s.DataWindow(
            first_published=stats["first_published"],
            last_published=stats["last_published"],
            last_collected_at=stats["last_collected_at"],
            tenders=stats["tenders"],
        ),
    )
