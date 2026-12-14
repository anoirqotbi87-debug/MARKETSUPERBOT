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
from src.ml.evaluation import compute_metrics, evaluate_models, make_lightgbm_calibrated, make_numpy, purged_expanding_folds
from src.ml.labels import triple_barrier_labels

SYMBOLS = ["EURUSD", "XAUUSD", "BTCUSD", "US30"]
THR = 0.62
ROOT = Path(__file__).resolve().parents[1]
report = {"artifact_sha256_before": hashlib.sha256((ROOT / "runtime" / "model.pkl").read_bytes()).hexdigest()}


def fmt(m):
    return (
        f"n={m.get('n', 0)} acc={m.get('accuracy', 0):.4f} auc={m.get('auc', 0):.4f} "
        f"ll={m.get('logloss', 0):.4f} br={m.get('brier', 0):.4f} "
        f"fa={m.get('frac_above', 0):.3f} fb={m.get('frac_below', 0):.3f} "
        f"selcov={m.get('selective_coverage', 0):.3f} selacc={m.get('selective_accuracy', 0):.4f} "
        f"selexp={m.get('selective_net_expectancy_atr', 0):+.4f} seln={m.get('selective_n', 0)}"
    )


def gate(name, m):
    ok = m.get("auc", 0) > 0.55 and m.get("selective_net_expectancy_atr", 0) > 0 and m.get("selective_coverage", 0) >= 0.01 and m.get("selective_n", 0) >= 30
    print(f"GATE {name}: {'PASS' if ok else 'FAIL'} auc={m.get('auc', 0):.4f} selexp={m.get('selective_net_expectancy_atr', 0):+.4f} seln={m.get('selective_n', 0)}")
    return ok


def build_ds(sym, f, cost, horizon, mult):
    lab = triple_barrier_labels(f, horizon=horizon, atr_mult=mult, cost=cost)
    X = f[FEATURES]
    mask = X.notna().all(axis=1) & lab["label"].notna()
    hours = pd.to_datetime(f["time"]).dt.hour.to_numpy()
    atr_pct = f["atr_pct"]
    atr_rel = (atr_pct / atr_pct.rolling(100, min_periods=20).median()).to_numpy()
    ds = {
        "symbol": sym,
        "X": X.loc[mask].to_numpy(dtype=float),
        "y": lab.loc[mask, "label"].to_numpy(dtype=int),
        "move_atr": lab.loc[mask, "move_atr"].to_numpy(dtype=float),
        "cost_atr": lab.loc[mask, "cost_atr"].to_numpy(dtype=float),
        "hour": hours[mask.to_numpy()],
        "atr_pct": atr_pct.loc[mask].to_numpy(dtype=float),
        "atr_rel": atr_rel[mask.to_numpy()],
        "trend_abs": np.abs(f.loc[mask, "ret_20_atr"].to_numpy(dtype=float)),
    }
    return ds


def oof_rows(datasets, maker, horizon=12):
    rows = []
    for ds in datasets:
        X, y = ds["X"], ds["y"]
        for fi, (tr_end, te_s, te_e) in enumerate(purged_expanding_folds(len(X), horizon=horizon)):
            model = maker()
            model.fit(X[:tr_end], y[:tr_end])
            p = model.predict_proba(X[te_s:te_e])[:, list(model.classes_).index(1)]
            for j, idx in enumerate(range(te_s, te_e)):
                rows.append({
                    "symbol": ds["symbol"], "fold": fi, "y": int(y[idx]), "p": float(p[j]),
                    "move": float(ds["move_atr"][idx]), "cost": float(ds["cost_atr"][idx]),
                    "hour": int(ds["hour"][idx]), "atr_rel": float(ds["atr_rel"][idx]),
                    "trend_abs": float(ds["trend_abs"][idx]),
                })
    return pd.DataFrame(rows)


