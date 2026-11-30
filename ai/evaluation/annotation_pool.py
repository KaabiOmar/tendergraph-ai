"""Avis à faire juger (protocole `docs/technical/evaluation.md`, point 4).

Pour des entreprises du **test** (jamais vues à l'entraînement), chaque méthode
classe tous les avis d'attribution publiés après T2 ; on réunit les `depth`
premiers de chaque méthode (« pooling », pratique standard en recherche
d'information). Les annotateurs jugent ces avis sans savoir quelle méthode les a
proposés, ni si l'entreprise a remporté le marché.

Le jeu de test (`data/training/test.npz`) range, pour chaque entreprise, les avis de
la période dans l'ordre de `pairs.build` : on reconstruit cette liste et on vérifie
qu'elle coïncide (étiquettes « remporté » identiques ligne à ligne) avant de s'en
servir.

Données personnelles : une entreprise individuelle porte le nom d'une personne.
L'entreprise n'est donc jamais nommée : identifiant haché, libellé « Entreprise n° k »,
profil = intitulés de ses marchés antérieurs (textes des acheteurs publics).
"""

from __future__ import annotations

import hashlib
import random
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ai.evaluation.annotation_metrics import METHODS
from ai.training.awards_dataset import Award, load_awards
from ai.training.pairs import T2, Window
from ai.training.train import baseline_scores, load

PROFILE_SIZE = 15
SEED = 20261201
MIN_DEPTH = 10  # les mesures portent sur les 10 premiers (P@10, nDCG@10)
DESCRIPTION_CHARS = 1500


@dataclass
class PoolItem:
    company_ref: str
    company_label: str
    profile: list[dict[str, Any]]
    notice: dict[str, Any]
    ranks: dict[str, int] = field(default_factory=dict)  # méthode -> rang (1 = premier)
    won: bool = False


def company_ref(key: str, salt: str) -> str:
    """Identifiant stable dans une campagne, non réversible : le sel aléatoire n'est
    conservé nulle part (un hachage nu se retrouverait en hachant les titulaires BOAMP)."""
    return hashlib.sha256(f"{salt}:{key}".encode()).hexdigest()[:16]


def _notice(award: Award) -> dict[str, Any]:
    t = award.tender
    return {
        "tender_uid": t.tender_uid,
        "title": t.title,
        "description": (t.description or "")[:DESCRIPTION_CHARS] or None,
        "buyer_name": t.buyer_name,
        "published_on": t.published_on.isoformat(),
        "departments": list(t.departments),
        "cpv_codes": list(t.cpv_codes),
        # Pas de lien officiel : la page d'un avis d'attribution nomme le titulaire, ce
        # qui identifierait l'entreprise et révélerait l'issue
    }


def _profile(history: list[Award]) -> list[dict[str, Any]]:
    """Marchés remportés avant T2, les plus récents d'abord (sans nom de titulaire)."""
    return [
        {
            "title": a.tender.title,
            "buyer_name": a.tender.buyer_name,
            "published_on": a.tender.published_on.isoformat(),
            "cpv_codes": list(a.tender.cpv_codes)[:3],
        }
        for a in sorted(history, key=lambda a: a.tender.published_on, reverse=True)[:PROFILE_SIZE]
    ]


def build_pool(
    data_dir: Path,
    model_scores: np.ndarray | None,
    *,
    companies: int,
    depth: int,
    seed: int = SEED,
) -> list[PoolItem]:
    if depth < MIN_DEPTH:
        raise ValueError(f"profondeur d'au moins {MIN_DEPTH} (les mesures vont jusqu'au 10e avis)")
    te = load(data_dir, "test")
    awards = load_awards()
    pool = [a for a in awards if Window(T2, None).contains(a.tender.published_on)]
    keys = [str(k) for k in te["companies"]]
    rows_per_company = len(te["y"]) // len(keys)
    if rows_per_company != len(pool):
        raise RuntimeError(
            f"le jeu de test ({rows_per_company} avis par entreprise) ne correspond plus aux avis "
            f"collectés ({len(pool)}) : relancer `python -m ai.training.pairs` avant l'annotation"
        )
    scores = baseline_scores(te["X"], te["group"])
    if model_scores is not None:
        scores["model"] = model_scores
    history: dict[str, list[Award]] = {}
    for a in awards:
        if a.tender.published_on < T2:
            for k in a.awardees:
                history.setdefault(k, []).append(a)

    rng = random.Random(seed)  # noqa: S311 — tirage reproductible, pas de cryptographie
    salt = secrets.token_hex(16)
    chosen = sorted(rng.sample(range(len(keys)), min(companies, len(keys))))
    items: list[PoolItem] = []
    for n, g in enumerate(chosen, start=1):
        key = keys[g]
        idx = np.flatnonzero(te["group"] == g)
        labels = te["y"][idx]
        expected = np.asarray([1 if key in a.awardees else 0 for a in pool], dtype=labels.dtype)
        if not np.array_equal(labels, expected):
            raise RuntimeError(f"avis du test mal alignés pour l'entreprise n° {n}")
        by_row: dict[int, PoolItem] = {}
        for method in METHODS:
            if method not in scores:
                continue
            order = np.argsort(-scores[method][idx], kind="stable")[:depth]
            for rank, row in enumerate(order, start=1):
                item = by_row.setdefault(
                    int(row),
                    PoolItem(
                        company_ref=company_ref(key, salt),
                        company_label=f"Entreprise n° {n}",
                        profile=_profile(history.get(key, [])),
                        notice=_notice(pool[int(row)]),
                        won=bool(labels[row]),
                    ),
                )
                item.ranks[method] = rank
        company_items = list(by_row.values())
        rng.shuffle(company_items)  # ordre sans lien avec les méthodes
        items += company_items
    return items
