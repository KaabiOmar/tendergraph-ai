"""Effet des retours sur le classement, sur des jugements indépendants (§16.1.1).

Données réelles du test (`data/training/test.npz` : 250 entreprises jamais vues
à l'entraînement, chacune classée contre tous les avis de la période) :

1. classement par le modèle global ;
2. un utilisateur simulé donne un avis sur les `K` premiers résultats, d'après
   la vérité terrain (« remporté » = pertinent, sinon non pertinent) ;
3. ces avis sont appliqués par la **même** fonction que la production
   (`personalization.learn`, caractéristiques variables, pas de motif) ;
4. nDCG@10, P@10, R@10 sont mesurés **sur les autres avis seulement** (ceux qui
   ont servi à apprendre sont retirés), avant et après.

    uv run --env-file .env python -m ai.evaluation.feedback_effect
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

from ai.ranking import personalization as pz
from ai.ranking import registry
from ai.training.train import load
from storage.database.session import session_scope
from storage.lake import lake_root

REPORT = Path(__file__).parent / "reports" / "feedback_effect.md"
KS = (5, 10, 20)
ETA_GRID = (0.002, 0.005, 0.01, 0.02, 0.05)


def metrics(scores: np.ndarray, labels: np.ndarray) -> dict[str, float] | None:
    if labels.sum() == 0:
        return None
    ranked = labels[np.argsort(-scores, kind="stable")]
    top = ranked[:10]
    ideal = sum(1 / math.log2(i + 2) for i in range(min(int(labels.sum()), 10)))
    return {
        "nDCG@10": float((top / np.log2(np.arange(2, len(top) + 2))).sum() / ideal),
        "P@10": float(top.mean()),
        "R@10": float(top.sum() / labels.sum()),
    }


def run(k: int, te: dict, model) -> dict:
    before, after = [], []
    for g in np.unique(te["group"]):
        mask = te["group"] == g
        x, y = te["X"][mask].astype(np.float64), te["y"][mask]
        base = model.predict_proba(x)
        shown = np.argsort(-base, kind="stable")[:k]
        rest = np.setdiff1d(np.arange(len(y)), shown)
        if y[rest].sum() == 0:
            continue  # aucune cible hors des avis jugés : non évaluable
        learned = pz.learnable_features(pz.varying_features(model, x), [])
        personal = pz.personalized(model, None, "simulation")
        for i in shown:
            pz.learn(personal, x[i], int(y[i]), learned)
        b = metrics(base[rest], y[rest])
        a = metrics(personal.predict_proba(x[rest]), y[rest])
        if b and a:
            before.append(b)
            after.append(a)
    out = {"companies": len(before)}
    for name in ("nDCG@10", "P@10", "R@10"):
        b = np.asarray([m[name] for m in before])
        a = np.asarray([m[name] for m in after])
        diff = a - b
        rng = np.random.default_rng(0)
        boots = [diff[rng.integers(0, len(diff), len(diff))].mean() for _ in range(2000)]
        low, high = np.percentile(boots, [2.5, 97.5])
        out[name] = {
            "before": round(float(b.mean()), 4),
            "after": round(float(a.mean()), 4),
            "diff": round(float(diff.mean()), 4),
            "ci95": [round(float(low), 4), round(float(high), 4)],
            "better": int((diff > 0).sum()),
            "worse": int((diff < 0).sum()),
        }
    return out


def main() -> int:
    data = lake_root().parent / "training"
    te = load(data, "test")
    with session_scope() as session:
        model = registry.active_model(session)
        row = registry.active_row(session)
    if model is None or row is None:
        print("aucun modèle actif")
        return 1
    # 1. Choix du pas sur la validation (entreprises disjointes du test, classement complet)
    va = load(data, "val_full")
    chosen = pz.PERSONAL_ETA
    selection = {}
    for eta in ETA_GRID:
        pz.PERSONAL_ETA = eta
        selection[eta] = {k: run(k, va, model)["nDCG@10"] for k in KS}
    pz.PERSONAL_ETA = chosen
    best = max(ETA_GRID, key=lambda e: np.mean([selection[e][k]["diff"] for k in KS]))
    # 2. Évaluation sur le test avec le pas de la production
    results = {k: run(k, te, model) for k in KS}
    lines = [
        "# Effet des retours sur le classement (jugements indépendants)",
        "",
        "> Généré par `python -m ai.evaluation.feedback_effect`. Ne pas éditer à la main.",
        "",
        f"Modèle global : `{row.version}`. Personnalisation : "
        f"η = {pz.PERSONAL_ETA}, ordonnée à l'origine et caractéristiques constantes figées "
        "(mêmes réglages qu'en production).",
        "",
        "Protocole : pour chaque entreprise du test (jamais vue à l'entraînement), "
        "un utilisateur simulé juge les K premiers avis d'après la vérité terrain "
        "(remporté ou non). Les métriques portent sur **les autres avis** de la période, "
        "jamais sur ceux qui ont servi à apprendre.",
        "",
        "## Choix du pas η sur la validation",
        "",
        "Écart moyen de nDCG@10 (après - avant) sur les avis non jugés, entreprises de "
        "validation classées sur tous les avis de leur période :",
        "",
        "| η | K = 5 | K = 10 | K = 20 |",
        "|---|---|---|---|",
        *[
            f"| {eta} | "
            + " | ".join(
                f"{selection[eta][k]['diff']:+.4f} [{selection[eta][k]['ci95'][0]:+.4f} ; "
                f"{selection[eta][k]['ci95'][1]:+.4f}]"
                for k in KS
            )
            + " |"
            for eta in ETA_GRID
        ],
        "",
        f"Meilleur η sur la validation (moyenne sur K) : **{best}** ; η utilisé en "
        f"production : **{chosen}**" + ("" if best == chosen else " (différent : à revoir)") + ".",
        "",
        "## Résultat sur le test (η de la production)",
        "",
        "| K avis jugés | Entreprises | Métrique | Avant | Après | Écart (IC 95 %) "
        "| Mieux / moins bien |",
        "|---|---|---|---|---|---|---|",
    ]
    for k, r in results.items():
        for name in ("nDCG@10", "P@10", "R@10"):
            m = r[name]
            lines.append(
                f"| {k} | {r['companies']} | {name} | {m['before']} | {m['after']} | "
                f"{m['diff']:+.4f} [{m['ci95'][0]:+.4f} ; {m['ci95'][1]:+.4f}] | "
                f"{m['better']} / {m['worse']} |"
            )
    lines += [
        "",
        "## Limites",
        "",
        "- Utilisateur simulé, honnête et cohérent avec la vérité terrain ; un vrai "
        "utilisateur juge la pertinence, pas le fait d'avoir remporté le marché.",
        "- Les avis jugés sont presque tous des négatifs (peu de marchés remportés dans "
        "un top K) : on mesure surtout l'effet des « non pertinent ».",
        "- Pas encore de mesure avec de vrais utilisateurs.",
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(REPORT)
    for k, r in results.items():
        print(
            k,
            r["companies"],
            {n: (r[n]["before"], r[n]["after"], r[n]["ci95"]) for n in ("nDCG@10", "P@10")},
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
