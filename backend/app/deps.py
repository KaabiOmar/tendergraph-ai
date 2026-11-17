"""Dépendances : session de base et organisation courante.

Simplification du prototype (documentée) : pas d'authentification. L'organisation
courante est `DEMO_ORGANIZATION_ID` si défini, sinon l'unique organisation en
base. Avec l'authentification, elle sera déduite de la session utilisateur,
sans changer les routes ni les dépôts.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

from fastapi import Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from storage.database.models import Organization
from storage.database.session import session_factory
from storage.repositories.discovery import DiscoveryRepository


def get_session() -> Iterator[Session]:
    session = session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def current_organization_id(session: Session = Depends(get_session)) -> uuid.UUID:
    configured = os.getenv("DEMO_ORGANIZATION_ID")
    if configured:
        return uuid.UUID(configured)
    count = session.scalar(select(func.count()).select_from(Organization)) or 0
    if count != 1:
        raise HTTPException(
            status_code=409,
            detail=f"{count} organisations en base : définir DEMO_ORGANIZATION_ID",
        )
    return session.scalar(select(Organization.id))  # type: ignore[return-value]


def get_repository(
    session: Session = Depends(get_session),
    organization_id: uuid.UUID = Depends(current_organization_id),
) -> DiscoveryRepository:
    return DiscoveryRepository(session, organization_id)
