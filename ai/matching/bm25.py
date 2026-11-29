"""BM25 (Okapi) sur index inversé en mémoire. Implémente `ai.interfaces.Retriever`."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence

import numpy as np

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
        self._weights = None
        self._vocab: dict[str, int] = {}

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
        """Score d'un document = meilleur score sur plusieurs requêtes (une par référence).

        Calcul matriciel creux (mêmes valeurs que `scores`, testé) : poids BM25 des
        documents (docs x termes) multipliés par les requêtes binaires (termes x requêtes).
        """
        if not queries or not self.ids or not self._avg:
            return [0.0] * len(self.ids)
        weights = self._weight_matrix()
        rows, cols = [], []
        for q, text in enumerate(queries):
            for term in set(tokenize(text)):
                j = self._vocab.get(term)
                if j is not None:
                    rows.append(j)
                    cols.append(q)
        if not rows:
            return [0.0] * len(self.ids)
        from scipy.sparse import csr_matrix

        query_matrix = csr_matrix(
            (np.ones(len(rows), dtype=np.float64), (rows, cols)),
            shape=(len(self._vocab), len(queries)),
        )
        best = (weights @ query_matrix).max(axis=1).toarray().ravel()
        return best.tolist()

    def _weight_matrix(self):
        if self._weights is None:
            from scipy.sparse import csr_matrix

            self._vocab = {t: j for j, t in enumerate(self._postings)}
            data, rows, cols = [], [], []
            for term, postings in self._postings.items():
                j, idf = self._vocab[term], self.idf[term]
                for doc, tf in postings:
                    norm = 1 - self.b + self.b * self._lengths[doc] / self._avg
                    data.append(idf * tf * (self.k1 + 1) / (tf + self.k1 * norm))
                    rows.append(doc)
                    cols.append(j)
            self._weights = csr_matrix(
                (data, (rows, cols)), shape=(len(self.ids), len(self._vocab))
            )
        return self._weights

    def search(self, query: RetrievalQuery, k: int) -> list[Candidate]:
        scored = sorted(zip(self.ids, self.scores(query.text), strict=True), key=lambda x: -x[1])
        return [Candidate(item_id=i, score=s, method="bm25") for i, s in scored[:k] if s > 0]
