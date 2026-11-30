"""Annotation du classement par des personnes (protocole d'évaluation, point 4).

Une campagne appartient à une organisation ; ses membres jugent chaque avis de 0 à 3
sans voir la méthode qui l'a proposé ni l'issue réelle (marché remporté ou non). Le
rapport calcule, par méthode, P@5, P@10, MRR et nDCG@10 sur les notes consensuelles,
et l'accord entre les deux annotateurs les plus actifs.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from itertools import combinations
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ai.evaluation.annotation_metrics import (
    METHODS,
    RELEVANT,
    agreement,
    consensus,
    ranking_metrics,
)
from storage.database.models import AnnotationCampaign, AnnotationItem, AnnotationJudgment

if TYPE_CHECKING:
    from ai.evaluation.annotation_pool import PoolItem


class AnnotationError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def create_campaign(
    session: Session,
    organization_id: uuid.UUID,
    name: str,
    protocol: dict[str, Any],
    items: list[PoolItem],
) -> AnnotationCampaign:
    campaign = AnnotationCampaign(organization_id=organization_id, name=name, protocol=protocol)
    session.add(campaign)
    session.flush()
    session.add_all(
        AnnotationItem(
            organization_id=organization_id,
            campaign_id=campaign.id,
            position=i,
            company_ref=item.company_ref,
            company_label=item.company_label,
            profile=item.profile,
            tender_uid=item.notice["tender_uid"],
            notice=item.notice,
            ranks=item.ranks,
            won=item.won,
        )
        for i, item in enumerate(items, start=1)
    )
    session.flush()
    return campaign


def campaign(
    session: Session, organization_id: uuid.UUID, campaign_id: uuid.UUID
) -> AnnotationCampaign:
    found = session.get(AnnotationCampaign, campaign_id)
    if found is None or found.organization_id != organization_id:
        raise AnnotationError(404, "campagne introuvable")
    return found


def campaigns(
    session: Session, organization_id: uuid.UUID, user_id: uuid.UUID
) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(AnnotationCampaign)
        .where(AnnotationCampaign.organization_id == organization_id)
        .order_by(AnnotationCampaign.created_at.desc())
    ).all()
    return [summary(session, c, user_id) for c in rows]


def summary(session: Session, c: AnnotationCampaign, user_id: uuid.UUID) -> dict[str, Any]:
    items = session.scalar(select(func.count()).where(AnnotationItem.campaign_id == c.id)) or 0
    judged = select(AnnotationJudgment).join(
        AnnotationItem, AnnotationItem.id == AnnotationJudgment.item_id
    )
    judged = judged.where(AnnotationItem.campaign_id == c.id)
    total = session.scalar(select(func.count()).select_from(judged.subquery())) or 0
    mine = (
        session.scalar(
            select(func.count()).select_from(
                judged.where(AnnotationJudgment.user_id == user_id).subquery()
            )
        )
        or 0
    )
    annotators = (
        session.scalar(
            select(func.count(func.distinct(AnnotationJudgment.user_id)))
            .join(AnnotationItem, AnnotationItem.id == AnnotationJudgment.item_id)
            .where(AnnotationItem.campaign_id == c.id)
        )
        or 0
    )
    return {
        "id": c.id,
        "name": c.name,
        "created_at": c.created_at,
        "items": items,
        "my_judgments": mine,
        "judgments": total,
        "annotators": annotators,
        "companies": c.protocol.get("companies"),
        "depth": c.protocol.get("depth"),
    }


def task(
    session: Session,
    organization_id: uuid.UUID,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    item_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Avis à juger : celui demandé (pour revenir sur une note), sinon le premier non
    jugé par cet annotateur. Jamais la méthode ni l'issue réelle."""
    c = campaign(session, organization_id, campaign_id)
    mine = select(AnnotationJudgment.item_id).where(AnnotationJudgment.user_id == user_id)
    if item_id is not None:
        item = session.get(AnnotationItem, item_id)
        if item is None or item.campaign_id != c.id:
            raise AnnotationError(404, "avis introuvable dans cette campagne")
    else:
        item = session.scalar(
            select(AnnotationItem)
            .where(AnnotationItem.campaign_id == c.id, AnnotationItem.id.not_in(mine))
            .order_by(AnnotationItem.position)
            .limit(1)
        )
    info = summary(session, c, user_id)
    if item is None:
        return {"campaign": info, "item": None, "my_grade": None, "my_comment": None}
    own = session.scalar(
        select(AnnotationJudgment).where(
            AnnotationJudgment.item_id == item.id, AnnotationJudgment.user_id == user_id
        )
    )
    return {
        "campaign": info,
        "item": {
            "id": item.id,
            "position": item.position,
            "company_label": item.company_label,
            "profile": item.profile,
            "notice": item.notice,
        },
        "my_grade": own.grade if own else None,
        "my_comment": own.comment if own else None,
    }


