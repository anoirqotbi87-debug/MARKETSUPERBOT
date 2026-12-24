import numpy as np
from sklearn.linear_model import LogisticRegression

from src.ml.model import NumpyLogisticClassifier, _auc


class CalibratedLightGBM:
    def __init__(self, horizon: int = 12):
        self.horizon = horizon
        self.base_ = None
        self.calibrator_ = None
        self.classes_ = np.array([0, 1])

    def _make_base(self):
        from lightgbm import LGBMClassifier

        return LGBMClassifier(
            n_estimators=300,
            learning_rate=0.03,
            num_leaves=7,
            max_depth=3,
            min_child_samples=100,
            subsample=0.9,
            subsample_freq=1,
            colsample_bytree=0.9,
            reg_lambda=1.0,
            random_state=42,
            verbose=-1,
        )

    def fit(self, X, y):
        Xv = np.asarray(X, dtype=float)
        yv = np.asarray(y, dtype=int)
        n = len(Xv)
        calib_start = int(n * 0.75)
        fit_end = calib_start - self.horizon
        if fit_end < 10:
            raise ValueError("not enough rows for calibration embargo")
        self.base_ = self._make_base()
        self.base_.fit(Xv[:fit_end], yv[:fit_end])
        p_cal = self.base_.predict_proba(Xv[calib_start:])[:, 1]
        p_cal = np.clip(p_cal, 1e-6, 1 - 1e-6)
        z = np.log(p_cal / (1 - p_cal)).reshape(-1, 1)
        self.calibrator_ = LogisticRegression(C=1.0, solver="lbfgs")
        self.calibrator_.fit(z, yv[calib_start:])
        self.base_ = self._make_base()
        self.base_.fit(Xv, yv)
        return self

    def predict_proba(self, X):
        p = self.base_.predict_proba(np.asarray(X, dtype=float))[:, 1]
        p = np.clip(p, 1e-6, 1 - 1e-6)
        z = np.log(p / (1 - p)).reshape(-1, 1)
        p1 = self.calibrator_.predict_proba(z)[:, 1]
        return np.column_stack([1.0 - p1, p1])


def purged_expanding_folds(n: int, horizon: int = 12, n_folds: int = 5, start_frac: float = 0.5):
    folds = []
    edges = [start_frac + (1.0 - start_frac) * i / n_folds for i in range(n_folds + 1)]
    for i in range(n_folds):
        test_start = int(n * edges[i])
        test_end = int(n * edges[i + 1]) if i < n_folds - 1 else n
        train_end = test_start - horizon
        if train_end < 50 or test_end <= test_start:
            continue
        folds.append((train_end, test_start, test_end))
    return folds


def compute_metrics(y, p, move_atr, cost_atr, threshold: float = 0.62) -> dict:
    yv = np.asarray(y, dtype=int)
    pv = np.asarray(p, dtype=float)
    mv = np.asarray(move_atr, dtype=float)
    cv = np.asarray(cost_atr, dtype=float)
    n = len(yv)
    if n == 0:
        return {"n": 0, "accuracy": 0.0, "auc": 0.5, "logloss": 0.0, "brier": 0.0}
    pc = np.clip(pv, 1e-12, 1 - 1e-12)
    logloss = float(-np.mean(yv * np.log(pc) + (1 - yv) * np.log(1 - pc)))
    brier = float(np.mean((pv - yv) ** 2))
    pred = (pv >= 0.5).astype(int)
    acc = float(np.mean(pred == yv))
    above = pv >= threshold
    below = pv <= (1.0 - threshold)
    selective = above | below
    direction = np.where(above, 1.0, -1.0)
    directed_payoff = direction * mv - cv
    sel_n = int(np.sum(selective))
    if sel_n:
        want_up = above[selective]
        sel_acc = float(np.mean(want_up == (yv[selective] == 1)))
        sel_exp = float(np.mean(directed_payoff[selective]))
    else:
        sel_acc = 0.0
        sel_exp = 0.0
    return {
        "n": int(n),
        "accuracy": acc,
        "auc": float(_auc(yv, pv)),
        "logloss": logloss,
        "brier": brier,
        "frac_above": float(np.mean(above)),
        "frac_below": float(np.mean(below)),
        "selective_coverage": float(np.mean(selective)),
        "selective_accuracy": sel_acc,
        "selective_net_expectancy_atr": sel_exp,
        "selective_n": sel_n,
    }


