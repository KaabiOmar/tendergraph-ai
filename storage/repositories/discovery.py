"""Dépôt Discovery : **toutes** les lectures et écritures privées filtrent par organisation.

Une ressource d'une autre organisation est indiscernable d'une ressource
inexistante (`None`), ce qui permet à l'API de répondre 404 dans les deux cas.
Les avis (`tenders`) sont publics et ne sont pas filtrés.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from storage.database.models import (
    Company,
    CompanyReference,
    CompanySkill,
    Feedback,
    MatchRun,
    Recommendation,
    SavedOpportunity,
    Tender,
    TenderVersion,
)

PIPELINE_STATUSES = (
    "new",
    "to_analyze",
    "relevant",
    "preparing",
    "ready",
    "submitted",
    "won",
    "lost",
    "dismissed",
)


class DiscoveryRepository:
    def __init__(self, session: Session, organization_id: uuid.UUID) -> None:
        self.session = session
        self.organization_id = organization_id

    # --- entreprise ----------------------------------------------------------------

    def company(self) -> Company | None:
        return self.session.scalar(
            select(Company)
            .where(Company.organization_id == self.organization_id)
            .order_by(Company.created_at)
        )

    def skills(self, company_id: uuid.UUID) -> list[CompanySkill]:
        return list(
            self.session.scalars(
                select(CompanySkill)
                .where(
                    CompanySkill.organization_id == self.organization_id,
                    CompanySkill.company_id == company_id,
                )
                .order_by(CompanySkill.occurrences.desc(), CompanySkill.label)
            )
        )

    def references(self, company_id: uuid.UUID) -> list[CompanyReference]:
        return list(
            self.session.scalars(
                select(CompanyReference)
                .where(
                    CompanyReference.organization_id == self.organization_id,
                    CompanyReference.company_id == company_id,
                )
                .order_by(CompanyReference.awarded_on.desc().nulls_last())
            )
        )

    # --- matching ------------------------------------------------------------------

    def latest_run(self) -> MatchRun | None:
        return self.session.scalar(
            select(MatchRun)
            .where(MatchRun.organization_id == self.organization_id, MatchRun.status == "succeeded")
            .order_by(MatchRun.finished_at.desc())
        )

    def run(self, run_id: uuid.UUID) -> MatchRun | None:
        return self.session.scalar(
            select(MatchRun).where(
                MatchRun.id == run_id, MatchRun.organization_id == self.organization_id
            )
        )

    def create_run(self, company_id: uuid.UUID) -> MatchRun:
        run = MatchRun(
            organization_id=self.organization_id,
            company_id=company_id,
            method="pending",
            model_id="pending",
            status="queued",
        )
        self.session.add(run)
        self.session.flush()
        return run

    def recommendations(
        self, run_id: uuid.UUID, *, after_rank: int, limit: int
    ) -> list[tuple[Recommendation, Tender]]:
        rows = self.session.execute(
            select(Recommendation, Tender)
            .join(Tender, Tender.id == Recommendation.tender_id)
            .where(
                Recommendation.organization_id == self.organization_id,
                Recommendation.match_run_id == run_id,
                Recommendation.rank > after_rank,
            )
            .order_by(Recommendation.rank)
            .limit(limit)
        )
        return [(r, t) for r, t in rows]

    def recommendation(self, rec_id: uuid.UUID) -> tuple[Recommendation, Tender] | None:
        row = self.session.execute(
            select(Recommendation, Tender)
            .join(Tender, Tender.id == Recommendation.tender_id)
            .where(
                Recommendation.id == rec_id,
                Recommendation.organization_id == self.organization_id,
            )
        ).first()
        return (row[0], row[1]) if row else None

    def recommendation_by_tender(
        self, run_id: uuid.UUID, tender_id: uuid.UUID
    ) -> Recommendation | None:
        return self.session.scalar(
            select(Recommendation).where(
                Recommendation.organization_id == self.organization_id,
                Recommendation.match_run_id == run_id,
                Recommendation.tender_id == tender_id,
            )
        )

    # --- pipeline et retours ----------------------------------------------------------

    def saved(self, *, after: datetime | None, limit: int) -> list[tuple[SavedOpportunity, Tender]]:
        query = (
            select(SavedOpportunity, Tender)
            .join(Tender, Tender.id == SavedOpportunity.tender_id)
            .where(SavedOpportunity.organization_id == self.organization_id)
            .order_by(SavedOpportunity.created_at.desc())
            .limit(limit)
        )
        if after is not None:
            query = query.where(SavedOpportunity.created_at < after)
        return [(s, t) for s, t in self.session.execute(query)]

    def saved_one(self, saved_id: uuid.UUID) -> SavedOpportunity | None:
        return self.session.scalar(
            select(SavedOpportunity).where(
                SavedOpportunity.id == saved_id,
                SavedOpportunity.organization_id == self.organization_id,
            )
        )

    def save_tender(
        self, tender_id: uuid.UUID, status: str, notes: str | None
    ) -> tuple[SavedOpportunity, bool]:
        existing = self.session.scalar(
            select(SavedOpportunity).where(
                SavedOpportunity.organization_id == self.organization_id,
                SavedOpportunity.tender_id == tender_id,
            )
        )
        if existing is not None:
            return existing, False
        self.session.execute(
            insert(SavedOpportunity)
            .values(
                organization_id=self.organization_id,
                tender_id=tender_id,
                status=status,
                notes=notes,
            )
            .on_conflict_do_nothing(index_elements=["organization_id", "tender_id"])
        )
        saved = self.session.scalar(
            select(SavedOpportunity).where(
                SavedOpportunity.organization_id == self.organization_id,
                SavedOpportunity.tender_id == tender_id,
            )
        )
        assert saved is not None  # noqa: S101 — inséré juste au-dessus
        return saved, True

    def saved_tender_ids(self) -> set[uuid.UUID]:
        return set(
            self.session.scalars(
                select(SavedOpportunity.tender_id).where(
                    SavedOpportunity.organization_id == self.organization_id
                )
            )
        )

    def add_feedback(self, rec: Recommendation, value: str, comment: str | None) -> Feedback:
        feedback = Feedback(
            organization_id=self.organization_id,
            recommendation_id=rec.id,
            value=value,
            comment=comment,
        )
        self.session.add(feedback)
        self.session.flush()
        return feedback

    def feedback_for(self, rec_id: uuid.UUID) -> Feedback | None:
        return self.session.scalar(
            select(Feedback)
            .where(
                Feedback.organization_id == self.organization_id,
                Feedback.recommendation_id == rec_id,
            )
            .order_by(Feedback.created_at.desc())
        )

    # --- données publiques -------------------------------------------------------------

    def tender(self, tender_id: uuid.UUID) -> Tender | None:
        return self.session.get(Tender, tender_id)

    def corpus_stats(self, now: datetime) -> dict[str, Any]:
        open_filter = (Tender.notice_type == "APPEL_OFFRE") & (
            Tender.deadline_at.is_(None) | (Tender.deadline_at > now)
        )
        return {
            "tenders": self.session.scalar(select(func.count()).select_from(Tender)) or 0,
            "open_calls": self.session.scalar(select(func.count()).where(open_filter)) or 0,
            "first_published": self.session.scalar(select(func.min(Tender.published_on))),
            "last_published": self.session.scalar(select(func.max(Tender.published_on))),
            "last_collected_at": self.session.scalar(select(func.max(TenderVersion.collected_at))),
            "new_last_7_days": self.session.scalar(
                select(func.count()).where(
                    open_filter, Tender.published_on >= (now - timedelta(days=7)).date()
                )
            )
            or 0,
        }
