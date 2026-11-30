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
from storage.database.models import (
    AnnotationCampaign,
    AnnotationItem,
    AnnotationJudgment,
    AnnotationLlmJudgment,
)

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


def _evaluate(items: list[AnnotationItem], note_of: dict[uuid.UUID, float]) -> dict[str, Any]:
    """Mesures par méthode à partir d'une note par avis (humaine ou LLM)."""
    grades: dict[str, dict[str, float]] = defaultdict(dict)
    rankings: dict[str, dict[str, list[tuple[int, str]]]] = defaultdict(lambda: defaultdict(list))
    won_relevant = won_judged = 0
    for item in items:
        note = note_of.get(item.id)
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
    return {
        "judged_items": len(note_of),
        "methods": {m: {"label": METHODS.get(m, m), **v} for m, v in metrics.items()},
        "won_judged": won_judged,
        "won_judged_relevant": won_relevant,
    }


def report(session: Session, organization_id: uuid.UUID, campaign_id: uuid.UUID) -> dict[str, Any]:
    c = campaign(session, organization_id, campaign_id)
    items = list(
        session.scalars(select(AnnotationItem).where(AnnotationItem.campaign_id == c.id)).all()
    )
    judgments = session.execute(
        select(AnnotationJudgment.item_id, AnnotationJudgment.user_id, AnnotationJudgment.grade)
        .join(AnnotationItem, AnnotationItem.id == AnnotationJudgment.item_id)
        .where(AnnotationItem.campaign_id == c.id)
    ).all()
    by_item: dict[uuid.UUID, dict[uuid.UUID, int]] = defaultdict(dict)
    for item_id, user_id, grade in judgments:
        by_item[item_id][user_id] = grade
    human_notes = {i: consensus(v.values()) for i, v in by_item.items()}
    human = _evaluate(items, {i: n for i, n in human_notes.items() if n is not None})

    # Accord : les deux annotateurs ayant le plus d'avis en commun
    users = {u for votes in by_item.values() for u in votes}
    best: tuple[int, list[tuple[int, int]]] = (0, [])
    for a, b in combinations(sorted(users, key=str), 2):
        pairs = [(v[a], v[b]) for v in by_item.values() if a in v and b in v]
        if len(pairs) > best[0]:
            best = (len(pairs), pairs)

    # Notes d'un LLM juge : mesurées à part, comparées aux humains là où les deux existent
    llm_rows = session.execute(
        select(AnnotationLlmJudgment.item_id, AnnotationLlmJudgment.grade, AnnotationLlmJudgment.model,
               AnnotationLlmJudgment.rubric_version)
        .join(AnnotationItem, AnnotationItem.id == AnnotationLlmJudgment.item_id)
        .where(AnnotationItem.campaign_id == c.id)
        .order_by(AnnotationLlmJudgment.created_at)
    ).all()  # fmt: skip
    llm = None
    if llm_rows:
        model, rubric = llm_rows[-1].model, llm_rows[-1].rubric_version  # dernier jeu de notes
        llm_notes = {
            r.item_id: r.grade for r in llm_rows if r.model == model and r.rubric_version == rubric
        }
        overlap = [
            (round(h), llm_notes[i])
            for i, h in human_notes.items()
            if h is not None and i in llm_notes
        ]
        llm = {
            "model": model,
            "rubric_version": rubric,
            **_evaluate(items, {i: float(g) for i, g in llm_notes.items()}),
            "agreement_with_humans": agreement(overlap) if overlap else None,
        }
    return {
        "campaign": {"id": c.id, "name": c.name, "protocol": c.protocol},
        "items": len(items),
        "judged_items": human["judged_items"],
        "annotators": len(users),
        "methods": human["methods"],
        "agreement": agreement(best[1]) if best[1] else None,
        "won_judged": human["won_judged"],
        "won_judged_relevant": human["won_judged_relevant"],
        "llm": llm,
    }


def record_llm_judgments(
    session: Session,
    campaign_id: uuid.UUID,
    model: str,
    rubric_version: str,
    rows: list[dict[str, Any]],
) -> int:
    """Enregistre les notes d'un LLM juge (`rows` : item_id, grade, reason)."""
    items = {
        i.id: i
        for i in session.scalars(
            select(AnnotationItem).where(AnnotationItem.campaign_id == campaign_id)
        ).all()
    }
    values = []
    for row in rows:
        item = items.get(uuid.UUID(str(row["item_id"])))
        if item is None:
            raise AnnotationError(404, f"avis {row['item_id']} absent de la campagne")
        grade = int(row["grade"])
        if grade not in (0, 1, 2, 3):
            raise AnnotationError(422, f"note invalide pour {row['item_id']} : {grade}")
        values.append(
            {"organization_id": item.organization_id, "item_id": item.id, "model": model,
             "rubric_version": rubric_version, "grade": grade, "reason": (row.get("reason") or "")[:500] or None}
        )  # fmt: skip
    for start in range(0, len(values), 500):
        stmt = insert(AnnotationLlmJudgment).values(values[start : start + 500])
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=["item_id", "model", "rubric_version"],
                set_={"grade": stmt.excluded.grade, "reason": stmt.excluded.reason},
            )
        )
    session.flush()
    return len(values)
