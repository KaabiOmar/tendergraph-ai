"""Décompression sûre des archives ZIP d'un DCE.

Un DCE est un fichier fourni par un tiers : on se protège des archives
malveillantes (§16.3) au lieu de faire confiance aux en-têtes.
- chemins absolus, `..`, liens symboliques : refusés ;
- nombre d'entrées, taille décompressée totale et taux de compression bornés
  (bombe de décompression) ; la taille réelle est contrôlée pendant la lecture ;
- archives imbriquées : une profondeur maximale ;
- fichiers système (`__MACOSX`, `.DS_Store`, `Thumbs.db`) ignorés.
"""

from __future__ import annotations

import io
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

MAX_ENTRIES = 500
MAX_TOTAL_BYTES = 300 * 1024 * 1024
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_RATIO = 200
MAX_DEPTH = 2
_JUNK = {"__MACOSX", ".DS_Store", "Thumbs.db", "desktop.ini"}


class UnsafeArchiveError(ValueError):
    pass


@dataclass
class ExtractedFile:
    path: str  # chemin relatif normalisé dans l'archive (pour l'affichage)
    data: bytes


@dataclass
class ArchiveReport:
    files: list[ExtractedFile] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def _safe_path(name: str) -> str | None:
    name = name.replace("\\", "/")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part == ".." for part in path.parts) or ":" in path.parts[0]:
        raise UnsafeArchiveError(f"chemin dangereux dans l'archive : {name!r}")
    if any(part in _JUNK or part.startswith("._") for part in path.parts):
        return None
    return str(path)


def _decode_name(info: zipfile.ZipInfo) -> str:
    # Les ZIP produits sous Windows sans drapeau UTF-8 utilisent CP437 : on tente UTF-8
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def extract(data: bytes, *, depth: int = 0, prefix: str = "") -> ArchiveReport:
    report = ArchiveReport()
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UnsafeArchiveError("archive ZIP illisible") from exc
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES:
        raise UnsafeArchiveError(f"archive de plus de {MAX_ENTRIES} fichiers")
    total = 0
    for info in infos:
        if info.is_dir():
            continue
        if stat.S_ISLNK(info.external_attr >> 16):
            raise UnsafeArchiveError(f"lien symbolique dans l'archive : {info.filename!r}")
        name = _safe_path(_decode_name(info))
        if name is None:
            continue
        if info.flag_bits & 0x1:
            report.skipped.append(f"{prefix}{name} (chiffré : mot de passe requis)")
            continue
        if info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
            raise UnsafeArchiveError(f"taux de compression suspect : {name!r}")
        if info.file_size > MAX_FILE_BYTES:
            report.skipped.append(f"{prefix}{name} (fichier trop volumineux)")
            continue
        with archive.open(info) as fh:
            content = fh.read(MAX_FILE_BYTES + 1)  # la taille annoncée peut mentir
        if len(content) > MAX_FILE_BYTES:
            report.skipped.append(f"{prefix}{name} (fichier trop volumineux)")
            continue
        total += len(content)
        if total > MAX_TOTAL_BYTES:
            raise UnsafeArchiveError("archive trop volumineuse une fois décompressée")
        if name.lower().endswith(".zip"):
            if depth + 1 > MAX_DEPTH:
                report.skipped.append(f"{prefix}{name} (archive trop imbriquée)")
                continue
            inner = extract(content, depth=depth + 1, prefix=f"{prefix}{name}/")
            report.files += inner.files
            report.skipped += inner.skipped
            report.issues += inner.issues
            continue
        report.files.append(ExtractedFile(path=f"{prefix}{name}", data=content))
    return report