def judge(
    session: Session,
    organization_id: uuid.UUID,
    item_id: uuid.UUID,
    user_id: uuid.UUID,
    grade: int,
    comment: str | None,
) -> AnnotationItem:
    item = session.get(AnnotationItem, item_id)
    if item is None or item.organization_id != organization_id:
        raise AnnotationError(404, "avis introuvable")
    if grade not in (0, 1, 2, 3):
        raise AnnotationError(422, "note de 0 à 3")
    stmt = insert(AnnotationJudgment).values(
        organization_id=organization_id,
        item_id=item.id,
        user_id=user_id,
        grade=grade,
        comment=comment,
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=["item_id", "user_id"],
            set_={
                "grade": stmt.excluded.grade,
                "comment": stmt.excluded.comment,
                "updated_at": func.now(),
            },
        )
    )
    session.flush()
    return item


def report(session: Session, organization_id: uuid.UUID, campaign_id: uuid.UUID) -> dict[str, Any]:
    c = campaign(session, organization_id, campaign_id)
    items = session.scalars(select(AnnotationItem).where(AnnotationItem.campaign_id == c.id)).all()
    judgments = session.execute(
        select(AnnotationJudgment.item_id, AnnotationJudgment.user_id, AnnotationJudgment.grade)
        .join(AnnotationItem, AnnotationItem.id == AnnotationJudgment.item_id)
        .where(AnnotationItem.campaign_id == c.id)
    ).all()
    by_item: dict[uuid.UUID, dict[uuid.UUID, int]] = defaultdict(dict)
    for item_id, user_id, grade in judgments:
        by_item[item_id][user_id] = grade

    grades: dict[str, dict[str, float]] = defaultdict(dict)
    rankings: dict[str, dict[str, list[tuple[int, str]]]] = defaultdict(lambda: defaultdict(list))
    won_relevant = won_judged = 0
    for item in items:
        note = consensus(by_item.get(item.id, {}).values())
        if note is not None:
            grades[item.company_ref][item.tender_uid] = note
            if item.won:
                won_judged += 1
                won_relevant += note >= RELEVANT
        for method, rank in (item.ranks or {}).items():
            rankings[method][item.company_ref].append((rank, item.tender_uid))
    ordered = {
        m: {company: [uid for _, uid in sorted(lst)] for company, lst in by_company.items()}
        for m, by_company in rankings.items()
    }
    metrics = ranking_metrics(ordered, grades)

    # Accord : les deux annotateurs ayant le plus d'avis en commun
    users = {u for votes in by_item.values() for u in votes}
    best: tuple[int, list[tuple[int, int]]] = (0, [])
    for a, b in combinations(sorted(users, key=str), 2):
        pairs = [(v[a], v[b]) for v in by_item.values() if a in v and b in v]
        if len(pairs) > best[0]:
            best = (len(pairs), pairs)
    return {
        "campaign": {"id": c.id, "name": c.name, "protocol": c.protocol},
        "items": len(items),
        "judged_items": len(by_item),
        "annotators": len(users),
        "methods": {m: {"label": METHODS.get(m, m), **v} for m, v in metrics.items()},
        "agreement": agreement(best[1]) if best[1] else None,
        "won_judged": won_judged,
        "won_judged_relevant": won_relevant,
    }
