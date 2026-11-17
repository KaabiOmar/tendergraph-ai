"""Embeddings `intfloat/multilingual-e5-small` (MIT, 384 dimensions), exécutés en local.

Le modèle exige un préfixe : `query: ` pour la requête, `passage: ` pour les
documents. Mesure préliminaire sur nos données (`ai/evaluation/preliminary.py`) :
références en `query:` et avis en `passage:` donnent P@10 = 0,60 contre 0,20 avec
`query:` des deux côtés. Les vecteurs sont normalisés : le produit scalaire est
la similarité cosinus.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache

MODEL_ID = "intfloat/multilingual-e5-small"
DIMENSION = 384


class E5Embedder:
    """Implémente `ai.interfaces.Embedder`."""

    model_id = MODEL_ID
    dimension = DIMENSION

    def __init__(self, batch_size: int = 64, device: str | None = None) -> None:
        self._model = _load(device)
        self._batch_size = batch_size

    def _encode(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._model.encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return vectors.tolist()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Avis et passages d'avis."""
        return self._encode([f"passage: {t}" for t in texts])

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        """Références de l'entreprise (marchés remportés), utilisées comme requêtes."""
        return self._encode([f"query: {t}" for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._encode([f"query: {text}"])[0]


@lru_cache(maxsize=2)
def _load(device: str | None):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODEL_ID, device=device)
