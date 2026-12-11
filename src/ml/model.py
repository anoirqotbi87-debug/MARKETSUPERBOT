import logging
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
            return LGBMClassifier(n_estimators=200, learning_rate=0.05, subsample=0.9, colsample_bytree=0.9, random_state=42, verbose=-1)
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
        self.features = FEATURES + ["ema_gap"]

    def train_walk_forward(self, df: pd.DataFrame, path: str | None = None) -> dict:
        from src.data.features import feature_matrix
        X, y = feature_matrix(df)
        if len(X) < 100:
            raise ValueError(f"not enough rows for training: {len(X)}")
        split = int(len(X) * 0.8)
        Xtr, Xte, ytr, yte = X.iloc[:split], X.iloc[split:], y.iloc[:split], y.iloc[split:]
        self.model.fit(Xtr, ytr)
        if hasattr(self.model, "classes_") and len(self.model.classes_) > 1:
            proba = self.model.predict_proba(Xte)[:, 1]
        else:
            proba = np.zeros(len(Xte))
        pred = (proba >= 0.5).astype(int)
        acc = float(np.mean(pred == np.asarray(yte))) if len(yte) else 0.0
        self.metrics = {"accuracy": acc, "auc": _auc(yte, proba), "train_rows": int(len(Xtr)), "test_rows": int(len(Xte))}
        self.trained = True
        if path:
            self.save(path)
        return self.metrics

    def predict_proba_latest(self, df: pd.DataFrame) -> float:
        from src.data.features import build_features
        if not self.trained or df is None or df.empty:
            return 0.5
        f = build_features(df)
        X = f[self.features].iloc[[-1]]
        if X.isna().any().any():
            return 0.5
        if hasattr(self.model, "classes_") and len(self.model.classes_) < 2:
            return float(self.model.classes_[0])
        return float(self.model.predict_proba(X)[0, list(self.model.classes_).index(1)])

    def save(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            pickle.dump({"model": self.model, "metrics": self.metrics, "features": self.features, "threshold": self.threshold}, fh)

    def load(self, path: str) -> bool:
        p = Path(path)
        if not p.exists():
            return False
        with open(p, "rb") as fh:
            data = pickle.load(fh)
        self.model = data["model"]
        self.metrics = data.get("metrics", {})
        self.features = data.get("features", self.features)
        self.threshold = data.get("threshold", self.threshold)
        self.trained = True
        return True
