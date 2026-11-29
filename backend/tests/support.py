"""Clients de test authentifiés : un utilisateur temporaire par organisation.

Le cookie de session est posé comme le ferait `/auth/login` ; l'utilisateur est
supprimé à la fin (`cleanup`), ce qui révoque ses sessions (cascade).
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import delete

from backend.app.auth import SESSION_COOKIE, hash_password, open_session
from backend.app.main import create_app
from storage.database.models import OrganizationMember, User
from storage.database.session import session_scope

_created: list[uuid.UUID] = []


def client_for(organization_id: uuid.UUID, role: str = "owner") -> TestClient:
    with session_scope() as session:
        user = User(
            email=f"test-{uuid.uuid4()}@example.test", password_hash=hash_password("x" * 16)
        )
        session.add(user)
        session.flush()
        session.add(OrganizationMember(organization_id=organization_id, user_id=user.id, role=role))
        token = open_session(session, user.id, organization_id)
        _created.append(user.id)
    client = TestClient(create_app())
    client.cookies.set(SESSION_COOKIE, token)
    return client


def cleanup() -> None:
    with session_scope() as session:
        if _created:
            session.execute(delete(User).where(User.id.in_(_created)))
    _created.clear()