def slice_metrics(df, mask, label):
    sub = df[mask]
    if len(sub) < 30:
        print(f"  SLICE {label}: n={len(sub)} insufficient")
        return None
    m = compute_metrics(sub["y"].to_numpy(), sub["p"].to_numpy(), sub["move"].to_numpy(), sub["cost"].to_numpy(), THR)
    print(f"  SLICE {label}: {fmt(m)}")
    return m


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
        print(f"{sym}: bars={len(df)} tick_spread_pts={tick.spread_points} median_hist_spread_pts={med_spread_pts} cost={costs[sym]} hour_range={pd.to_datetime(df['time']).dt.hour.min()}-{pd.to_datetime(df['time']).dt.hour.max()}")
    await bridge.shutdown()

    base = [build_ds(sym, feats[sym], costs[sym], 12, 1.0) for sym in SYMBOLS]
    for ds in base:
        print(f"BASE {ds['symbol']}: rows={len(ds['y'])} class1={ds['y'].mean():.4f} cost_atr_med={np.median(ds['cost_atr']):.4f} atr_pct_med={np.median(ds['atr_pct']):.6f}")

    print("\n=== A. OOF per-symbol models + conditional slices (lgbm_calibrated) ===")
    oof_lgbm = oof_rows(base, make_lightgbm_calibrated)
    oof_numpy = oof_rows(base, make_numpy)
    for tag, oof in [("numpy", oof_numpy), ("lgbm_cal", oof_lgbm)]:
        m = compute_metrics(oof["y"].to_numpy(), oof["p"].to_numpy(), oof["move"].to_numpy(), oof["cost"].to_numpy(), THR)
        print(f"OOF {tag} pooled: {fmt(m)}")
        gate(f"A-{tag}-pooled", m)
    df = oof_lgbm
    print("-- session slices (lgbm_cal, pooled symbols) --")
    slices = {}
    slices["night_22_06"] = slice_metrics(df, df["hour"].isin([22, 23, 0, 1, 2, 3, 4, 5, 6]), "night_22_06")
    slices["morning_07_11"] = slice_metrics(df, df["hour"].between(7, 11), "morning_07_11")
    slices["midday_12_16"] = slice_metrics(df, df["hour"].between(12, 16), "midday_12_16")
    slices["evening_17_21"] = slice_metrics(df, df["hour"].between(17, 21), "evening_17_21")
    print("-- atr_rel terciles (lgbm_cal pooled) --")
    q1, q2 = df["atr_rel"].quantile([1 / 3, 2 / 3]).tolist()
    slices["atr_low"] = slice_metrics(df, df["atr_rel"] <= q1, "atr_rel_low")
    slices["atr_mid"] = slice_metrics(df, (df["atr_rel"] > q1) & (df["atr_rel"] <= q2), "atr_rel_mid")
    slices["atr_high"] = slice_metrics(df, df["atr_rel"] > q2, "atr_rel_high")
    print("-- trend |ret20_atr| terciles (lgbm_cal pooled) --")
    t1, t2 = df["trend_abs"].quantile([1 / 3, 2 / 3]).tolist()
    slices["trend_low_range"] = slice_metrics(df, df["trend_abs"] <= t1, "trend_low_range")
    slices["trend_mid"] = slice_metrics(df, (df["trend_abs"] > t1) & (df["trend_abs"] <= t2), "trend_mid")
    slices["trend_high"] = slice_metrics(df, df["trend_abs"] > t2, "trend_high")
    print("-- per-symbol session active 07-21 vs night (lgbm_cal) --")
    for sym in SYMBOLS:
        sub = df[df["symbol"] == sym]
        slice_metrics(sub, sub["hour"].between(7, 21), f"{sym}_active07_21")
        slice_metrics(sub, sub["hour"].isin([22, 23, 0, 1, 2, 3, 4, 5, 6]), f"{sym}_night")
    print("-- fold variance lgbm_cal pooled --")
    fold_rows = []
    for fi, sub in df.groupby("fold"):
        m = compute_metrics(sub["y"].to_numpy(), sub["p"].to_numpy(), sub["move"].to_numpy(), sub["cost"].to_numpy(), THR)
        fold_rows.append(m)
        print(f"  fold{fi}: {fmt(m)}")
    fold_auc_std = float(np.std([m["auc"] for m in fold_rows]))
    fold_exp_std = float(np.std([m["selective_net_expectancy_atr"] for m in fold_rows]))
    print(f"  fold AUC std={fold_auc_std:.4f} sel_exp std={fold_exp_std:.4f} (means: auc={np.mean([m['auc'] for m in fold_rows]):.4f} exp={np.mean([m['selective_net_expectancy_atr'] for m in fold_rows]):+.4f})")

    print("\n=== B. Session-filtered training (rows 07-21 only, purged on filtered seq) ===")
    filt = []
    for ds in base:
        m = (ds["hour"] >= 7) & (ds["hour"] <= 21)
        filt.append({k: (v[m] if isinstance(v, np.ndarray) else v) for k, v in ds.items()})
        print(f"  {ds['symbol']}: {int(m.sum())}/{len(ds['y'])} rows kept")
    res_filt = evaluate_models(filt, {"numpy": make_numpy, "lgbm_cal": make_lightgbm_calibrated}, threshold=THR, horizon=12)
    for name, res in res_filt.items():
        print(f"SESSION-FILTERED {name} pooled: {fmt(res['pooled'])}")
        gate(f"B-{name}", res["pooled"])
        for sym, m in res["per_symbol"].items():
            print(f"  {sym}: {fmt(m)}")

    print("\n=== C. Horizon/barrier grid per symbol (numpy screen) ===")
    grid = {}
    for horizon, mult in [(6, 1.0), (12, 0.75), (12, 1.0), (12, 1.5), (24, 1.0), (24, 1.5)]:
        dss = [build_ds(sym, feats[sym], costs[sym], horizon, mult) for sym in SYMBOLS]
        res = evaluate_models(dss, {"numpy": make_numpy}, threshold=THR, horizon=horizon)
        pooled = res["numpy"]["pooled"]
        print(f"H={horizon} mult={mult} pooled: {fmt(pooled)}")
        gate(f"C-H{horizon}-m{mult}", pooled)
        grid[f"H{horizon}_m{mult}"] = {"pooled": pooled}
        for sym, m in res["numpy"]["per_symbol"].items():
            print(f"  {sym}: {fmt(m)}")
            grid[f"H{horizon}_m{mult}"][sym] = m
            if m.get("auc", 0) > 0.55 and m.get("selective_net_expectancy_atr", 0) > 0 and m.get("selective_n", 0) >= 30:
                print(f"  *** SYMBOL-LEVEL GATE PASS {sym} H={horizon} mult={mult}")

    print("\n=== D. Pooled single model vs per-symbol models (base labels) ===")
    fold_lists = {ds["symbol"]: purged_expanding_folds(len(ds["y"]), horizon=12) for ds in base}
    for maker_name, maker in [("numpy", make_numpy), ("lgbm_cal", make_lightgbm_calibrated)]:
        rows = []
        for fi in range(5):
            Xtr = np.vstack([ds["X"][: fold_lists[ds["symbol"]][fi][0]] for ds in base])
            ytr = np.concatenate([ds["y"][: fold_lists[ds["symbol"]][fi][0]] for ds in base])
            model = maker()
            model.fit(Xtr, ytr)
            for ds in base:
                te_s, te_e = fold_lists[ds["symbol"]][fi][1], fold_lists[ds["symbol"]][fi][2]
                p = model.predict_proba(ds["X"][te_s:te_e])[:, list(model.classes_).index(1)]
                for j, idx in enumerate(range(te_s, te_e)):
                    rows.append({"symbol": ds["symbol"], "y": int(ds["y"][idx]), "p": float(p[j]), "move": float(ds["move_atr"][idx]), "cost": float(ds["cost_atr"][idx])})
        odf = pd.DataFrame(rows)
        m = compute_metrics(odf["y"].to_numpy(), odf["p"].to_numpy(), odf["move"].to_numpy(), odf["cost"].to_numpy(), THR)
        print(f"POOLED-MODEL {maker_name}: {fmt(m)}")
        gate(f"D-{maker_name}", m)
        for sym, sub in odf.groupby("symbol"):
            mm = compute_metrics(sub["y"].to_numpy(), sub["p"].to_numpy(), sub["move"].to_numpy(), sub["cost"].to_numpy(), THR)
            print(f"  {sym}: {fmt(mm)}")
        grid[f"pooled_model_{maker_name}"] = m

    report["slices_lgbm"] = {k: v for k, v in slices.items() if v}
    report["fold_auc_std"] = fold_auc_std
    report["fold_selsexp_std"] = fold_exp_std
    report["session_filtered"] = res_filt
    report["horizon_grid_numpy"] = grid
    report["costs_price"] = costs
    report["artifact_sha256_after"] = hashlib.sha256((ROOT / "runtime" / "model.pkl").read_bytes()).hexdigest()
    out = ROOT / "runtime" / "ml_edge_exploration.json"
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"\nReport: {out} artifact_unchanged={report['artifact_sha256_before'] == report['artifact_sha256_after']}")
    print("EXPLORE_DONE_NO_ORDER_NO_ARTIFACT_WRITE")


asyncio.run(main())
