"""Stockage objet : interface + construction sûre des clés.

Deux espaces strictement séparés (ADR-0006) :
- DATALAKE      : données publiques (bronze/silver/gold) ;
- APPLICATIONS  : documents privés des entreprises, chiffrés, jamais publics,
                  toujours préfixés par l'organisation propriétaire.
"""

from __future__ import annotations

import re
import unicodedata
from enum import StrEnum
from typing import Protocol, runtime_checkable
from uuid import UUID


class Space(StrEnum):
    DATALAKE = "datalake"
    APPLICATIONS = "applications"


class PrivateCategory(StrEnum):
    COMPANY_DOCUMENTS = "company-documents"
    TENDER_DOCUMENTS = "tender-documents"
    GENERATED_DOCUMENTS = "generated-documents"
    EXPORTS = "exports"


_SAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")
MAX_FILENAME_LENGTH = 150


def sanitize_filename(filename: str) -> str:
    """Neutralise les noms de fichiers fournis par l'utilisateur ou contenus dans un ZIP.

    Supprime tout chemin (`../`, `/`, `\\`), les accents et caractères spéciaux.
    """
    name = filename.replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    name = _SAFE_CHARS.sub("_", name).strip("._")
    if not name:
        raise ValueError(f"Nom de fichier inutilisable : {filename!r}")
    return name[-MAX_FILENAME_LENGTH:]


def build_private_key(
    organization_id: UUID, category: PrivateCategory, object_id: UUID, filename: str
) -> str:
    """Clé déterministe et cloisonnée : applications/<org>/<catégorie>/<objet>/<fichier>."""
    return f"{organization_id}/{category.value}/{object_id}/{sanitize_filename(filename)}"


def key_belongs_to(key: str, organization_id: UUID) -> bool:
    """Contrôle d'autorisation de second niveau avant toute lecture ou URL signée."""
    return key.startswith(f"{organization_id}/") and ".." not in key.split("/")


@runtime_checkable
class ObjectStorage(Protocol):
    """Implémentations prévues : système de fichiers local (dev) et S3 (cloud)."""

    def put(self, space: Space, key: str, data: bytes, content_type: str) -> None: ...

    def get(self, space: Space, key: str) -> bytes: ...

    def delete(self, space: Space, key: str) -> None: ...

    def temporary_download_url(self, space: Space, key: str, expires_in_seconds: int) -> str: ...
