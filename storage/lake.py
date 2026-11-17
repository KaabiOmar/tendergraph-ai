"""Accès au Data Lake local (`DATA_LAKE_URI=file://...`).

Le prototype tourne en local : le Data Lake est un dossier. Les chemins suivent
l'arborescence cible (`bronze/`, `silver/`, `gold/`) pour qu'un passage à S3 ne
change que la racine.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_LAKE_URI = "file://./data/lake"


def lake_root(uri: str | None = None) -> Path:
    """Racine locale du Data Lake ; seul le schéma `file://` est géré par le prototype."""
    uri = uri or os.getenv("DATA_LAKE_URI", DEFAULT_LAKE_URI)
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        raise ValueError(f"Schéma de Data Lake non géré par le prototype : {uri!r}")
    # file://./data/lake -> netloc ".", path "/data/lake" ; file:///abs -> path "/abs"
    raw = f"{parsed.netloc}{parsed.path}" if parsed.netloc else parsed.path
    return Path(raw).resolve()


def layer_path(layer: str, *parts: str, uri: str | None = None) -> Path:
    if layer not in {"bronze", "silver", "gold", "_state", "_reports"}:
        raise ValueError(f"Couche inconnue : {layer}")
    return lake_root(uri).joinpath(layer, *parts)
