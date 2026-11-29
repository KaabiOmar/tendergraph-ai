"""Authentification gérée par l'API (ADR-0010).

- Mots de passe : Argon2id (`argon2-cffi`, paramètres par défaut de la bibliothèque).
- Session : jeton aléatoire de 256 bits dans un cookie `HttpOnly` ; la base ne
  garde que son empreinte SHA-256, si bien qu'une fuite de la table ne donne
  aucune session utilisable.
- Limitation : au-delà de `MAX_FAILED_LOGINS` échecs pour une adresse en
  `FAILED_LOGIN_WINDOW`, la connexion est refusée (429) jusqu'à la fin de la fenêtre.
- CSRF : cookie `SameSite=Lax` ; en plus, toute requête non sûre dont l'en-tête
  `Origin` n'est pas une origine autorisée est refusée (`OriginCheckMiddleware`).

L'organisation courante vient toujours de la session, jamais d'un paramètre de
requête : un utilisateur ne peut pas viser les données d'une autre organisation.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from storage.database.models import (
    AuditLog,
    LoginAttempt,
    OrganizationMember,
    User,
    UserSession,
)

SESSION_COOKIE = "tg_session"
SESSION_TTL = timedelta(days=int(os.getenv("SESSION_TTL_DAYS", "7")))
MAX_FAILED_LOGINS = 5
FAILED_LOGIN_WINDOW = timedelta(minutes=15)
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
WRITER_ROLES = frozenset({"owner", "admin"})
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_hasher = PasswordHasher()
# Vérifié quand l'adresse est inconnue, pour que la durée de réponse ne révèle
# pas l'existence d'un compte.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def normalize_email(email: str) -> str:
    return email.strip().lower()


def valid_email(email: str) -> bool:
    return len(email) <= 320 and EMAIL_RE.match(email) is not None


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class AuthContext:
    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: str
    session_id: uuid.UUID

    @property
    def can_write(self) -> bool:
        return self.role in WRITER_ROLES


# --- sessions -------------------------------------------------------------------------


def open_session(db: Session, user_id: uuid.UUID, organization_id: uuid.UUID) -> str:
    token = secrets.token_urlsafe(32)
    db.add(
        UserSession(
            token_hash=token_hash(token),
            user_id=user_id,
            organization_id=organization_id,
            expires_at=datetime.now(UTC) + SESSION_TTL,
        )
    )
    return token


def resolve_session(db: Session, token: str | None) -> AuthContext | None:
    if not token or len(token) > 200:
        return None
    row = db.execute(
        select(UserSession, OrganizationMember.role)
        .join(User, User.id == UserSession.user_id)
        .join(
            OrganizationMember,
            (OrganizationMember.user_id == UserSession.user_id)
            & (OrganizationMember.organization_id == UserSession.organization_id),
        )
        .where(UserSession.token_hash == token_hash(token))
        .where(UserSession.revoked_at.is_(None))
        .where(UserSession.expires_at > func.now())
        .where(User.is_active.is_(True))
    ).first()
    if row is None:
        return None
    sess, role = row
    return AuthContext(sess.user_id, sess.organization_id, role, sess.id)


def revoke_session(db: Session, token: str | None) -> None:
    if token:
        sess = db.scalar(select(UserSession).where(UserSession.token_hash == token_hash(token)))
        if sess is not None and sess.revoked_at is None:
            sess.revoked_at = datetime.now(UTC)


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


# --- limitation des tentatives --------------------------------------------------------


def too_many_failures(db: Session, email: str, now: datetime | None = None) -> bool:
    since = (now or datetime.now(UTC)) - FAILED_LOGIN_WINDOW
    count = db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(LoginAttempt.email == email, LoginAttempt.attempted_at > since)
    )
    return (count or 0) >= MAX_FAILED_LOGINS


def record_failure(db: Session, email: str) -> None:
    db.add(LoginAttempt(email=email))


def clear_failures(db: Session, email: str) -> None:
    db.execute(delete(LoginAttempt).where(LoginAttempt.email == email))


# --- journal d'audit ------------------------------------------------------------------


def audit(
    db: Session,
    action: str,
    *,
    organization_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    target: str | None = None,
    details: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            organization_id=organization_id,
            user_id=user_id,
            action=action,
            target=target,
            details=details or {},
        )
    )


# --- CSRF -----------------------------------------------------------------------------


def allowed_origins() -> set[str]:
    return {
        o.strip().rstrip("/") for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
    }


class OriginCheckMiddleware(BaseHTTPMiddleware):
    """Refuse une requête non sûre venant d'une origine non autorisée.

    Les navigateurs envoient `Origin` sur toute requête POST/PATCH/DELETE ; les
    appels serveur à serveur (Next.js, tests) n'en envoient pas et restent
    soumis à l'authentification par cookie.
    """

    async def dispatch(self, request: Request, call_next):
        origin = request.headers.get("origin")
        if (
            request.method in UNSAFE_METHODS
            and origin is not None
            and origin.rstrip("/") not in allowed_origins()
        ):
            return JSONResponse(
                status_code=403,
                media_type="application/problem+json",
                content={
                    "type": "about:blank",
                    "title": "Forbidden",
                    "status": 403,
                    "detail": "origine non autorisée",
                    "request_id": getattr(request.state, "request_id", None),
                },
            )
        return await call_next(request)
