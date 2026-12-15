import asyncio
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd
from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
from src.core.config import get_settings
from src.data.features import FEATURES, build_features
from src.ml.evaluation import (
    CalibratedLightGBM,
    NumpyLogisticClassifier,
    compute_metrics,
    purged_expanding_folds,
)
from src.ml.labels import triple_barrier_labels

SYMBOLS = ["EURUSD", "XAUUSD", "BTCUSD", "US30"]
THR = 0.62
HORIZON = 12
ATR_MULT = 1.0
ROOT = Path(__file__).resolve().parents[1]
BEFORE_SHA = hashlib.sha256((ROOT / "runtime" / "model.pkl").read_bytes()).hexdigest()

ASSET_CLASS = {
    "EURUSD": "forex",
    "XAUUSD": "metals",
    "BTCUSD": "crypto",
    "US30": "indices",
}


def fmt(m):
    return (
        f"n={m.get('n', 0)} acc={m.get('accuracy', 0):.4f} auc={m.get('auc', 0):.4f} "
        f"ll={m.get('logloss', 0):.4f} br={m.get('brier', 0):.4f} "
        f"pf={m.get('profit_factor', 0):.3f} maxdd={m.get('max_drawdown_atr', 0):+.4f} "
        f"selcov={m.get('selective_coverage', 0):.3f} selacc={m.get('selective_accuracy', 0):.4f} "
        f"selexp={m.get('selective_net_expectancy_atr', 0):+.4f} seln={m.get('selective_n', 0)}"
    )


def gate_ok(m):
    return (
        m.get("auc", 0) > 0.55
        and m.get("selective_net_expectancy_atr", 0) > 0
        and m.get("selective_coverage", 0) >= 0.01
        and m.get("selective_n", 0) >= 30
    )


def build_ds(sym, f, cost, horizon, mult):
    lab = triple_barrier_labels(f, horizon=horizon, atr_mult=mult, cost=cost)
    X = f[FEATURES]
    mask = X.notna().all(axis=1) & lab["label"].notna()
    ds = {
        "symbol": sym,
        "asset_class": ASSET_CLASS[sym],
        "X": X.loc[mask].to_numpy(dtype=float),
        "y": lab.loc[mask, "label"].to_numpy(dtype=int),
        "move_atr": lab.loc[mask, "move_atr"].to_numpy(dtype=float),
        "cost_atr": lab.loc[mask, "cost_atr"].to_numpy(dtype=float),
    }
    return ds


def oof_per_asset_class(datasets, maker, horizon=HORIZON, n_folds=5):
    """Walk-forward OOF trained separately per asset class; returns pooled OOF rows + per-class metrics."""
    by_class = {}
    for ds in datasets:
        by_class.setdefault(ds["asset_class"], []).append(ds)

    rows = []
    per_class = {}
    for cls, class_ds in by_class.items():
        class_rows = []
        for ds in class_ds:
            X, y = ds["X"], ds["y"]
            folds = purged_expanding_folds(len(X), horizon=horizon, n_folds=n_folds)
            for fi, (tr_end, te_s, te_e) in enumerate(folds):
                model = maker()
                model.fit(X[:tr_end], y[:tr_end])
                proba = model.predict_proba(X[te_s:te_e])
                classes = list(model.classes_)
                p1 = proba[:, classes.index(1)] if 1 in classes else np.zeros(te_e - te_s)
                for j, idx in enumerate(range(te_s, te_e)):
                    class_rows.append({
                        "symbol": ds["symbol"],
                        "asset_class": cls,
                        "fold": fi,
                        "y": int(y[idx]),
                        "p": float(p1[j]),
                        "move": float(ds["move_atr"][idx]),
                        "cost": float(ds["cost_atr"][idx]),
                    })
        rows.extend(class_rows)
        if class_rows:
            cr = pd.DataFrame(class_rows)
            per_class[cls] = compute_metrics(
                cr["y"].to_numpy(), cr["p"].to_numpy(),
                cr["move"].to_numpy(), cr["cost"].to_numpy(), THR,
            )
    return pd.DataFrame(rows), per_class


def profit_factor_and_drawdown(df, mask):
    """Profit factor (gross profit / gross loss, net of cost) and max drawdown in ATR units."""
    sub = df[mask]
    if len(sub) == 0:
        return 0.0, 0.0, 0.0
    pnl = sub["move"].to_numpy() - sub["cost"].to_numpy()
    gross_profit = float(np.sum(pnl[pnl > 0]))
    gross_loss = float(np.sum(np.abs(pnl[pnl < 0])))
    pf = gross_profit / gross_loss if gross_loss > 0 else (float("inf") if gross_profit > 0 else 0.0)
    cumulative = np.cumsum(pnl)
    running_max = np.maximum.accumulate(cumulative)
    drawdown = cumulative - running_max
    maxdd = float(np.min(drawdown)) if len(drawdown) > 0 else 0.0
    return pf, maxdd, float(np.sum(pnl))


