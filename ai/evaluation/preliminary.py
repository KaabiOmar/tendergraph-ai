"""Évaluation préliminaire (étiquette faible) des signaux de classement du prototype.

**Ce n'est pas l'évaluation du projet** (celle-ci utilisera les attributions DECP
avec séparation temporelle, voir docs/technical/evaluation.md). Ici :
- requêtes : les références du profil de démonstration (marchés remportés) ;
- candidats : les appels d'offres ouverts en base ;
- « pertinent » (étiquette faible, bruitée) : l'avis porte un descripteur BOAMP
  informatique (`Informatique...`, `Logiciel`, `Site internet`, `Progiciel`).

Elle sert seulement à choisir entre variantes simples, pas à annoncer une
performance.

    uv run --env-file .env --group backend --group ai python -m ai.evaluation.preliminary
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import or_, select

from ai.matching.bm25 import BM25Index
from ai.matching.scoring import rrf
from ai.matching.sector import sector_scores
from ai.matching.text import tokenize
from storage.database.models import Company, CompanyReference, Tender
from storage.database.session import session_scope

IT_DESCRIPTORS = ("Informatique", "Logiciel", "Site internet", "Progiciel")
KS = (10, 50, 100)


def precision_at(order: np.ndarray, labels: np.ndarray) -> dict[str, float]:
    return {f"P@{k}": round(float(labels[order[:k]].mean()), 3) for k in KS}


def ranking(scores) -> np.ndarray:
    return np.argsort(-np.asarray(scores, dtype=float), kind="stable")


def main() -> int:
    now = datetime.now(UTC)
    with session_scope() as s:
        company = s.scalar(select(Company))
        refs = s.scalars(
            select(CompanyReference).where(CompanyReference.company_id == company.id)
        ).all()
        cands = s.execute(
            select(Tender.id, Tender.title, Tender.description, Tender.descriptors,
                   Tender.cpv_codes, Tender.embedding)
            .where(Tender.notice_type == "APPEL_OFFRE", Tender.embedding.is_not(None))
            .where(or_(Tender.deadline_at.is_(None), Tender.deadline_at > now))
        ).all()  # fmt: skip
    labels = np.array([any(d.startswith(IT_DESCRIPTORS) for d in c.descriptors) for c in cands])
    texts = [f"{c.title}. {c.description or ''}"[:1500] for c in cands]
    ref_texts = [f"{r.title}. {r.description or ''}"[:1500] for r in refs]
    ids = [str(c.id) for c in cands]

    docs = np.vstack([np.asarray(c.embedding) for c in cands])
    ref_matrix = np.vstack([np.asarray(r.embedding) for r in refs])
    centroid = ref_matrix.mean(axis=0)
    centroid /= np.linalg.norm(centroid)
    ref_terms = {t for text in ref_texts for t in tokenize(text)}

    signals = {
        "keywords (recouvrement de termes)": [
            len(set(tokenize(t)) & ref_terms) / (1 + len(set(tokenize(t)))) for t in texts
        ],
        "bm25 (max sur références)": BM25Index(ids, texts).max_scores(ref_texts),
        "dense e5 (centroïde)": (docs @ centroid).tolist(),
        "dense e5 (max sur références)": (docs @ ref_matrix.T).max(axis=1).tolist(),
        "secteur (familles CPV)": sector_scores(
            [c.cpv_codes or [] for c in cands], [r.cpv_codes or [] for r in refs]
        ),
    }
    ranks = {name: [ids[i] for i in ranking(v)] for name, v in signals.items()}

    def fused(*names: str) -> list[float]:
        scores = rrf([ranks[n] for n in names])
        return [scores[i] for i in ids]

    signals["RRF(bm25, dense centroïde)"] = fused(
        "bm25 (max sur références)", "dense e5 (centroïde)"
    )
    signals["RRF(bm25, dense centroïde, secteur)"] = fused(
        "bm25 (max sur références)", "dense e5 (centroïde)", "secteur (familles CPV)"
    )
    report = {
        "date": now.date().isoformat(),
        "candidates": len(cands),
        "relevant_weak_label": int(labels.sum()),
        "base_rate": round(float(labels.mean()), 3),
        "references": len(refs),
        "results": {name: precision_at(ranking(v), labels) for name, v in signals.items()},
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
