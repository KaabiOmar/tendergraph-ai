"""Routes de la boucle de retour (§12.3.1) et flux d'événements (SSE)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import AsyncIterator

import numpy as np
import psycopg
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.ranking import personal_store
from backend.app import feedback_service as fs
from backend.app import schemas as s
from backend.app.auth import SESSION_COOKIE, AuthContext, resolve_session
from backend.app.deps import current_auth, get_session
from storage.database.models import FeedbackEvent, Recommendation
from storage.database.session import database_url, session_scope

log = logging.getLogger("tendergraph.feedback")

_PROBLEM = {"content": {"application/problem+json": {}}}
router = APIRouter(
    prefix="/api/v1",
    tags=["feedback"],
    responses={401: _PROBLEM, 404: _PROBLEM, 409: _PROBLEM, 422: _PROBLEM, 429: _PROBLEM},
)
HEARTBEAT_S = 15.0


def to_out(ev: FeedbackEvent) -> s.FeedbackOut:
    return s.FeedbackOut(
        id=ev.id,
        recommendation_id=ev.recommendation_id,
        tender_id=ev.tender_id,
        label=ev.label,  # type: ignore[arg-type]
        desired_score=ev.desired_score,
        training_label=ev.training_label,
        reason_codes=list(ev.reason_codes or []),
        comment=ev.comment,
        status=ev.status,  # type: ignore[arg-type]
        detail=ev.detail,
        initial_score=ev.initial_score,
        global_model_version=ev.global_model_version,
        personalized_version_before=ev.personalized_version_before,
        personalized_version_after=ev.personalized_version_after,
        latency_ms=ev.latency_ms,
        changes=[s.ScoreChange(**c) for c in (ev.changes or [])],
        created_at=ev.created_at,
        applied_at=ev.applied_at,
        undone_at=ev.undone_at,
    )


def _owned(db: Session, org: uuid.UUID, feedback_id: uuid.UUID) -> FeedbackEvent:
    ev = db.scalar(
        select(FeedbackEvent).where(
            FeedbackEvent.id == feedback_id, FeedbackEvent.organization_id == org
        )
    )
    if ev is None:
        raise HTTPException(status_code=404, detail="retour introuvable")
    return ev


@router.post("/feedback", response_model=s.FeedbackOut, status_code=202)
def post_feedback(
    body: s.FeedbackRequest,
    background: BackgroundTasks,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> s.FeedbackOut:
    """Accusé de réception immédiat (`received`) ; le nouveau classement suit par le
    flux `/recommendations/events` ou `GET /feedback/{id}`."""
    try:
        ev, created = fs.record(
            db,
            organization_id=auth.organization_id,
            user_id=auth.user_id,
            recommendation_id=body.recommendation_id,
            label=body.label,
            desired_score=body.desired_score,
            reason_codes=list(body.reason_codes),
            comment=body.comment,
            idempotency_key=body.idempotency_key,
        )
    except fs.FeedbackRejectedError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    db.commit()  # le retour et son événement d'outbox existent avant le traitement
    if created or ev.status == "received":
        background.add_task(fs.process, ev.id)
    return to_out(ev)


@router.get("/feedback", response_model=s.FeedbackPage)
def list_feedback(
    recommendation_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> s.FeedbackPage:
    """Historique des retours de l'organisation (le plus récent en premier)."""
    query = select(FeedbackEvent).where(FeedbackEvent.organization_id == auth.organization_id)
    if recommendation_id is not None:
        rec = db.scalar(
            select(Recommendation).where(
                Recommendation.id == recommendation_id,
                Recommendation.organization_id == auth.organization_id,
            )
        )
        if rec is None:
            raise HTTPException(status_code=404, detail="recommandation introuvable")
        query = query.where(FeedbackEvent.tender_id == rec.tender_id)
    rows = db.scalars(query.order_by(FeedbackEvent.created_at.desc()).limit(limit)).all()
    return s.FeedbackPage(items=[to_out(r) for r in rows])


