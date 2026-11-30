"""Mesures sur jugements humains (protocole `docs/technical/evaluation.md`, point 4).

Échelle : 0 hors sujet, 1 adjacent, 2 pertinent, 3 cœur de métier. Un avis est
« pertinent » à partir de 2 ; le gain graduel du nDCG est la note elle-même.

Accord entre annotateurs : kappa de Cohen pondéré quadratique (échelle ordinale :
un écart de 3 coûte plus qu'un écart de 1), avec l'accord exact, l'accord à un point
près et l'accord sur « pertinent / non pertinent ».
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence

GRADES = (0, 1, 2, 3)
RELEVANT = 2
METHODS = {
    "bm25": "BM25 seul",
    "cosine_centroid": "Cosinus e5 (centroïde)",
    "hybrid_rrf": "Fusion RRF (moteur sans apprentissage)",
    "model": "Modèle entraîné",
}


def consensus(grades: Iterable[int]) -> float | None:
    """Note retenue pour un avis : moyenne des annotateurs (None si aucun)."""
    values = list(grades)
    return sum(values) / len(values) if values else None


def _dcg(gains: Sequence[float]) -> float:
    return sum(g / math.log2(i + 2) for i, g in enumerate(gains))


def ranking_metrics(
    rankings: Mapping[str, Mapping[str, Sequence[str]]],
    grades: Mapping[str, Mapping[str, float]],
    depth: int = 10,
) -> dict[str, dict[str, float]]:
    """`rankings[méthode][entreprise]` : avis dans l'ordre de la méthode ;
    `grades[entreprise][avis]` : note consensuelle.

    Un avis non encore jugé est ignoré (la liste est raccourcie, P@k divisé par le
    nombre d'avis jugés). L'idéal du nDCG prend les meilleures notes de l'entreprise,
    toutes méthodes confondues et chaque avis une seule fois : une méthode qui rate un
    avis trouvé par une autre est pénalisée."""
    out: dict[str, dict[str, float]] = {}
    for method in sorted(rankings):
        p5, p10, mrr, ndcg = [], [], [], []
        for company, order in rankings[method].items():
            known = grades.get(company, {})
            ranked = [known[n] for n in order if n in known][:depth]
            if not ranked:
                continue
            relevant = [g >= RELEVANT for g in ranked]
            p5.append(sum(relevant[:5]) / min(5, len(relevant)))
            p10.append(sum(relevant[:10]) / min(10, len(relevant)))
            first = next((i for i, r in enumerate(relevant) if r), None)
            mrr.append(0.0 if first is None else 1 / (first + 1))
            best = _dcg(sorted(known.values(), reverse=True)[:depth])
            ndcg.append(_dcg(ranked) / best if best > 0 else 0.0)
        n = len(p5)
        out[method] = {
            "companies": n,
            "P@5": round(sum(p5) / n, 3) if n else 0.0,
            "P@10": round(sum(p10) / n, 3) if n else 0.0,
            "MRR": round(sum(mrr) / n, 3) if n else 0.0,
            "nDCG@10": round(sum(ndcg) / n, 3) if n else 0.0,
        }
    return out


def weighted_kappa(pairs: Sequence[tuple[int, int]]) -> float | None:
    """Kappa de Cohen à pondération quadratique ; None si moins de 2 paires ou si
    l'accord attendu est total (une seule note utilisée par tous)."""
    if len(pairs) < 2:
        return None
    k = len(GRADES)
    n = len(pairs)
    observed = [[0.0] * k for _ in range(k)]
    for a, b in pairs:
        observed[a][b] += 1 / n
    rows = [sum(observed[i]) for i in range(k)]
    cols = [sum(observed[i][j] for i in range(k)) for j in range(k)]
    weight = [[((i - j) ** 2) / ((k - 1) ** 2) for j in range(k)] for i in range(k)]
    seen = sum(weight[i][j] * observed[i][j] for i in range(k) for j in range(k))
    expected = sum(weight[i][j] * rows[i] * cols[j] for i in range(k) for j in range(k))
    if expected == 0:
        return None
    return round(1 - seen / expected, 3)


def agreement(pairs: Sequence[tuple[int, int]]) -> dict[str, float | int | None]:
    n = len(pairs)

    def share(test) -> float | None:
        return round(sum(test(a, b) for a, b in pairs) / n, 3) if n else None

    return {
        "items": n,
        "exact": share(lambda a, b: a == b),
        "within_one": share(lambda a, b: abs(a - b) <= 1),
        "relevant_agreement": share(lambda a, b: (a >= RELEVANT) == (b >= RELEVANT)),
        "weighted_kappa": weighted_kappa(pairs),
    }
