"""Lecture et écriture du modèle personnalisé d'une entreprise (`personalized_models`).

Si le modèle global a changé depuis (réentraînement, retour arrière), le modèle
personnalisé est reconstruit par rejeu des retours actifs sur le nouveau modèle
global : les retours ne sont jamais perdus, et jamais appliqués deux fois.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.ranking import personalization as pz
from ai.ranking import registry
from ai.ranking.model import RankingModel
from storage.database.models import FeedbackEvent, PersonalizedModel


def active_events(session: Session, organization_id: uuid.UUID, company_id: uuid.UUID):
    """Retours appliqués et non annulés, dans l'ordre de réception."""
    rows = session.scalars(
        select(FeedbackEvent)
        .where(
            FeedbackEvent.organization_id == organization_id,
            FeedbackEvent.company_id == company_id,
            FeedbackEvent.status == "applied",
            FeedbackEvent.undone_at.is_(None),
        )
        # Ordre d'application réel (un retour relancé s'applique après d'autres)
        .order_by(FeedbackEvent.applied_at, FeedbackEvent.received_at, FeedbackEvent.id)
    ).all()
    return [
        (r.features, r.training_label, r.learned_features or [])
        for r in rows
        if r.features is not None
    ]


def row_for(
    session: Session, organization_id: uuid.UUID, company_id: uuid.UUID, *, lock: bool = False
) -> PersonalizedModel | None:
    stmt = select(PersonalizedModel).where(
        PersonalizedModel.organization_id == organization_id,
        PersonalizedModel.company_id == company_id,
    )
    return session.scalar(stmt.with_for_update() if lock else stmt)


def save(
    session: Session,
    organization_id: uuid.UUID,
    company_id: uuid.UUID,
    model: RankingModel,
    global_version: str,
    row: PersonalizedModel | None,
) -> PersonalizedModel:
    state = pz.state_of(model)
    if row is None:
        row = PersonalizedModel(
            organization_id=organization_id, company_id=company_id, version=0, updates=0
        )
        session.add(row)
    row.global_version = global_version
    row.coef, row.intercept, row.t = state.coef, state.intercept, state.t
    row.version = (row.version or 0) + 1
    row.updates = (row.updates or 0) + 1
    session.flush()
    return row


def load(
    session: Session,
    organization_id: uuid.UUID,
    company_id: uuid.UUID,
    global_model: RankingModel | None = None,
    *,
    lock: bool = False,
    persist: bool = False,
) -> tuple[RankingModel | None, PersonalizedModel | None]:
    """(modèle à utiliser pour cette entreprise, ligne personnalisée éventuelle).

    Lecture seule par défaut : si le modèle global a changé, le modèle personnalisé
    est reconstruit **en mémoire**. Seuls les chemins qui tiennent le verrou de
    l'entreprise (traitement et annulation d'un retour) le persistent (`persist`)."""
    global_model = global_model or registry.active_model(session)
    if global_model is None:
        return None, None
    row = row_for(session, organization_id, company_id, lock=lock)
    if row is None:
        return global_model, None
    label = f"{global_model.meta.version}+org-v{row.version}"
    if row.global_version != global_model.meta.version:
        model = pz.replay(global_model, active_events(session, organization_id, company_id), label)
        if persist:
            row = save(session, organization_id, company_id, model, global_model.meta.version, row)
            model.meta.version = f"{global_model.meta.version}+org-v{row.version}"
        return model, row
    state = pz.State(coef=list(row.coef), intercept=row.intercept, t=row.t)
    return pz.personalized(global_model, state, label), row


def user_judgments(
    session: Session, organization_id: uuid.UUID, company_id: uuid.UUID
) -> dict[str, int]:
    """Jugement explicite courant par avis : 0 « écarté », 1 « jugé pertinent »."""
    rows = session.execute(
        select(FeedbackEvent.tender_id, FeedbackEvent.training_label)
        .where(
            FeedbackEvent.organization_id == organization_id,
            FeedbackEvent.company_id == company_id,
            FeedbackEvent.undone_at.is_(None),
            FeedbackEvent.status.in_(("applied", "ignored")),
        )
        .order_by(FeedbackEvent.received_at, FeedbackEvent.id)
    ).all()
    return pz.effective_judgments((str(t), label) for t, label in rows)
