"""Métriques de classement, calculées entreprise par entreprise puis moyennées."""

from __future__ import annotations

import math

import numpy as np


def _per_group(scores: np.ndarray, labels: np.ndarray, groups: np.ndarray):
    for g in np.unique(groups):
        mask = groups == g
        y = labels[mask]
        if y.sum() == 0:
            continue  # aucune cible : la requête n'est pas évaluable
        order = np.argsort(-scores[mask], kind="stable")
        yield y[order], int(y.sum())


def ranking_metrics(scores: np.ndarray, labels: np.ndarray, groups: np.ndarray) -> dict:
    p5, p10, r10, mrr, ndcg = [], [], [], [], []
    for ranked, n_pos in _per_group(scores, labels, groups):
        p5.append(ranked[:5].mean() if len(ranked) >= 5 else ranked.mean())
        p10.append(ranked[:10].mean() if len(ranked) >= 10 else ranked.mean())
        r10.append(ranked[:10].sum() / n_pos)
        hits = np.flatnonzero(ranked)
        mrr.append(1.0 / (hits[0] + 1))
        gains = ranked[:10] / np.log2(np.arange(2, min(10, len(ranked)) + 2))
        ideal = sum(1 / math.log2(i + 2) for i in range(min(n_pos, 10)))
        ndcg.append(gains.sum() / ideal)
    n = len(p5)
    return {
        "queries": n,
        "P@5": round(float(np.mean(p5)), 4) if n else None,
        "P@10": round(float(np.mean(p10)), 4) if n else None,
        "R@10": round(float(np.mean(r10)), 4) if n else None,
        "MRR": round(float(np.mean(mrr)), 4) if n else None,
        "nDCG@10": round(float(np.mean(ndcg)), 4) if n else None,
    }
