"""Jeu d'entraînement et d'évaluation du modèle de classement (données réelles).

Étiquette : **l'entreprise a remporté ce marché** (avis d'attribution BOAMP).
C'est une borne prudente de la pertinence : un marché remporté par un autre
n'est pas forcément hors sujet pour elle (elle a pu candidater, ou l'ignorer).

Séparation par date **et** par entreprise (§8.4.1) :

- entraînement et validation : profil = marchés remportés avant T1 ; cibles =
  avis publiés dans [T1, T2) ;
- test : profil = marchés remportés avant T2 ; cibles = avis publiés à partir de
  T2 ; entreprises disjointes de l'entraînement (partition stable par empreinte
  du nom) ; **classement sur tous les avis de la période**, comme en production.

Négatifs d'entraînement : avis de la même période remportés par d'autres,
moitié tirés au hasard, moitié « difficiles » (même division CPV ou même
département que l'historique de l'entreprise).

    uv run --env-file .env --group ml --group ai python -m ai.training.pairs
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

from ai.matching.bm25 import BM25Index
from ai.ranking.features import FEATURE_NAMES, FEATURES_VERSION, CandidateView, ProfileView, compute
from ai.training.awards_dataset import Award, load_awards
from ai.training.embedding_cache import EmbeddingCache, notice_text

T1 = date(2026, 1, 1)
T2 = date(2026, 5, 1)
MIN_HISTORY = 5
MAX_ANCHORS = 30
NEG_RANDOM = 20
NEG_HARD = 20
SEED = 20261129
LIMITS = {"train": 600, "val": 150, "test": 250, "val_full": 150}


def split_of(key: str) -> str:
    """Partition stable d'une entreprise (indépendante de l'ordre et de la graine)."""
    bucket = int(hashlib.sha256(key.encode()).hexdigest(), 16) % 100
    return "train" if bucket < 70 else "val" if bucket < 85 else "test"


@dataclass
class Window:
    start: date
    end: date | None

    def contains(self, d: date) -> bool:
        return d >= self.start and (self.end is None or d < self.end)


def eligible(awards: list[Award], cutoff: date, window: Window) -> dict[str, list[Award]]:
    """Entreprises avec au moins `MIN_HISTORY` marchés avant `cutoff` et au moins un
    dans `window` ; valeur : historique trié (le plus récent en dernier)."""
    history: dict[str, list[Award]] = defaultdict(list)
    targets: set[str] = set()
    for a in awards:
        if a.tender.published_on < cutoff:
            for k in a.awardees:
                history[k].append(a)
        elif window.contains(a.tender.published_on):
            targets.update(a.awardees)
    return {k: h for k, h in history.items() if len(h) >= MIN_HISTORY and k in targets}


def profile_view(history: list[Award], cache: EmbeddingCache) -> ProfileView:
    anchors = history[-MAX_ANCHORS:]
    texts = [notice_text(a.tender) for a in anchors]
    return ProfileView(
        texts=texts,
        embeddings=cache.queries([a.uid for a in anchors], texts),
        cpvs=[list(a.tender.cpv_codes) for a in anchors],
        descriptors=[list(a.tender.descriptors) for a in anchors],
        departments=sorted({d for a in anchors for d in a.tender.departments}),
        amounts=[a.tender.estimated_amount_eur for a in anchors if a.tender.estimated_amount_eur],
        contract_types={t.upper() for a in anchors for t in a.tender.contract_types},
    )


def candidate_view(pool: list[Award], cache: EmbeddingCache) -> CandidateView:
    texts = [notice_text(a.tender) for a in pool]
    return CandidateView(
        ids=[a.uid for a in pool],
        texts=texts,
        embeddings=cache.passages([a.uid for a in pool], texts),
        cpvs=[list(a.tender.cpv_codes) for a in pool],
        descriptors=[list(a.tender.descriptors) for a in pool],
        departments=[list(a.tender.departments) for a in pool],
        amounts=[a.tender.estimated_amount_eur for a in pool],
        contract_types=[list(a.tender.contract_types) for a in pool],
        has_description=[bool(a.tender.description) for a in pool],
    )


def subset(view: CandidateView, rows: list[int]) -> CandidateView:
    return CandidateView(
        ids=[view.ids[i] for i in rows],
        texts=[view.texts[i] for i in rows],
        embeddings=view.embeddings[rows],
        cpvs=[view.cpvs[i] for i in rows],
        descriptors=[view.descriptors[i] for i in rows],
        departments=[view.departments[i] for i in rows],
        amounts=[view.amounts[i] for i in rows],
        contract_types=[view.contract_types[i] for i in rows],
        has_description=[view.has_description[i] for i in rows],
    )


def sampled_rows(
    key: str, history: list[Award], pool: list[Award], rng: random.Random
) -> tuple[list[int], list[int]]:
    """Positifs (marchés remportés dans la fenêtre) et négatifs tirés."""
    positives = [i for i, a in enumerate(pool) if key in a.awardees]
    others = [i for i, a in enumerate(pool) if key not in a.awardees]
    divisions = {c[:2] for a in history for c in a.tender.cpv_codes}
    deps = {d for a in history for d in a.tender.departments}
    hard = [
        i
        for i in others
        if {c[:2] for c in pool[i].tender.cpv_codes} & divisions
        or set(pool[i].tender.departments) & deps
    ]
    chosen_hard = rng.sample(hard, min(NEG_HARD, len(hard)))
    rest = sorted(set(others) - set(chosen_hard))
    chosen_random = rng.sample(rest, min(NEG_RANDOM, len(rest)))
    return positives, chosen_hard + chosen_random


def build(
    out_dir: Path, limits: dict[str, int] | None = None, only: set[str] | None = None
) -> dict:
    limits = limits or LIMITS
    rng = random.Random(SEED)  # noqa: S311 — échantillonnage reproductible, pas de cryptographie
    started = time.monotonic()
    awards = load_awards()
    cache = EmbeddingCache(out_dir)

    plans = {
        "train": (T1, Window(T1, T2)),
        "val": (T1, Window(T1, T2)),
        "test": (T2, Window(T2, None)),
        # Mêmes entreprises que `val`, classées sur toute la période (comme le test) :
        # sert à régler la personnalisation sans regarder le test
        "val_full": (T1, Window(T1, T2)),
    }
    if only:
        plans = {k: v for k, v in plans.items() if k in only}
    stats: dict = {
        "label": "l'entreprise figure parmi les titulaires de l'avis d'attribution",
        "source": "BOAMP, avis d'attribution (nature=ATTRIBUTION)",
        "awards_total": len(awards),
        "first_award": awards[0].tender.published_on.isoformat(),
        "last_award": awards[-1].tender.published_on.isoformat(),
        "t1": T1.isoformat(),
        "t2": T2.isoformat(),
        "features_version": FEATURES_VERSION,
        "splits": {},
    }
    for split, (cutoff, window) in plans.items():
        partition = "val" if split == "val_full" else split
        companies = {
            k: h for k, h in eligible(awards, cutoff, window).items() if split_of(k) == partition
        }
        keys = sorted(companies)
        rng.shuffle(keys)
        keys = sorted(keys[: limits[split]])
        pool = [a for a in awards if window.contains(a.tender.published_on)]
        view = candidate_view(pool, cache)
        cache.save()  # le plus long : ne pas le refaire si la suite échoue
        bm25 = BM25Index(view.ids, view.texts)
        xs, ys, groups = [], [], []
        for key in keys:
            profile = profile_view(companies[key], cache)
            if split in ("test", "val_full"):
                rows = list(range(len(pool)))  # classement sur toute la période
                labels = [1 if key in a.awardees else 0 for a in pool]
            else:
                pos, neg = sampled_rows(key, companies[key], pool, rng)
                rows = pos + neg
                labels = [1] * len(pos) + [0] * len(neg)
            xs.append(compute(profile, subset(view, rows), bm25))
            ys.append(np.asarray(labels, dtype=np.int8))
            groups.append(np.full(len(rows), keys.index(key), dtype=np.int32))
        np.savez_compressed(
            out_dir / f"{split}.npz",
            X=np.vstack(xs),
            y=np.concatenate(ys),
            group=np.concatenate(groups),
            companies=np.asarray(keys),
        )
        stats["splits"][split] = {
            "companies": len(keys),
            "rows": int(sum(len(y) for y in ys)),
            "positives": int(sum(int(y.sum()) for y in ys)),
            "candidates_per_company": "tous les avis de la période"
            if split in ("test", "val_full")
            else f"positifs + {NEG_HARD} difficiles + {NEG_RANDOM} aléatoires",
            "pool": len(pool),
        }
        cache.save()
    stats["feature_names"] = list(FEATURE_NAMES)
    stats["seconds"] = round(time.monotonic() - started, 1)
    target = out_dir / "dataset.json"
    if only and target.exists():  # complète la description existante
        previous = json.loads(target.read_text())
        previous["splits"].update(stats["splits"])
        stats = previous
    target.write_text(json.dumps(stats, ensure_ascii=False, indent=2))
    return stats


def main(argv: list[str] | None = None) -> int:
    from storage.lake import lake_root

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=lake_root().parent / "training")
    parser.add_argument("--only", nargs="*", help="ne construire que ces parties")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    print(json.dumps(build(args.out, only=set(args.only or [])), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
