"""Dépendances FastAPI : session de base, utilisateur connecté, organisation courante.

L'organisation est toujours celle de la session de l'utilisateur (cookie
`tg_session`), jamais un paramètre de la requête.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from backend.app.auth import SESSION_COOKIE, AuthContext, resolve_session
from storage.database.session import session_factory
from storage.repositories.discovery import DiscoveryRepository
from storage.repositories.profile import ProfileRepository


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


def current_auth(request: Request, session: Session = Depends(get_session)) -> AuthContext:
    ctx = resolve_session(session, request.cookies.get(SESSION_COOKIE))
    if ctx is None:
        raise HTTPException(status_code=401, detail="authentification requise")
    return ctx


def writer_auth(auth: AuthContext = Depends(current_auth)) -> AuthContext:
    if not auth.can_write:
        raise HTTPException(status_code=403, detail="rôle insuffisant pour modifier le profil")
    return auth


def current_organization_id(auth: AuthContext = Depends(current_auth)) -> uuid.UUID:
    return auth.organization_id


def get_repository(
    session: Session = Depends(get_session),
    organization_id: uuid.UUID = Depends(current_organization_id),
) -> DiscoveryRepository:
    return DiscoveryRepository(session, organization_id)


def get_profile_repository(
    session: Session = Depends(get_session),
    organization_id: uuid.UUID = Depends(current_organization_id),
) -> ProfileRepository:
    return ProfileRepository(session, organization_id)
