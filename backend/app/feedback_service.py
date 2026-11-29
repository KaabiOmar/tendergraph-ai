"""Boucle de retour quasi instantanée (§8.4.2).

Chemin interactif, sans Kafka ni Spark ni appel LLM :

1. `record` (requête HTTP) : valide, enregistre le retour (score initial, note,
   motifs, caractéristiques, versions) et l'événement `feedback.received` dans
   l'outbox, **dans la même transaction**. Idempotent par `idempotency_key`.
2. `process` (tâche de fond, juste après la réponse) : sous verrou de l'entreprise,
   applique `partial_fit` une seule fois sur le modèle personnalisé, recalcule le
   score des recommandations préindexées de la dernière exécution, persiste,
   écrit `ranking.updated` dans l'outbox, puis notifie (`pg_notify`) le flux SSE.
3. `undo` : annule un retour en rejouant les retours actifs depuis le modèle global.

Les retours d'une entreprise ne touchent que son modèle personnalisé.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ai.matching.scoring import model_score
from ai.ranking import personal_store, registry
from ai.ranking import personalization as pz
from ai.ranking.model import RankingModel
from storage.database.models import (
    Company,
    FeedbackEvent,
    MatchRun,
    OutboxEvent,
    Recommendation,
    Tender,
)
from storage.database.session import session_scope

log = logging.getLogger("tendergraph.feedback")

NOTIFY_CHANNEL = "tg_ranking"
SCHEMA_VERSION = "1.0"
MAX_FEEDBACK_PER_MINUTE = 30
MAX_CHANGES = 20


class FeedbackRejectedError(ValueError):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


# --- événements --------------------------------------------------------------------------


def outbox(session: Session, topic: str, org: uuid.UUID, company: uuid.UUID, payload: dict) -> None:
    event_id = uuid.uuid4()
    session.add(
        OutboxEvent(
            id=event_id,
            topic=topic,
            key=f"{org}:{company}",
            payload={
                "event_id": str(event_id),
                "schema_version": SCHEMA_VERSION,
                "timestamp": datetime.now(UTC).isoformat(),
                "organization_id": str(org),
                "company_id": str(company),
                **payload,
            },
        )
    )


def notify(session: Session, payload: dict[str, Any]) -> None:
    """Prévient les flux SSE (tous processus) ; envoyé au commit de la transaction."""
    session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": NOTIFY_CHANNEL, "payload": json.dumps(payload, default=str)},
    )


def _event_summary(ev: FeedbackEvent) -> dict[str, Any]:
    return {
        "organization_id": str(ev.organization_id),
        "feedback_id": str(ev.id),
        "recommendation_id": str(ev.recommendation_id) if ev.recommendation_id else None,
        "status": ev.status,
        "personalized_version": ev.personalized_version_after,
        "latency_ms": ev.latency_ms,
    }


# --- 1. enregistrement -------------------------------------------------------------------


def record(
    session: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    recommendation_id: uuid.UUID,
    label: str | None,
    desired_score: int | None,
    reason_codes: list[str],
    comment: str | None,
    idempotency_key: str,
) -> tuple[FeedbackEvent, bool]:
    """(retour, créé). Un même `idempotency_key` renvoie le retour déjà enregistré."""
    existing = session.scalar(
        select(FeedbackEvent).where(
            FeedbackEvent.organization_id == organization_id,
            FeedbackEvent.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.recommendation_id != recommendation_id:
            raise FeedbackRejectedError(409, "clé d'idempotence déjà utilisée pour un autre retour")
        return existing, False
    if label is None and desired_score is None:
        raise FeedbackRejectedError(422, "indiquer un avis (pertinent / non pertinent) ou une note")
    rec = session.scalar(
        select(Recommendation).where(
            Recommendation.id == recommendation_id,
            Recommendation.organization_id == organization_id,
        )
    )
    if rec is None:
        raise FeedbackRejectedError(404, "recommandation introuvable")
    since = datetime.now(UTC) - timedelta(minutes=1)
    recent = session.scalar(
        select(func.count())
        .select_from(FeedbackEvent)
        .where(FeedbackEvent.company_id == rec.company_id, FeedbackEvent.created_at > since)
    )
    if (recent or 0) >= MAX_FEEDBACK_PER_MINUTE:
        raise FeedbackRejectedError(429, "trop de retours en une minute : réessayer plus tard")
    company = session.get(Company, rec.company_id)
    row = personal_store.row_for(session, organization_id, rec.company_id)
    global_row = registry.active_row(session)
    ev = FeedbackEvent(
        organization_id=organization_id,
        company_id=rec.company_id,
        recommendation_id=rec.id,
        tender_id=rec.tender_id,
        user_id=user_id,
        idempotency_key=idempotency_key,
        label=label,
        desired_score=desired_score,
        training_label=pz.training_label(label, desired_score),
        reason_codes=reason_codes,
        comment=comment,
        initial_score=rec.score_overall,
        features=list(rec.features) if rec.features is not None else None,
        global_model_version=global_row.version if global_row else None,
        personalized_version_before=row.version if row else None,
        status="received",
        received_at=datetime.now(UTC),
        changes=[],
    )
    try:
        with session.begin_nested():  # point de sauvegarde : course sur la clé d'idempotence
            session.add(ev)
            session.flush()
    except IntegrityError:
        existing = session.scalar(
            select(FeedbackEvent).where(
                FeedbackEvent.organization_id == organization_id,
                FeedbackEvent.idempotency_key == idempotency_key,
            )
        )
        if existing is None or existing.recommendation_id != recommendation_id:
            raise FeedbackRejectedError(409, "clé d'idempotence déjà utilisée") from None
        return existing, False
    outbox(
        session,
        "feedback.received",
        organization_id,
        rec.company_id,
        {
            # Ni commentaire libre ni donnée privée brute dans le flux (§7.2.1)
            "feedback_id": str(ev.id),
            "recommendation_id": str(rec.id),
            "tender_id": str(rec.tender_id),
            "label": label,
            "desired_score": desired_score,
            "training_label": ev.training_label,
            "reason_codes": reason_codes,
            "profile_version": company.profile_version if company else None,
            "model_version": ev.global_model_version,
            "personalized_version": ev.personalized_version_before,
        },
    )
    return ev, True


# --- 2. application ----------------------------------------------------------------------


def latest_run(session: Session, org: uuid.UUID, company: uuid.UUID) -> MatchRun | None:
    return session.scalar(
        select(MatchRun)
        .where(
            MatchRun.organization_id == org,
            MatchRun.company_id == company,
            MatchRun.status == "succeeded",
        )
        .order_by(MatchRun.finished_at.desc())
    )


def rescore(
    session: Session,
    org: uuid.UUID,
    company: uuid.UUID,
    model: RankingModel,
    personal_version: int | None,
    focus: uuid.UUID | None = None,
    pending_judgment: tuple[uuid.UUID, int] | None = None,
) -> list[dict[str, Any]]:
    """Recalcule les scores et rangs des recommandations préindexées de la dernière
    exécution avec `model` ; renvoie les changements (le plus fort en premier)."""
    run = latest_run(session, org, company)
    if run is None:
        return []
    rows = session.execute(
        select(Recommendation, Tender.title)
        .join(Tender, Tender.id == Recommendation.tender_id)
        .where(
            Recommendation.organization_id == org,
            Recommendation.match_run_id == run.id,
            Recommendation.features.is_not(None),
        )
    ).all()
    if not rows:
        return []
    recs = [r for r, _ in rows]
    titles = {r.id: t for r, t in rows}
    x = np.asarray([r.features for r in recs], dtype=np.float64)
    proba = model.predict_proba(x)
    before = {r.id: (r.score_overall, r.rank) for r in recs}
    scored = []
    for rec, p in zip(recs, proba, strict=True):
        score = model_score(float(p), rec.score_geography, rec.score_deadline)
        rec.score_skills, rec.score_overall = score.skills, score.overall
        rec.personalized_version = personal_version
        explanation = dict(rec.explanation or {})
        if explanation.get("model") is not None:
            explanation["model"] = {
                **explanation["model"],
                "version": model.meta.version,
                "relevance": round(100 * score.skills, 1),
                "contributions": model.contributions(np.asarray(rec.features)),
            }
            rec.explanation = explanation
        scored.append(rec)
    # Rang courant : score du modèle, sauf les avis que l'utilisateur a écartés, placés
    # après les autres (son jugement explicite, distinct du score prédit)
    judged = personal_store.user_judgments(session, org, company)
    if pending_judgment is not None:  # retour en cours, pas encore marqué « appliqué »
        judged[str(pending_judgment[0])] = pending_judgment[1]
    scored.sort(
        key=lambda r: (
            judged.get(str(r.tender_id)) == 0,
            -r.score_overall,
            r.initial_rank or r.rank,
        )
    )
    for rank, rec in enumerate(scored, start=1):
        rec.rank = rank
    session.flush()
    changes = []
    for rec in scored:
        old_overall, old_rank = before[rec.id]
        if rec.id == focus or abs(rec.score_overall - old_overall) > 5e-4 or rec.rank != old_rank:
            changes.append(
                {
                    "recommendation_id": str(rec.id),
                    "tender_title": titles[rec.id],
                    "old_overall": round(old_overall, 4),
                    "new_overall": round(rec.score_overall, 4),
                    "old_rank": old_rank,
                    "new_rank": rec.rank,
                }
            )
    changes.sort(
        key=lambda c: (
            c["recommendation_id"] != str(focus),
            -abs(c["new_overall"] - c["old_overall"]),
        )
    )
    return changes[:MAX_CHANGES]


def _lock_company(session: Session, org: uuid.UUID, company: uuid.UUID) -> None:
    """Un seul traitement de retour à la fois par entreprise (verrou de ligne)."""
    session.scalar(
        select(Company.id)
        .where(Company.id == company, Company.organization_id == org)
        .with_for_update()
    )


def process(feedback_id: uuid.UUID) -> None:
    """Applique un retour (tâche de fond). Idempotent : un retour déjà traité n'est
    jamais réappliqué."""
    try:
        with session_scope() as session:
            ev = session.get(FeedbackEvent, feedback_id)
            if ev is None:
                return
            _lock_company(session, ev.organization_id, ev.company_id)
            session.refresh(ev, with_for_update=True)
            if ev.status != "received":
                return
            _apply(session, ev)
            notify(session, _event_summary(ev))
    except Exception as exc:
        log.exception("Échec du traitement du retour %s", feedback_id)
        with session_scope() as session:
            # Mise à jour conditionnelle : ne jamais écraser un retour qu'un autre
            # traitement concurrent vient d'appliquer
            updated = session.execute(
                update(FeedbackEvent)
                .where(FeedbackEvent.id == feedback_id, FeedbackEvent.status == "received")
                .values(status="failed", detail=f"{type(exc).__name__}: {exc}"[:500])
            )
            if updated.rowcount:
                ev = session.get(FeedbackEvent, feedback_id)
                if ev is not None:
                    notify(session, _event_summary(ev))


def _finish(ev: FeedbackEvent, status: str, detail: str | None = None) -> None:
    now = datetime.now(UTC)
    ev.status, ev.detail, ev.applied_at = status, detail, now
    ev.latency_ms = round((now - ev.received_at).total_seconds() * 1000, 1)


def _apply(session: Session, ev: FeedbackEvent) -> None:
    if ev.training_label is None:
        reason = (
            "note dans la zone incertaine (41 à 59) : conservée, sans apprentissage"
            if ev.desired_score is not None and ev.label is None
            else "avis et note contradictoires : conservés, sans apprentissage"
        )
        return _finish(ev, "ignored", reason)
    if ev.features is None:
        return _finish(ev, "ignored", "caractéristiques indisponibles : relancer le matching")
    duplicate = session.scalar(
        select(FeedbackEvent.id).where(
            FeedbackEvent.company_id == ev.company_id,
            FeedbackEvent.tender_id == ev.tender_id,
            FeedbackEvent.training_label == ev.training_label,
            FeedbackEvent.status == "applied",
            FeedbackEvent.undone_at.is_(None),
            FeedbackEvent.id != ev.id,
        )
    )
    if duplicate is not None:
        return _finish(ev, "ignored", "même retour déjà appliqué sur cet avis")
    global_model = registry.active_model(session)
    if global_model is None:
        return _finish(ev, "ignored", "aucun modèle de classement actif")
    model, row = personal_store.load(
        session, ev.organization_id, ev.company_id, global_model, lock=True, persist=True
    )
    if row is None:  # premier retour : copie du modèle global
        model = pz.personalized(global_model, None, global_model.meta.version)
    run = latest_run(session, ev.organization_id, ev.company_id)
    candidates = (
        session.scalars(
            select(Recommendation.features).where(
                Recommendation.match_run_id == run.id, Recommendation.features.is_not(None)
            )
        ).all()
        if run
        else []
    )
    ev.learned_features = pz.learnable_features(
        pz.varying_features(model, np.asarray(candidates, dtype=np.float64)) if candidates else [],
        ev.reason_codes or [],
    )
    if not ev.learned_features:
        # Rien à apprendre, mais le jugement explicite s'applique à cet avis
        model.meta.version = (
            f"{global_model.meta.version}+org-v{row.version}" if row else global_model.meta.version
        )
        ev.changes = rescore(
            session,
            ev.organization_id,
            ev.company_id,
            model,
            row.version if row else None,
            ev.recommendation_id,
            (ev.tender_id, ev.training_label),
        )
        return _finish(
            ev, "ignored", "aucune caractéristique ne correspond aux motifs : rien à apprendre"
        )
    pz.learn(model, ev.features, ev.training_label, ev.learned_features)
    row = personal_store.save(
        session, ev.organization_id, ev.company_id, model, global_model.meta.version, row
    )
    model.meta.version = f"{global_model.meta.version}+org-v{row.version}"
    ev.personalized_version_after = row.version
    ev.changes = rescore(
        session,
        ev.organization_id,
        ev.company_id,
        model,
        row.version,
        ev.recommendation_id,
        (ev.tender_id, ev.training_label),
    )
    _finish(ev, "applied")
    _ranking_updated(session, ev, "feedback")


def _ranking_updated(session: Session, ev: FeedbackEvent, cause: str) -> None:
    outbox(
        session,
        "ranking.updated",
        ev.organization_id,
        ev.company_id,
        {
            "cause": cause,
            "feedback_id": str(ev.id),
            "model_version": ev.global_model_version,
            "personalized_version": ev.personalized_version_after,
            "changed": len(ev.changes or []),
            "latency_ms": ev.latency_ms,
        },
    )


# --- 3. annulation -----------------------------------------------------------------------


def undo(session: Session, org: uuid.UUID, feedback_id: uuid.UUID) -> FeedbackEvent:
    ev = session.scalar(
        select(FeedbackEvent).where(
            FeedbackEvent.id == feedback_id, FeedbackEvent.organization_id == org
        )
    )
    if ev is None:
        raise FeedbackRejectedError(404, "retour introuvable")
    _lock_company(session, org, ev.company_id)
    session.refresh(ev, with_for_update=True)
    if ev.undone_at is not None:
        return ev  # idempotent
    if ev.status == "received":
        raise FeedbackRejectedError(409, "retour en cours de traitement : réessayer")
    started = datetime.now(UTC)
    was_applied = ev.status == "applied"
    # Même « ignoré », un jugement explicite a pu déplacer l'avis : on recalcule aussi
    had_judgment = ev.training_label is not None
    ev.undone_at, ev.status = started, "undone"
    session.flush()
    global_model = registry.active_model(session)
    if global_model is not None and (was_applied or had_judgment):
        if was_applied:
            row = personal_store.row_for(session, org, ev.company_id, lock=True)
            model = pz.replay(
                global_model,
                personal_store.active_events(session, org, ev.company_id),
                global_model.meta.version,
            )
            row = personal_store.save(
                session, org, ev.company_id, model, global_model.meta.version, row
            )
        else:  # rien n'avait été appris : même modèle, seul l'ordre change
            model, row = personal_store.load(
                session, org, ev.company_id, global_model, lock=True, persist=True
            )
            if row is None:  # pas de modèle personnalisé : copie, jamais l'objet global
                model = pz.personalized(global_model, None, global_model.meta.version)
        version = row.version if row else None
        model.meta.version = (
            f"{global_model.meta.version}+org-v{version}" if version else global_model.meta.version
        )
        ev.changes = rescore(session, org, ev.company_id, model, version, ev.recommendation_id)
        ev.personalized_version_after = version
        ev.latency_ms = round((datetime.now(UTC) - started).total_seconds() * 1000, 1)
        _ranking_updated(session, ev, "undo")
    notify(session, _event_summary(ev))
    return ev


def retry_stuck(older_than_s: float = 10.0) -> int:
    """Retraite les retours restés « received » (arrêt du processus pendant le
    traitement). Appelé au démarrage de l'API et sur demande."""
    with session_scope() as session:
        ids = session.scalars(
            select(FeedbackEvent.id).where(
                FeedbackEvent.status == "received",
                FeedbackEvent.received_at < datetime.now(UTC) - timedelta(seconds=older_than_s),
            )
        ).all()
    for fid in ids:
        process(fid)
    return len(ids)


def refresh_after_run(org: uuid.UUID, company: uuid.UUID, run_id: uuid.UUID) -> None:
    """Après un matching : si un retour a été appliqué pendant son exécution, le
    nouveau classement est recalculé avec le modèle personnalisé à jour."""
    with session_scope() as session:
        _lock_company(session, org, company)
        run = session.get(MatchRun, run_id)
        latest = latest_run(session, org, company)
        if run is None or latest is None or latest.id != run.id:
            return
        model, row = personal_store.load(session, org, company, lock=True, persist=True)
        if model is None or row is None:
            return
        used = session.scalar(
            select(func.max(Recommendation.personalized_version)).where(
                Recommendation.match_run_id == run.id
            )
        )
        if used != row.version:
            rescore(session, org, company, model, row.version)
