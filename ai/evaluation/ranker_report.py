"""Rapport d'évaluation du modèle de classement (`ai/evaluation/reports/ranker.md`).

Relit les résultats de `ai.training.train`, recalcule les scores par entreprise
du test pour le modèle SGD retenu et la fusion RRF, et donne un intervalle de
confiance (bootstrap apparié sur les entreprises, 2 000 tirages) de l'écart de
nDCG@10. Aucun chiffre n'est écrit à la main.

    uv run --env-file .env --group ml python -m ai.evaluation.ranker_report
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

from ai.ranking import registry
from ai.ranking.features import FEATURE_NAMES
from ai.training.train import baseline_scores, load
from storage.database.session import session_scope
from storage.lake import lake_root

REPORT = Path(__file__).parent / "reports" / "ranker.md"


def ndcg10_per_company(scores: np.ndarray, labels: np.ndarray, groups: np.ndarray) -> np.ndarray:
    out = []
    for g in np.unique(groups):
        mask = groups == g
        y = labels[mask]
        if y.sum() == 0:
            continue
        ranked = y[np.argsort(-scores[mask], kind="stable")][:10]
        gains = (ranked / np.log2(np.arange(2, len(ranked) + 2))).sum()
        ideal = sum(1 / math.log2(i + 2) for i in range(min(int(y.sum()), 10)))
        out.append(gains / ideal)
    return np.asarray(out)


def main() -> int:
    data = lake_root().parent / "training"
    results = json.loads((data / "results.json").read_text())
    te = load(data, "test")
    with session_scope() as session:
        row = registry.active_row(session)
        model = registry.active_model(session)
    if model is None or row is None:
        print("aucun modèle actif")
        return 1
    model_ndcg = ndcg10_per_company(model.predict_proba(te["X"]), te["y"], te["group"])
    hybrid = baseline_scores(te["X"], te["group"])["hybrid_rrf"]
    hybrid_ndcg = ndcg10_per_company(hybrid, te["y"], te["group"])
    diff = model_ndcg - hybrid_ndcg
    rng = np.random.default_rng(0)
    boots = [diff[rng.integers(0, len(diff), len(diff))].mean() for _ in range(2000)]
    low, high = np.percentile(boots, [2.5, 97.5])
    wins = int((diff > 0).sum())
    losses = int((diff < 0).sum())

    ds = results["dataset"]
    lines = [
        "# Modèle de classement entraîné à partir de zéro (Discovery)",
        "",
        "> Généré par `python -m ai.evaluation.ranker_report` à partir de",
        "> `data/training/results.json` et du modèle actif. Ne pas éditer à la main.",
        "",
        "## Données (réelles)",
        "",
        "| Élément | Valeur |",
        "|---|---|",
        f"| Source | {ds['source']} |",
        f"| Étiquette positive | {ds['label']} |",
        f"| Avis d'attribution exploités | {ds['awards_total']} "
        f"({ds['first_award']} → {ds['last_award']}) |",
        f"| Coupures temporelles | T1 = {ds['t1']}, T2 = {ds['t2']} |",
    ]
    for split, info in ds["splits"].items():
        lines.append(
            f"| {split} | {info['companies']} entreprises, {info['rows']} couples, "
            f"{info['positives']} positifs ; candidats : {info['candidates_per_company']} "
            f"(période : {info['pool']} avis) |"
        )
    lines += [
        "",
        "Entraînement et validation : profil = marchés remportés avant T1, cibles dans "
        "[T1, T2). Test : profil avant T2, cibles après T2, entreprises disjointes, "
        "classement sur **tous** les avis de la période (comme en production).",
        "",
        f"Caractéristiques ({len(FEATURE_NAMES)}) : " + ", ".join(f"`{n}`" for n in FEATURE_NAMES),
        "",
        "## Résultats sur le test",
        "",
        "| Méthode | P@5 | P@10 | R@10 | MRR | nDCG@10 | AUC |",
        "|---|---|---|---|---|---|---|",
    ]

    def row_of(name: str, m: dict) -> str:
        return (
            f"| {name} | {m['P@5']} | {m['P@10']} | {m['R@10']} | {m['MRR']} | "
            f"{m['nDCG@10']} | {m['AUC']} |"
        )

    labels = {
        "bm25": "BM25 seul",
        "cosine_centroid": "Cosinus e5 (centroïde)",
        "cosine_max": "Cosinus e5 (meilleure ancre)",
        "hybrid_rrf": "Fusion RRF (moteur sans apprentissage)",
    }
    for name, m in results["baselines"].items():
        lines.append(row_of(labels.get(name, name), m))
    names = {
        "sgd": "**SGDClassifier log_loss (retenu)**",
        "logreg": "Régression logistique",
        "random_forest": "Forêt aléatoire",
    }
    for kind, m in results["models"].items():
        shown = {k: v for k, v in m["params"].items() if k != "class_weight"}
        lines.append(row_of(f"{names[kind]} {shown}".replace("'", ""), m["test"]))
    lines += [
        "",
        f"Écart de nDCG@10, SGD moins fusion RRF, par entreprise : moyenne "
        f"{diff.mean():+.4f}, IC 95 % bootstrap [{low:+.4f} ; {high:+.4f}] ; "
        f"SGD meilleur pour {wins} entreprises, moins bon pour {losses}, égal pour "
        f"{len(diff) - wins - losses}.",
        "",
        f"Latence du modèle : {results['models']['sgd']['test']['latency_ms_per_1000_candidates']} "
        "ms pour 1 000 candidats (hors calcul des caractéristiques).",
        "",
        f"Modèle actif : `{row.version}` (empreinte `{row.sha256[:12]}…`, "
        f"run MLflow `{row.mlflow_run_id}`).",
        "",
        "## Pourquoi SGD et pas le meilleur score",
        "",
        "La régression logistique est légèrement meilleure sur le test, mais l'écart est "
        "faible et elle ne sait pas apprendre de façon incrémentale. `SGDClassifier` "
        "(`partial_fit`) permet de personnaliser une copie du modèle par organisation à "
        "partir des retours, sans réentraîner le modèle global (§8.4.2).",
        "",
        "## Limites (à dire en soutenance)",
        "",
        "1. **Étiquette prudente** : « remporté par l'entreprise ». Un avis remporté par "
        "un autre n'est pas forcément hors sujet ; les précisions sont des bornes basses.",
        "2. **Base de cibles très faible** : quelques marchés remportés parmi des milliers "
        "d'avis par entreprise ; P@10 = 0,10 signifie un marché réellement remporté dans "
        "le top 10 en moyenne.",
        "3. **Rapprochement des titulaires par nom** (sans SIRET) : homonymes et graphies "
        "différentes possibles.",
        "4. **Démarrage à froid** : une entreprise sans marché remporté n'a que ses "
        "prestations déclarées comme ancres, cas absent des données d'entraînement.",
        "5. Capacité, effectif et préférences déclarées ne sont pas des caractéristiques : "
        "absentes des avis d'attribution, elles ne peuvent pas être apprises ici.",
        "6. Pas encore d'annotation humaine indépendante (prévue par "
        "`docs/technical/evaluation.md`).",
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(REPORT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
