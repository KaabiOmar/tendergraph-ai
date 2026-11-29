"""Modèle de classement entraîné à partir de zéro (aucun poids préentraîné).

Classifieur supervisé sur le vecteur de `features.py` : `SGDClassifier
(loss="log_loss")` par défaut, comparé à une régression logistique et à une
forêt aléatoire (`ai/training/train.py`). `predict_proba` donne un **indice de
pertinence** sur 100, pas une probabilité de gagner le marché.

Le prétraitement (standardisation) est ajusté sur l'entraînement seul et figé
avec le modèle. La personnalisation (`personalized_copy` + `partial_fit`) ne
modifie qu'une copie ; le modèle global reste inchangé.

Sérialisation : joblib (pickle). On ne charge que des fichiers écrits par ce
code et dont l'empreinte SHA-256 correspond à `meta.json`.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression, SGDClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.utils.class_weight import compute_class_weight

from ai.ranking.features import FEATURE_NAMES, FEATURES_VERSION

KINDS = ("sgd", "logreg", "random_forest")
MODEL_FILE = "model.joblib"
META_FILE = "meta.json"


class ModelIntegrityError(RuntimeError):
    pass


@dataclass
class ModelMeta:
    version: str
    kind: str
    params: dict[str, Any]
    feature_names: list[str] = field(default_factory=lambda: list(FEATURE_NAMES))
    features_version: str = FEATURES_VERSION
    sklearn_version: str = sklearn.__version__
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    metrics: dict[str, Any] = field(default_factory=dict)
    dataset: dict[str, Any] = field(default_factory=dict)
    sha256: str | None = None
    mlflow_run_id: str | None = None


def make_estimator(kind: str, params: dict[str, Any], seed: int = 0):
    if kind == "sgd":
        return SGDClassifier(
            loss="log_loss",
            alpha=params.get("alpha", 1e-4),
            max_iter=params.get("max_iter", 1000),
            tol=1e-4,
            random_state=seed,
        )
    if kind == "logreg":
        return LogisticRegression(C=params.get("C", 1.0), max_iter=2000, random_state=seed)
    if kind == "random_forest":
        return RandomForestClassifier(
            n_estimators=params.get("n_estimators", 300),
            max_depth=params.get("max_depth", 12),
            min_samples_leaf=params.get("min_samples_leaf", 5),
            n_jobs=-1,
            random_state=seed,
        )
    raise ValueError(f"modèle inconnu : {kind}")


class RankingModel:
    def __init__(self, pipeline: Pipeline, meta: ModelMeta) -> None:
        self.pipeline = pipeline
        self.meta = meta

    @classmethod
    def new(cls, kind: str, version: str, params: dict[str, Any] | None = None, seed: int = 0):
        params = params or {}
        pipeline = Pipeline(
            [("scaler", StandardScaler()), ("clf", make_estimator(kind, params, seed))]
        )
        return cls(pipeline, ModelMeta(version=version, kind=kind, params=params))

    # --- apprentissage --------------------------------------------------------------------

    def fit(self, x: np.ndarray, y: np.ndarray) -> RankingModel:
        """Poids de classes « équilibrés » calculés sur l'entraînement puis figés : un
        retour isolé (une seule classe) reste utilisable par `partial_fit`."""
        self._check(x)
        weights = compute_class_weight("balanced", classes=np.array([0, 1]), y=y)
        class_weight = {0: float(weights[0]), 1: float(weights[1])}
        self.pipeline.named_steps["clf"].set_params(class_weight=class_weight)
        self.meta.params = {**self.meta.params, "class_weight": class_weight}
        self.pipeline.fit(x, y)
        return self

    def partial_fit(self, x: np.ndarray, y: np.ndarray) -> RankingModel:
        """Mise à jour incrémentale du classifieur ; la standardisation reste figée."""
        if self.meta.kind != "sgd":
            raise TypeError("partial_fit n'existe que pour le modèle SGD")
        self._check(x)
        clf = self.pipeline.named_steps["clf"]
        scaled = self.pipeline.named_steps["scaler"].transform(x)
        # Même type que les coefficients appris (float32 si entraîné sur du float32)
        if hasattr(clf, "coef_"):
            scaled = scaled.astype(clf.coef_.dtype, copy=False)
        clf.partial_fit(scaled, y, classes=np.array([0, 1]))
        return self

    def personalized_copy(self, version: str) -> RankingModel:
        clone = copy.deepcopy(self)
        clone.meta = copy.deepcopy(self.meta)
        clone.meta.version = version
        clone.meta.sha256 = None
        return clone

    # --- prédiction -----------------------------------------------------------------------

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        self._check(x)
        return self.pipeline.predict_proba(x)[:, 1]

    def relevance(self, x: np.ndarray) -> np.ndarray:
        """Indice de pertinence sur 100 (ni probabilité de gain, ni éligibilité)."""
        return np.round(100 * self.predict_proba(x), 1)

    def rank(self, x: np.ndarray) -> np.ndarray:
        return np.argsort(-self.predict_proba(x), kind="stable")

    def contributions(self, x_row: np.ndarray, top: int = 6) -> list[dict[str, Any]]:
        """Contribution de chaque caractéristique au score (modèles linéaires :
        coefficient x valeur standardisée ; forêt : importance globale)."""
        names = self.meta.feature_names
        clf = self.pipeline.named_steps["clf"]
        scaled = self.pipeline.named_steps["scaler"].transform(x_row.reshape(1, -1))[0]
        if hasattr(clf, "coef_"):
            values = clf.coef_[0] * scaled
            kind = "linear"
        else:
            values = clf.feature_importances_
            kind = "importance"
        order = np.argsort(-np.abs(values))[:top]
        return [
            {
                "feature": names[i],
                "value": round(float(x_row[i]), 4),
                "contribution": round(float(values[i]), 4),
                "kind": kind,
            }
            for i in order
        ]

    def _check(self, x: np.ndarray) -> None:
        if x.ndim != 2 or x.shape[1] != len(self.meta.feature_names):
            raise ValueError(
                f"{x.shape[1] if x.ndim == 2 else '?'} caractéristiques reçues, "
                f"{len(self.meta.feature_names)} attendues"
            )

    # --- persistance ----------------------------------------------------------------------

    def save(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / MODEL_FILE
        joblib.dump(self.pipeline, path)
        self.meta.sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        (directory / META_FILE).write_text(
            json.dumps(asdict(self.meta), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return directory

    @classmethod
    def load(cls, directory: Path) -> RankingModel:
        meta = ModelMeta(**json.loads((directory / META_FILE).read_text(encoding="utf-8")))
        data = (directory / MODEL_FILE).read_bytes()
        if meta.sha256 != hashlib.sha256(data).hexdigest():
            raise ModelIntegrityError(f"empreinte invalide pour {directory}")
        if meta.features_version != FEATURES_VERSION:
            raise ModelIntegrityError(
                f"modèle entraîné sur les caractéristiques v{meta.features_version}, "
                f"code en v{FEATURES_VERSION}"
            )
        pipeline = joblib.load(directory / MODEL_FILE)  # fichier vérifié ci-dessus
        return cls(pipeline, meta)