@router.get("/feedback/{feedback_id}", response_model=s.FeedbackOut)
def get_feedback(
    feedback_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> s.FeedbackOut:
    return to_out(_owned(db, auth.organization_id, feedback_id))


@router.post("/feedback/{feedback_id}/undo", response_model=s.FeedbackOut)
def undo_feedback(
    feedback_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> s.FeedbackOut:
    """Annule un retour : le modèle personnalisé est reconstruit par rejeu des
    retours restants depuis le modèle global, puis le classement est recalculé."""
    try:
        ev = fs.undo(db, auth.organization_id, feedback_id)
    except fs.FeedbackRejectedError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    out = to_out(ev)
    db.commit()  # l'annulation est enregistrée (et notifiée) avant la réponse
    return out


@router.post("/feedback/{feedback_id}/retry", response_model=s.FeedbackOut, status_code=202)
def retry_feedback(
    feedback_id: uuid.UUID,
    background: BackgroundTasks,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> s.FeedbackOut:
    """Relance idempotente d'un retour en échec (jamais appliqué deux fois)."""
    ev = _owned(db, auth.organization_id, feedback_id)
    if ev.status == "failed":
        ev.status, ev.detail = "received", None
        db.commit()
    if ev.status == "received":
        background.add_task(fs.process, ev.id)
    return to_out(ev)


@router.get("/recommendations/{rec_id}/explanation", response_model=s.ExplanationOut)
def explanation(
    rec_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> s.ExplanationOut:
    """Contributions du modèle qui calcule le score courant (personnalisé ou global)."""
    rec = db.scalar(
        select(Recommendation).where(
            Recommendation.id == rec_id, Recommendation.organization_id == auth.organization_id
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="recommandation introuvable")
    if rec.features is None:
        return s.ExplanationOut(
            recommendation_id=rec.id,
            global_model_version=None,
            personalized_version=None,
            relevance=None,
            initial_relevance=None,
            contributions=[],
        )
    model, row = personal_store.load(db, auth.organization_id, rec.company_id)
    x = np.asarray(rec.features, dtype=np.float64)
    return s.ExplanationOut(
        recommendation_id=rec.id,
        global_model_version=model.meta.version.split("+")[0] if model else None,
        personalized_version=row.version if row else None,
        relevance=round(100 * float(model.predict_proba(x.reshape(1, -1))[0]), 1)
        if model
        else None,
        initial_relevance=round(100 * rec.initial_score_skills, 1)
        if rec.initial_score_skills is not None
        else None,
        contributions=[s.FeatureContribution(**c) for c in model.contributions(x)] if model else [],
    )


class _Broker:
    """Une seule connexion LISTEN par processus, distribuée aux flux ouverts.

    Chaque onglet ne coûte qu'une file en mémoire, jamais une connexion à la base."""

    def __init__(self) -> None:
        self._subscribers: dict[int, tuple[str, asyncio.Queue]] = {}
        self._task: asyncio.Task | None = None

    def subscribe(self, org: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subscribers[id(queue)] = (org, queue)
        loop = asyncio.get_running_loop()
        # Recréée si elle est finie, ou si elle appartient à une boucle d'événements
        # précédente (redémarrage de l'application, tests)
        if self._task is None or self._task.done() or self._task.get_loop() is not loop:
            self._task = loop.create_task(self._listen())
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.pop(id(queue), None)

    async def _listen(self) -> None:
        conninfo = database_url().replace("postgresql+psycopg://", "postgresql://", 1)
        while self._subscribers:
            try:
                async with await psycopg.AsyncConnection.connect(conninfo, autocommit=True) as conn:
                    await conn.execute(f"LISTEN {fs.NOTIFY_CHANNEL}")
                    async for note in conn.notifies(timeout=HEARTBEAT_S):
                        self._dispatch(note.payload)
                        if not self._subscribers:
                            return
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Écoute des retours interrompue : reconnexion")
                await asyncio.sleep(2)

    def _dispatch(self, raw: str) -> None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return
        org = payload.pop("organization_id", None)
        for subscriber_org, queue in list(self._subscribers.values()):
            if subscriber_org == org:  # isolation : seulement sa propre organisation
                with contextlib.suppress(asyncio.QueueFull):
                    queue.put_nowait(payload)


_broker = _Broker()


def _authenticate(token: str | None) -> AuthContext:
    """Session courte, fermée avant l'ouverture du flux (pas de connexion retenue)."""
    with session_scope() as db:
        ctx = resolve_session(db, token)
    if ctx is None:
        raise HTTPException(status_code=401, detail="authentification requise")
    return ctx


@router.get(
    "/recommendations/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def events(request: Request):
    """Flux SSE des retours traités de l'organisation (`event: feedback`)."""
    ctx = await run_in_threadpool(_authenticate, request.cookies.get(SESSION_COOKIE))
    queue = _broker.subscribe(str(ctx.organization_id))

    async def stream() -> AsyncIterator[str]:
        try:
            yield "retry: 2000\n: connecté\n\n"
            while not await request.is_disconnected():
                try:
                    payload = await asyncio.wait_for(queue.get(), HEARTBEAT_S)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"event: feedback\ndata: {json.dumps(payload)}\n\n"
        finally:
            _broker.unsubscribe(queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        # no-transform : un proxy (Next.js, nginx) ne doit pas compresser le flux, ce qui
        # le retiendrait jusqu'à la fin (mesuré : 10 octets reçus avec gzip)
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )
