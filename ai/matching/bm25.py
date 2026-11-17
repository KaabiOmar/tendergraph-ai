"""BM25 (Okapi) sur index inversé en mémoire. Implémente `ai.interfaces.Retriever`."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence

from ai.interfaces import Candidate, RetrievalQuery
from ai.matching.text import tokenize


class BM25Index:
    name = "bm25"

    def __init__(self, ids: Sequence[str], texts: Sequence[str], k1: float = 1.2, b: float = 0.75):
        if len(ids) != len(texts):
            raise ValueError("ids et texts de tailles différentes")
        self.ids = list(ids)
        self.k1, self.b = k1, b
        self._postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self._lengths: list[int] = []
        for doc, text in enumerate(texts):
            tokens = tokenize(text)
            self._lengths.append(len(tokens))
            for term, tf in Counter(tokens).items():
                self._postings[term].append((doc, tf))
        n = len(self.ids)
        self._avg = (sum(self._lengths) / n) if n else 0.0
        self.idf = {
            t: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self._postings.items()
        }

    def scores(self, text: str) -> list[float]:
        out = [0.0] * len(self.ids)
        if not self._avg:
            return out
        for term in set(tokenize(text)):
            idf = self.idf.get(term)
            if idf is None:
                continue
            for doc, tf in self._postings[term]:
                norm = 1 - self.b + self.b * self._lengths[doc] / self._avg
                out[doc] += idf * tf * (self.k1 + 1) / (tf + self.k1 * norm)
        return out

    def max_scores(self, queries: Sequence[str]) -> list[float]:
        """Score d'un document = meilleur score sur plusieurs requêtes (une par référence)."""
        best = [0.0] * len(self.ids)
        for query in queries:
            for i, s in enumerate(self.scores(query)):
                if s > best[i]:
                    best[i] = s
        return best

    def search(self, query: RetrievalQuery, k: int) -> list[Candidate]:
        scored = sorted(zip(self.ids, self.scores(query.text), strict=True), key=lambda x: -x[1])
        return [Candidate(item_id=i, score=s, method="bm25") for i, s in scored[:k] if s > 0]