def evaluate_models(datasets: list[dict], makers: dict, threshold: float = 0.62, horizon: int = 12, n_folds: int = 5) -> dict:
    results = {}
    for name, maker in makers.items():
        oof = {ds["symbol"]: {"y": [], "p": [], "move": [], "cost": []} for ds in datasets}
        folds = {ds["symbol"]: [] for ds in datasets}
        for ds in datasets:
            X = np.asarray(ds["X"], dtype=float)
            y = np.asarray(ds["y"], dtype=int)
            mv = np.asarray(ds["move_atr"], dtype=float)
            cv = np.asarray(ds["cost_atr"], dtype=float)
            if "row_ids" in ds:
                row_ids = np.asarray(ds["row_ids"], dtype=int)
                default_n_rows = int(row_ids[-1]) + 1 if len(row_ids) else 0
                n_rows = int(ds.get("n_rows", default_n_rows))
            else:
                row_ids = np.arange(len(X))
                n_rows = len(X)
            if len(row_ids) != len(X):
                raise ValueError("row_ids must match the number of dataset rows")
            for train_end, test_start, test_end in purged_expanding_folds(n_rows, horizon=horizon, n_folds=n_folds):
                train_rows = np.flatnonzero(row_ids < train_end)
                test_rows = np.flatnonzero((row_ids >= test_start) & (row_ids < test_end))
                if not len(train_rows) or not len(test_rows):
                    continue
                model = maker()
                model.fit(X[train_rows], y[train_rows])
                proba = model.predict_proba(X[test_rows])
                classes = list(model.classes_)
                p1 = proba[:, classes.index(1)] if 1 in classes else np.zeros(len(test_rows))
                oof[ds["symbol"]]["y"].append(y[test_rows])
                oof[ds["symbol"]]["p"].append(p1)
                oof[ds["symbol"]]["move"].append(mv[test_rows])
                oof[ds["symbol"]]["cost"].append(cv[test_rows])
                fold_metrics = compute_metrics(y[test_rows], p1, mv[test_rows], cv[test_rows], threshold)
                fold_metrics.update({"train_end": train_end, "test_start": test_start, "test_end": test_end})
                folds[ds["symbol"]].append(fold_metrics)
        per_symbol = {}
        all_y, all_p, all_m, all_c = [], [], [], []
        for sym, parts in oof.items():
            if not parts["y"]:
                continue
            yy = np.concatenate(parts["y"])
            pp = np.concatenate(parts["p"])
            mm = np.concatenate(parts["move"])
            cc = np.concatenate(parts["cost"])
            per_symbol[sym] = compute_metrics(yy, pp, mm, cc, threshold)
            all_y.append(yy)
            all_p.append(pp)
            all_m.append(mm)
            all_c.append(cc)
        pooled = compute_metrics(np.concatenate(all_y), np.concatenate(all_p), np.concatenate(all_m), np.concatenate(all_c), threshold) if all_y else {}
        results[name] = {"pooled": pooled, "per_symbol": per_symbol, "folds": folds}
    return results


def passes_promotion_gate(metrics: dict) -> bool:
    return bool(metrics) and (
        metrics.get("auc", 0.0) > 0.55
        and metrics.get("selective_net_expectancy_atr", 0.0) > 0
        and metrics.get("selective_coverage", 0.0) >= 0.01
        and metrics.get("selective_n", 0) >= 30
    )


def promotion_gate(result: dict) -> bool:
    if not passes_promotion_gate(result.get("pooled", {})):
        return False
    per_symbol = result.get("per_symbol", {})
    folds = result.get("folds", {})
    if not per_symbol or set(per_symbol) != set(folds):
        return False
    for symbol, metrics in per_symbol.items():
        symbol_folds = folds.get(symbol, [])
        if not passes_promotion_gate(metrics) or not symbol_folds:
            return False
        if not all(passes_promotion_gate(fold) for fold in symbol_folds):
            return False
    return True


def make_numpy():
    return NumpyLogisticClassifier()


def make_lightgbm_calibrated():
    return CalibratedLightGBM()
