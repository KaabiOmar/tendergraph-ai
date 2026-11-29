"""Registre des modèles de classement : fichiers + table `ranking_model_versions`.

- `register` : enregistre une version (fichiers vérifiés par empreinte) ;
- `activate` : rend une version active (une seule à la fois) ;
- `rollback` : réactive la version activée juste avant ;
- `active_model` : modèle actif, chargé une fois par version (cache mémoire).
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ai.ranking.model import RankingModel
from storage.database.models import RankingModelVersion

DEFAULT_STORE = "file://./data/models"


def store_root() -> Path:
    uri = os.getenv("MODEL_STORE_URI", DEFAULT_STORE)
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        raise ValueError(f"MODEL_STORE_URI : schéma non géré en local : {uri!r}")
    return Path(f"{parsed.netloc}{parsed.path}" if parsed.netloc else parsed.path).resolve()


def register(session: Session, model: RankingModel) -> RankingModelVersion:
    directory = model.save(store_root() / model.meta.version)
    row = RankingModelVersion(
        version=model.meta.version,
        kind=model.meta.kind,
        path=str(directory.relative_to(store_root())),
        sha256=model.meta.sha256 or "",
        features_version=model.meta.features_version,
        metrics=model.meta.metrics,
        dataset=model.meta.dataset,
        mlflow_run_id=model.meta.mlflow_run_id,
        active=False,
    )
    session.add(row)
    session.flush()
    return row


def activate(session: Session, version: str) -> RankingModelVersion:
    row = session.scalar(select(RankingModelVersion).where(RankingModelVersion.version == version))
    if row is None:
        raise LookupError(f"version inconnue : {version}")
    RankingModel.load(store_root() / row.path)  # refuse un fichier altéré avant d'activer
    session.execute(
        update(RankingModelVersion).where(RankingModelVersion.active).values(active=False)
    )
    session.flush()
    row.active, row.activated_at = True, datetime.now(UTC)
    session.flush()
    return row


def rollback(session: Session) -> RankingModelVersion:
    current = active_row(session)
    previous = session.scalar(
        select(RankingModelVersion)
        .where(RankingModelVersion.activated_at.is_not(None))
        .where(RankingModelVersion.version != (current.version if current else ""))
        .order_by(RankingModelVersion.activated_at.desc())
    )
    if previous is None:
        raise LookupError("aucune version précédemment active")
    return activate(session, previous.version)


def active_row(session: Session) -> RankingModelVersion | None:
    return session.scalar(select(RankingModelVersion).where(RankingModelVersion.active))


def active_model(session: Session) -> RankingModel | None:
    row = active_row(session)
    return _load(row.path, row.sha256) if row else None


@lru_cache(maxsize=4)
def _load(path: str, sha256: str) -> RankingModel:
    model = RankingModel.load(store_root() / path)
    if model.meta.sha256 != sha256:
        raise RuntimeError(f"le fichier du modèle {path} ne correspond pas au registre")
    return model
