"""Annotation du classement (évaluation humaine). Une campagne est propre à une
organisation : tout membre peut juger, chacun une note par avis."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.app import annotation_service as svc
from backend.app.auth import AuthContext
from backend.app.deps import current_auth, get_session

router = APIRouter(prefix="/api/v1/annotation", tags=["annotation"])


class CampaignOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    items: int
    my_judgments: int
    judgments: int
    annotators: int
    companies: int | None = None
    depth: int | None = None
    can_view_report: bool = Field(
        default=False,
        description="Résultats réservés aux responsables : pendant la campagne, ils trahiraient "
        "l'issue des avis jugés",
    )


class ItemOut(BaseModel):
    id: uuid.UUID
    position: int
    company_label: str = Field(description="Entreprise anonymisée (jamais son nom)")
    profile: list[dict[str, Any]] = Field(description="Marchés remportés auparavant")
    notice: dict[str, Any] = Field(description="Avis à juger")


class TaskOut(BaseModel):
    campaign: CampaignOut
    item: ItemOut | None = Field(description="None : tout est jugé")
    my_grade: int | None
    my_comment: str | None


class JudgmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grade: int = Field(
        ge=0, le=3, description="0 hors sujet, 1 adjacent, 2 pertinent, 3 cœur de métier"
    )
    comment: str | None = Field(default=None, max_length=2000)


class MethodMetrics(BaseModel):
    label: str
    companies: int
    p_at_5: float = Field(alias="P@5")
    p_at_10: float = Field(alias="P@10")
    mrr: float = Field(alias="MRR")
    ndcg_at_10: float = Field(alias="nDCG@10")
    model_config = ConfigDict(populate_by_name=True)


class Agreement(BaseModel):
    items: int
    exact: float | None
    within_one: float | None
    relevant_agreement: float | None
    weighted_kappa: float | None


class LlmReport(BaseModel):
    model: str
    rubric_version: str
    judged_items: int
    methods: dict[str, MethodMetrics]
    won_judged: int
    won_judged_relevant: int
    agreement_with_humans: Agreement | None = Field(
        description="Sur les avis notés par des humains et par le LLM"
    )


class ReportOut(BaseModel):
    items: int
    judged_items: int
    annotators: int
    methods: dict[str, MethodMetrics]
    agreement: Agreement | None
    won_judged: int = Field(description="Avis jugés que l'entreprise a réellement remportés")
    won_judged_relevant: int = Field(description="… dont jugés pertinents (note ≥ 2)")
    llm: LlmReport | None = Field(
        default=None,
        description="Notes d'un LLM juge, mesurées à part (jamais mêlées aux notes humaines)",
    )


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except svc.AnnotationError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.get("/campaigns", response_model=list[CampaignOut])
def list_campaigns(auth: AuthContext = Depends(current_auth), db: Session = Depends(get_session)):
    campaigns = svc.campaigns(db, auth.organization_id, auth.user_id)
    return [{**c, "can_view_report": auth.can_write} for c in campaigns]


@router.get("/campaigns/{campaign_id}/task", response_model=TaskOut)
def next_task(
    campaign_id: uuid.UUID,
    item_id: uuid.UUID | None = None,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
):
    """Prochain avis non jugé par moi (ou `item_id` pour revenir sur une note)."""
    return _call(svc.task, db, auth.organization_id, campaign_id, auth.user_id, item_id)


@router.put("/items/{item_id}/judgment", response_model=TaskOut)
def put_judgment(
    item_id: uuid.UUID,
    body: JudgmentIn,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
):
    """Enregistre (ou corrige) ma note, puis renvoie l'avis suivant."""
    item = _call(
        svc.judge, db, auth.organization_id, item_id, auth.user_id, body.grade, body.comment
    )
    return _call(svc.task, db, auth.organization_id, item.campaign_id, auth.user_id)


@router.get(
    "/campaigns/{campaign_id}/report", response_model=ReportOut, response_model_by_alias=True
)
def campaign_report(
    campaign_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
):
    """Réservé aux responsables (owner, admin) : les métriques par méthode et le compte des
    marchés remportés, relus après chaque note, révéleraient l'issue d'un avis."""
    if not auth.can_write:
        raise HTTPException(status_code=403, detail="résultats réservés aux responsables")
    return _call(svc.report, db, auth.organization_id, campaign_id)
