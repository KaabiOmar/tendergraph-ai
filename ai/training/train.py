"""Entraînement, comparaison et enregistrement du modèle de classement.

1. Pour chaque famille (SGD log_loss, régression logistique, forêt aléatoire),
   choix des hyperparamètres sur la **validation** (nDCG@10).
2. Évaluation finale sur le **test** (entreprises et période jamais vues,
   classement sur tous les avis de la période), comparée aux signaux seuls
   (BM25, cosinus) et à la fusion RRF utilisée jusqu'ici par le moteur.
3. Chaque configuration est un run MLflow (paramètres, métriques, données).
4. Le meilleur SGD est enregistré (et activé avec `--activate`) : c'est lui qui
   permet l'apprentissage incrémental par organisation.

    uv run --env-file .env --group ml --group backend python -m ai.training.train --activate
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score

from ai.matching.scoring import rrf
from ai.ranking.features import FEATURE_NAMES
from ai.ranking.metrics import ranking_metrics
from ai.ranking.model import RankingModel

GRIDS = {
    "sgd": [{"alpha": a} for a in (1e-5, 1e-4, 1e-3)],
    "logreg": [{"C": c} for c in (0.1, 1.0, 10.0)],
    "random_forest": [{"max_depth": d} for d in (8, 14)],
}
SEED = 0
EXPERIMENT = "discovery-ranker"


def load(directory: Path, split: str) -> dict[str, np.ndarray]:
    data = np.load(directory / f"{split}.npz", allow_pickle=False)
    return {k: data[k] for k in data.files}


def baseline_scores(x: np.ndarray, groups: np.ndarray) -> dict[str, np.ndarray]:
    col = {n: i for i, n in enumerate(FEATURE_NAMES)}
    out = {
        "bm25": x[:, col["bm25_log"]],
        "cosine_centroid": x[:, col["dense_centroid"]],
        "cosine_max": x[:, col["dense_max"]],
    }
    # Fusion RRF(BM25, centroïde e5, secteur CPV) : la méthode du moteur avant le modèle
    hybrid = np.zeros(len(x))
    for g in np.unique(groups):
        idx = np.flatnonzero(groups == g)
        ids = [str(i) for i in idx]
        ranks = [
            [ids[j] for j in np.argsort(-x[idx, col[c]], kind="stable")]
            for c in ("bm25_log", "dense_centroid", "cpv_group")
        ]
        fused = rrf(ranks)
        hybrid[idx] = [fused[i] for i in ids]
    out["hybrid_rrf"] = hybrid
    return out


def mlflow_metrics(prefix: str, metrics: dict) -> dict[str, float]:
    """Noms acceptés par MLflow (pas de « @ ») ; valeurs numériques seulement."""
    return {
        f"{prefix}_{k.replace('@', '_at_')}": float(v)
        for k, v in metrics.items()
        if isinstance(v, int | float) and k != "queries"
    }


def data_hash(directory: Path) -> str:
    h = hashlib.sha256()
    for split in ("train", "val", "test"):
        h.update((directory / f"{split}.npz").read_bytes())
    return h.hexdigest()[:12]


def mlflow_setup(directory: Path):
    import mlflow

    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    tracking = directory / "mlflow"
    tracking.mkdir(exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{tracking / 'mlflow.db'}")
    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        mlflow.create_experiment(EXPERIMENT, artifact_location=(tracking / "artifacts").as_uri())
    mlflow.set_experiment(EXPERIMENT)
    return mlflow


def train(directory: Path, activate: bool) -> dict:
    mlflow = mlflow_setup(directory)
    dataset = json.loads((directory / "dataset.json").read_text())
    tr, va, te = load(directory, "train"), load(directory, "val"), load(directory, "test")
    digest = data_hash(directory)
    results: dict = {"dataset": dataset, "data_hash": digest, "models": {}, "baselines": {}}

    best: dict[str, tuple[float, RankingModel, dict]] = {}
    for kind, grid in GRIDS.items():
        for params in grid:
            started = time.monotonic()
            model = RankingModel.new(kind, version=f"{kind}-{digest}", params=params, seed=SEED)
            model.fit(tr["X"], tr["y"])
            fit_s = time.monotonic() - started
            val_scores = model.predict_proba(va["X"])
            val = ranking_metrics(val_scores, va["y"], va["group"])
            val["AUC"] = round(float(roc_auc_score(va["y"], val_scores)), 4)
            with mlflow.start_run(run_name=f"{kind} {params}") as run:
                mlflow.log_params({"kind": kind, **params, "data_hash": digest, "seed": SEED})
                mlflow.log_metrics(mlflow_metrics("val", val))
                mlflow.log_metric("fit_seconds", fit_s)
                mlflow.log_dict(dataset, "dataset.json")
            if kind not in best or val["nDCG@10"] > best[kind][0]:
                best[kind] = (val["nDCG@10"], model, {"val": val, "run_id": run.info.run_id})

    for kind, (_, model, info) in best.items():
        started = time.monotonic()
        scores = model.predict_proba(te["X"])
        per_1000 = 1000 * (time.monotonic() - started) / len(te["X"]) * 1000
        test = ranking_metrics(scores, te["y"], te["group"])
        test["AUC"] = round(float(roc_auc_score(te["y"], scores)), 4)
        test["latency_ms_per_1000_candidates"] = round(per_1000, 2)
        with mlflow.start_run(run_id=info["run_id"]):
            mlflow.log_metrics(mlflow_metrics("test", test))
        model.meta.metrics = {"validation": info["val"], "test": test}
        model.meta.mlflow_run_id = info["run_id"]
        results["models"][kind] = {"params": model.meta.params, **model.meta.metrics}

    for name, scores in baseline_scores(te["X"], te["group"]).items():
        metrics = ranking_metrics(scores, te["y"], te["group"])
        metrics["AUC"] = round(float(roc_auc_score(te["y"], scores)), 4)
        results["baselines"][name] = metrics
        with mlflow.start_run(run_name=f"baseline {name}"):
            mlflow.log_params({"kind": f"baseline:{name}", "data_hash": digest})
            mlflow.log_metrics(mlflow_metrics("test", metrics))

    chosen = best["sgd"][1]
    chosen.meta.version = f"ranker-sgd-{datetime.now(UTC):%Y%m%d}-{digest}"
    chosen.meta.dataset = {
        "data_hash": digest,
        "splits": dataset["splits"],
        "t1": dataset["t1"],
        "t2": dataset["t2"],
        "label": dataset["label"],
    }
    chosen.meta.metrics["contributions_example"] = chosen.contributions(te["X"][0])
    results["registered"] = chosen.meta.version
    from ai.ranking import registry
    from storage.database.session import session_scope

    with session_scope() as session:
        row = registry.register(session, chosen)
        if activate:
            registry.activate(session, row.version)
            results["activated"] = row.version
    with mlflow.start_run(run_id=chosen.meta.mlflow_run_id):
        mlflow.log_artifacts(str(registry.store_root() / chosen.meta.version), "model")
        mlflow.set_tag("registered_version", chosen.meta.version)
    (directory / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
    return results


def main(argv: list[str] | None = None) -> int:
    from storage.lake import lake_root

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=lake_root().parent / "training")
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args(argv)
    results = train(args.data, args.activate)
    print(json.dumps({k: results[k] for k in ("models", "baselines", "registered")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
