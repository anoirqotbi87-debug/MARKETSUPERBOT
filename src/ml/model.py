import hashlib
import hmac
import logging
import math
import os
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)


class NumpyLogisticClassifier:
    def __init__(self, learning_rate=0.1, epochs=300, l2=1e-4, random_state=42):
        self.learning_rate = learning_rate
        self.epochs = epochs
        self.l2 = l2
        self.random_state = random_state
        self.classes_ = np.array([0, 1])
        self.coef_ = None
        self.intercept_ = 0.0
        self.mean_ = None
        self.scale_ = None

    def fit(self, X, y):
        Xv = np.asarray(X, dtype=float)
        yv = np.asarray(y, dtype=float)
        self.mean_ = np.nanmean(Xv, axis=0)
        self.scale_ = np.nanstd(Xv, axis=0)
        self.scale_[self.scale_ == 0] = 1.0
        Xs = (Xv - self.mean_) / self.scale_
        Xs = np.nan_to_num(Xs, nan=0.0, posinf=0.0, neginf=0.0)
        n, d = Xs.shape
        rng = np.random.default_rng(self.random_state)
        w = rng.normal(0, 0.01, d)
        b = 0.0
        for _ in range(self.epochs):
            z = Xs @ w + b
            p = 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))
            err = p - yv
            gw = Xs.T @ err / max(n, 1) + self.l2 * w
            gb = float(np.mean(err))
            w -= self.learning_rate * gw
            b -= self.learning_rate * gb
        self.coef_ = w
        self.intercept_ = float(b)
        return self

    def predict_proba(self, X):
        Xv = np.asarray(X, dtype=float)
        Xs = (Xv - self.mean_) / self.scale_
        Xs = np.nan_to_num(Xs, nan=0.0, posinf=0.0, neginf=0.0)
        z = Xs @ self.coef_ + self.intercept_
        p1 = 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))
        return np.column_stack([1.0 - p1, p1])


def _auc(y_true, proba) -> float:
    y = np.asarray(y_true)
    p = np.asarray(proba, dtype=float)
    pos = p[y == 1]
    neg = p[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return 0.5
    wins = 0.0
    for v in pos:
        wins += float(np.sum(v > neg) + 0.5 * np.sum(v == neg))
    return float(wins / (len(pos) * len(neg)))


def make_model():
    backend = os.environ.get("ML_BACKEND", "numpy").lower()
    if backend == "lightgbm":
        try:
            from lightgbm import LGBMClassifier
            return LGBMClassifier(n_estimators=300, learning_rate=0.03, num_leaves=7, max_depth=3, min_child_samples=100, subsample=0.9, subsample_freq=1, colsample_bytree=0.9, reg_lambda=1.0, random_state=42, verbose=-1)
        except Exception as e:
            log.warning("LightGBM unavailable (%s), fallback numpy logistic", e)
    elif backend == "sklearn":
        try:
            from sklearn.ensemble import HistGradientBoostingClassifier
            return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, random_state=42)
        except Exception as e:
            log.warning("sklearn unavailable (%s), fallback numpy logistic", e)
    return NumpyLogisticClassifier()