async def main():
    s = get_settings()
    bridge = ExnessMT5Bridge(s, dry_run=False)
    await bridge.connect()
    acct = await bridge.account()
    mode = str(getattr(acct.trade_mode, "value", acct.trade_mode)).upper()
    print(f"Account mode={mode} login={acct.login} server={acct.server}")
    assert "DEMO" in mode, "DEMO only"

    feats, costs = {}, {}
    for sym in SYMBOLS:
        await bridge.resolve_symbol(sym)
        tick = await bridge.tick(sym)
        df = await bridge.rates(sym, count=2000)
        med_spread_pts = float(df["spread"].median()) if "spread" in df.columns else float(tick.spread_points)
        costs[sym] = float(med_spread_pts * tick.point) if tick.point else 0.0
        feats[sym] = build_features(df)
        print(f"{sym}: bars={len(df)} tick_spread_pts={tick.spread_points} median_hist_spread_pts={med_spread_pts} cost={costs[sym]}")
    await bridge.shutdown()

    base = [build_ds(sym, feats[sym], costs[sym], HORIZON, ATR_MULT) for sym in SYMBOLS]
    for ds in base:
        print(f"BASE {ds['symbol']} ({ds['asset_class']}): rows={len(ds['y'])} class1={ds['y'].mean():.4f} cost_atr_med={np.median(ds['cost_atr']):.4f}")

    report = {
        "artifact_sha256_before": BEFORE_SHA,
        "horizon": HORIZON,
        "atr_mult": ATR_MULT,
        "threshold": THR,
        "costs_price": costs,
    }

    print("\n=== Round 4: Per-asset-class walk-forward (numpy + lgbm_calibrated) ===")
    all_class_rows = []
    for maker_name, maker in [("numpy", NumpyLogisticClassifier), ("lgbm_cal", CalibratedLightGBM)]:
        oof_df, per_class = oof_per_asset_class(base, maker)
        pooled_m = compute_metrics(
            oof_df["y"].to_numpy(), oof_df["p"].to_numpy(),
            oof_df["move"].to_numpy(), oof_df["cost"].to_numpy(), THR,
        )
        pooled_m["profit_factor"], pooled_m["max_drawdown_atr"], pooled_m["net_pnl_atr"] = profit_factor_and_drawdown(
            oof_df, oof_df["y"].notna()
        )
        pooled_ok = gate_ok(pooled_m)
        print(f"\n-- {maker_name} pooled (all classes): {fmt(pooled_m)} GATE={'PASS' if pooled_ok else 'FAIL'}")

        # Per-class breakdown
        for cls in sorted(per_class.keys()):
            cm = per_class[cls]
            cm_pf, cm_maxdd, cm_net = profit_factor_and_drawdown(
                oof_df[oof_df["asset_class"] == cls], oof_df[oof_df["asset_class"] == cls]["y"].notna()
            )
            cm["profit_factor"] = cm_pf
            cm["max_drawdown_atr"] = cm_maxdd
            cm["net_pnl_atr"] = cm_net
            cm_ok = gate_ok(cm)
            print(f"  {maker_name} class={cls}: {fmt(cm)} GATE={'PASS' if cm_ok else 'FAIL'}")

        # Stability: AUC std across folds per class
        print(f"  {maker_name} fold stability per class:")
        by_class = {}
        for _, r in oof_df.iterrows():
            by_class.setdefault(r["asset_class"], []).append(r)
        for cls in sorted(by_class.keys()):
            cls_df = pd.DataFrame(by_class[cls])
            fold_aucs = []
            for fi in sorted(cls_df["fold"].unique()):
                sub = cls_df[cls_df["fold"] == fi]
                if len(sub) >= 10:
                    fm = compute_metrics(
                        sub["y"].to_numpy(), sub["p"].to_numpy(),
                        sub["move"].to_numpy(), sub["cost"].to_numpy(), THR,
                    )
                    fold_aucs.append(fm["auc"])
            if fold_aucs:
                print(f"    class={cls} folds={len(fold_aucs)} auc_mean={np.mean(fold_aucs):.4f} auc_std={np.std(fold_aucs):.4f} auc_min={np.min(fold_aucs):.4f} auc_max={np.max(fold_aucs):.4f}")

        all_class_rows.append((maker_name, oof_df, per_class, pooled_m))

    report["per_class"] = {}
    for maker_name, oof_df, per_class, pooled_m in all_class_rows:
        report["per_class"][maker_name] = {
            "pooled": pooled_m,
            "per_class": per_class,
        }

    report["artifact_sha256_after"] = hashlib.sha256((ROOT / "runtime" / "model.pkl").read_bytes()).hexdigest()
    out = ROOT / "runtime" / "ml_round4_exploration.json"
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"\nReport: {out} artifact_unchanged={report['artifact_sha256_before'] == report['artifact_sha256_after']}")
    print("EXPLORE_ROUND4_DONE_NO_ORDER_NO_ARTIFACT_WRITE")


asyncio.run(main())
