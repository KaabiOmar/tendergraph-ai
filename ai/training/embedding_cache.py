"""Cache des embeddings e5 des avis d'attribution (calculés une fois, réutilisés).

Deux espaces, comme en production : `passage:` pour un avis candidat, `query:`
pour un marché remporté utilisé comme ancre du profil.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np

from ai.embeddings.indexer import tender_text
from streaming.normalization.canonical import CanonicalTender


def notice_text(tender: CanonicalTender) -> str:
    """Texte encodé et indexé : celui du moteur en production (`indexer.tender_text`)."""
    return tender_text(tender.title, tender.description)


class EmbeddingCache:
    def __init__(self, directory: Path, embedder=None) -> None:
        self.directory = directory
        self._embedder = embedder
        self._store: dict[str, dict[str, np.ndarray]] = {}
        for mode in ("passage", "query"):
            path = directory / f"e5_{mode}.npz"
            if path.exists():
                data = np.load(path, allow_pickle=False)
                self._store[mode] = dict(zip(data["uids"].tolist(), data["vectors"], strict=True))
            else:
                self._store[mode] = {}

    def _get(self, mode: str, uids: Sequence[str], texts: Sequence[str]) -> np.ndarray:
        store = self._store[mode]
        missing = [(u, t) for u, t in zip(uids, texts, strict=True) if u not in store]
        if missing:
            if self._embedder is None:
                from ai.embeddings.e5 import E5Embedder

                self._embedder = E5Embedder()
            encode = (
                self._embedder.embed_documents
                if mode == "passage"
                else self._embedder.embed_queries
            )
            unique = dict(missing)
            vectors = encode(list(unique.values()))
            for uid, vector in zip(unique, vectors, strict=True):
                store[uid] = np.asarray(vector, dtype=np.float32)
        if not uids:
            return np.zeros((0, 384), dtype=np.float32)
        return np.vstack([store[u] for u in uids])

    def passages(self, uids: Sequence[str], texts: Sequence[str]) -> np.ndarray:
        return self._get("passage", uids, texts)

    def queries(self, uids: Sequence[str], texts: Sequence[str]) -> np.ndarray:
        return self._get("query", uids, texts)

    def save(self) -> None:
        for mode, store in self._store.items():
            if store:
                np.savez(
                    self.directory / f"e5_{mode}.npz",
                    uids=np.asarray(list(store)),
                    vectors=np.vstack(list(store.values())),
                )