class MLModel:
    def __init__(self, threshold: float = 0.62):
        self.model = make_model()
        self.threshold = threshold
        self.trained = False
        self.metrics: dict = {}
        from src.data.features import FEATURES
        self.features = list(FEATURES)

    def train_walk_forward(self, df: pd.DataFrame, path: str | None = None, cost: float | None = None) -> dict:
        from src.data.features import FEATURES, build_features
        from src.ml.evaluation import evaluate_models, make_numpy, promotion_gate
        from src.ml.labels import TRIPLE_HORIZON, triple_barrier_labels

        cost_explicit = cost is not None
        if path and not cost_explicit:
            raise ValueError("Explicit cost is required when saving a model")
        try:
            cost_value = 0.0 if cost is None else float(cost)
        except (TypeError, ValueError) as exc:
            raise ValueError("cost must be a finite non-negative number") from exc
        if not math.isfinite(cost_value) or cost_value < 0:
            raise ValueError("cost must be a finite non-negative number")
        f = build_features(df)
        lab = triple_barrier_labels(f, horizon=TRIPLE_HORIZON, cost=cost_value)
        X = f[FEATURES]
        y = lab["label"]
        mask = X.notna().all(axis=1) & y.notna()
        if int(mask.sum()) < 100:
            raise ValueError(f"not enough rows for training: {int(mask.sum())}")
        ds = {
            "symbol": "single",
            "X": X.loc[mask].to_numpy(dtype=float),
            "y": y.loc[mask].to_numpy(dtype=int),
            "move_atr": lab.loc[mask, "move_atr"].to_numpy(dtype=float),
            "cost_atr": lab.loc[mask, "cost_atr"].to_numpy(dtype=float),
            "row_ids": np.flatnonzero(mask.to_numpy()),
            "n_rows": len(df),
        }
        res = evaluate_models([ds], {"numpy_logistic": make_numpy}, threshold=self.threshold, horizon=TRIPLE_HORIZON)
        pooled = dict(res["numpy_logistic"]["pooled"])
        self.model.fit(ds["X"], ds["y"])
        self.metrics = {
            "accuracy": pooled.get("accuracy", 0.0),
            "auc": pooled.get("auc", 0.5),
            "logloss": pooled.get("logloss", 0.0),
            "brier": pooled.get("brier", 0.0),
            "selective_coverage": pooled.get("selective_coverage", 0.0),
            "selective_accuracy": pooled.get("selective_accuracy", 0.0),
            "selective_net_expectancy_atr": pooled.get("selective_net_expectancy_atr", 0.0),
            "train_rows": int(len(ds["y"])),
            "test_rows": int(pooled.get("n", 0)),
            "cost": cost_value,
            "cost_explicit": cost_explicit,
            "protocol": "purged_expanding_walk_forward_triple_barrier",
            "promoted": False,
        }
        self.trained = True
        if path:
            if not promotion_gate(res["numpy_logistic"]):
                self.trained = False
                return self.metrics
            self.metrics["promoted"] = True
            self.save(path)
        return self.metrics

    def predict_proba_latest(self, df: pd.DataFrame) -> float:
        from src.data.features import build_features
        if not self.trained or df is None or df.empty:
            return 0.5
        f = build_features(df)
        if any(col not in f.columns for col in self.features):
            return 0.5
        X = f[self.features].iloc[[-1]]
        if X.isna().any().any():
            return 0.5
        coef = getattr(self.model, "coef_", None)
        if coef is not None and np.asarray(coef).size != X.shape[1]:
            return 0.5
        n_feat = getattr(self.model, "n_features_in_", None)
        if n_feat is not None and int(n_feat) != X.shape[1]:
            return 0.5
        if hasattr(self.model, "classes_") and len(self.model.classes_) < 2:
            return float(self.model.classes_[0])
        try:
            return float(self.model.predict_proba(X)[0, list(self.model.classes_).index(1)])
        except Exception:
            return 0.5

    def save(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            pickle.dump({"model": self.model, "metrics": self.metrics, "features": self.features, "threshold": self.threshold}, fh)
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        Path(str(path) + ".sha256").write_text(digest + "\n", encoding="ascii")

    def load(self, path: str, expected_sha256: str | None = None) -> bool:
        p = Path(path)
        if not p.exists():
            return False
        checksum = Path(str(p) + ".sha256")
        if not expected_sha256 or len(expected_sha256.strip()) != 64:
            log.warning("Model artifact rejected: trusted ML_MODEL_SHA256 is required")
            return False
        try:
            expected = expected_sha256.strip().lower()
            actual = hashlib.sha256(p.read_bytes()).hexdigest()
            if not expected or not hmac.compare_digest(actual, expected):
                log.warning("Model artifact rejected: SHA-256 verification failed")
                return False
            if checksum.exists() and not hmac.compare_digest(checksum.read_text(encoding="ascii").strip().lower(), expected):
                log.warning("Model artifact rejected: checksum sidecar does not match trusted digest")
                return False
            with open(p, "rb") as fh:
                data = pickle.load(fh)
        except Exception as e:
            log.warning("Model artifact rejected: %s", e)
            return False
        self.model = data["model"]
        self.metrics = data.get("metrics", {})
        self.features = data.get("features", self.features)
        self.threshold = data.get("threshold", self.threshold)
        self.trained = True
        return True
