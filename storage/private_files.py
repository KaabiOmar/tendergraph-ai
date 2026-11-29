"""Espace de stockage des documents privés, séparé du Data Lake (ADR-0006).

En local : un dossier (`PRIVATE_STORAGE_URI=file://./data/private`) ; sur AWS :
le bucket `applications` (chiffré, accès par URL signée). Les clés sont
préfixées par l'organisation et ne contiennent jamais le nom de fichier fourni
par l'utilisateur (risque de traversée de chemin) : `<espace>/<org>/<entreprise>/<sha256>`.
"""

from __future__ import annotations

import hashlib
import os
import unicodedata
import uuid
from pathlib import Path
from urllib.parse import quote, urlparse

DEFAULT_URI = "file://./data/private"
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024

# Signatures (magic bytes) des formats acceptés ; le type déclaré par le navigateur
# n'est pas une preuve.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"PK\x03\x04", "application/zip"),  # DOCX, XLSX, ODT : conteneurs ZIP
)
_OFFICE = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class RejectedFileError(ValueError):
    pass


def root(uri: str | None = None) -> Path:
    uri = uri or os.getenv("PRIVATE_STORAGE_URI", DEFAULT_URI)
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        raise ValueError(f"Stockage privé : schéma non géré en local : {uri!r}")
    raw = f"{parsed.netloc}{parsed.path}" if parsed.netloc else parsed.path
    return Path(raw).resolve()


def sniff_content_type(data: bytes, filename: str) -> str:
    for magic, content_type in _SIGNATURES:
        if data.startswith(magic):
            if content_type == "application/zip":
                ext = Path(filename).suffix.lower()
                if ext not in _OFFICE:
                    raise RejectedFileError("archive non acceptée : seuls DOCX et XLSX")
                return _OFFICE[ext]
            return content_type
    raise RejectedFileError("format non accepté : PDF, PNG, JPEG, DOCX ou XLSX")


def safe_display_name(filename: str) -> str:
    name = Path(filename.replace("\\", "/")).name.strip() or "document"
    return "".join(ch for ch in name if ch.isprintable())[:255]


def content_disposition(filename: str) -> str:
    """En-tête de téléchargement sûr (RFC 6266) : repli ASCII + nom UTF-8 encodé."""
    ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    ascii_name = "".join(c for c in ascii_name if c not in '"\\' and c.isprintable()) or "document"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


def store(
    data: bytes,
    organization_id: uuid.UUID,
    owner_id: uuid.UUID,
    *,
    uri: str | None = None,
    namespace: str = "company-documents",
    max_bytes: int = MAX_DOCUMENT_BYTES,
) -> tuple[str, str]:
    """Écrit le fichier ; renvoie `(clé, sha256)`. Idempotent (clé = empreinte).

    `namespace` : `company-documents` (base documentaire de l'entreprise),
    `tender-documents` (DCE importés), `generated-documents` (pièces produites)."""
    if not data:
        raise RejectedFileError("fichier vide")
    if len(data) > max_bytes:
        limit = max_bytes // 2**20
        raise RejectedFileError(f"fichier trop volumineux (maximum {limit} Mo)")
    digest = hashlib.sha256(data).hexdigest()
    key = f"{namespace}/{organization_id}/{owner_id}/{digest}"
    path = root(uri) / key
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.chmod(tmp, 0o600)
        tmp.replace(path)
    return key, digest


def read(key: str, *, uri: str | None = None) -> bytes:
    base = root(uri)
    path = (base / key).resolve()
    if base not in path.parents:
        raise RejectedFileError("clé invalide")
    return path.read_bytes()


def delete(key: str, *, uri: str | None = None) -> None:
    base = root(uri)
    path = (base / key).resolve()
    if base in path.parents:
        path.unlink(missing_ok=True)
