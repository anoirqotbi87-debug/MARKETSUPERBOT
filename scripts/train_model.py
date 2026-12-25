import asyncio
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
from src.core.config import get_settings
from src.data.features import FEATURES, build_features
from src.ml.costs import training_cost_components
from src.ml.evaluation import (
    evaluate_models,
    make_lightgbm_calibrated,
    make_numpy,
    passes_promotion_gate,
    promotion_gate,
)
from src.ml.labels import TRIPLE_ATR_MULT, TRIPLE_HORIZON, triple_barrier_labels
from src.ml.model import MLModel


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fmt(m: dict) -> str:
    return (
        f"n={m.get('n', 0)} acc={m.get('accuracy', 0.0):.4f} auc={m.get('auc', 0.0):.4f} "
        f"logloss={m.get('logloss', 0.0):.4f} brier={m.get('brier', 0.0):.4f} "
        f"frac>={0.62}={m.get('frac_above', 0.0):.3f} frac<={0.38}={m.get('frac_below', 0.0):.3f} "
        f"sel_cov={m.get('selective_coverage', 0.0):.3f} sel_acc={m.get('selective_accuracy', 0.0):.4f} "
        f"sel_net_exp_atr={m.get('selective_net_expectancy_atr', 0.0):.4f} sel_n={m.get('selective_n', 0)}"
    )


async def train_model():
    s = get_settings()
    print(f"Settings: symbols={s.symbol_list}, timeframe={s.timeframe}, threshold={s.ml_threshold}")
    cost_fields = ("ml_commission_bps", "ml_slippage_points", "ml_swap_per_lot")
    missing_costs = [name for name in cost_fields if getattr(s, name, None) is None]
    if missing_costs:
        print(f"ABORT: explicit ML cost assumptions required: {', '.join(missing_costs)}")
        return
    cost_assumptions = {
        "commission_bps_per_side": s.ml_commission_bps,
        "slippage_points_per_fill": s.ml_slippage_points,
        "swap_per_lot_for_holding_period": s.ml_swap_per_lot,
        "financing_or_swap_included": bool(s.ml_swap_per_lot and s.ml_swap_per_lot > 0),
        "cost_unit": "price_units_per_trade",
    }
    artifact = Path(s.ml_model_path)
    backup = artifact.read_bytes() if artifact.exists() else None
    sha_before = _sha256(backup) if backup is not None else None
    print(f"Artifact before: {artifact} sha256={sha_before}")

    bridge = ExnessMT5Bridge(s, dry_run=False)
    report = {"threshold": s.ml_threshold, "horizon": TRIPLE_HORIZON, "atr_mult": TRIPLE_ATR_MULT, "cost_assumptions": cost_assumptions, "costs": {}, "models": {}, "promoted": False}
    try:
        await bridge.connect()
        acct = await bridge.account()
        mode = str(getattr(acct.trade_mode, "value", acct.trade_mode)).upper()
        print(f"Account: login={acct.login} server={acct.server} currency={acct.currency} mode={mode}")
        if "DEMO" not in mode:
            print("ABORT: terminal not in DEMO mode — training requires read-only DEMO data collection")
            return

        datasets = []
        for sym in s.symbol_list:
            print(f"\n--- {sym} ---")
            try:
                resolved = await bridge.resolve_symbol(sym)
                resolved_spec = await bridge.spec(sym)
                tick = await bridge.tick(sym)
                df = await bridge.rates(sym, count=2000)
                if tick is None or not getattr(tick, "point", None):
                    print(f"Skipped {sym}: tick or point unavailable")
                    continue
                med_spread_pts = float(df["spread"].median()) if "spread" in df.columns else float(tick.spread_points)
                reference_price = float(getattr(tick, "bid", None) or getattr(tick, "ask", None) or df["close"].iloc[-1])
                components = training_cost_components(
                    med_spread_pts,
                    tick.point,
                    slippage_points=s.ml_slippage_points,
                    commission_bps=s.ml_commission_bps,
                    reference_price=reference_price,
                    spec=resolved_spec,
                    swap_per_lot=s.ml_swap_per_lot,
                )
                cost = float(components["total"])
                report["costs"][sym] = {**components, "spread_points": med_spread_pts, "reference_price": reference_price}
                print(f"Resolved: {resolved} tick_spread_points={getattr(tick, 'spread_points', None)} median_hist_spread_points={med_spread_pts} cost_price={cost} cost_components={components}")
                print(f"Got {len(df)} bars")
                if len(df) < 200:
                    print(f"Insufficient data for {sym}")
                    continue
                f = build_features(df)
                lab = triple_barrier_labels(f, horizon=TRIPLE_HORIZON, atr_mult=TRIPLE_ATR_MULT, cost=cost)
                X = f[FEATURES]
                y = lab["label"]
                mask = X.notna().all(axis=1) & y.notna()
                ds = {
                    "symbol": sym,
                    "X": X.loc[mask].to_numpy(dtype=float),
                    "y": y.loc[mask].to_numpy(dtype=int),
                    "move_atr": lab.loc[mask, "move_atr"].to_numpy(dtype=float),
                    "cost_atr": lab.loc[mask, "cost_atr"].to_numpy(dtype=float),
                    "row_ids": np.flatnonzero(mask.to_numpy()),
                    "n_rows": len(df),
                }
                print(f"Usable rows: {len(ds['y'])} of {len(df)} (dropped {len(df) - len(ds['y'])}), class1_rate={float(np.mean(ds['y'])) if len(ds['y']) else 0.0:.4f}")
                if len(ds["y"]) >= 200:
                    datasets.append(ds)
            except Exception as e:
                print(f"Error for {sym}: {e}")
                import traceback

                traceback.print_exc()

        if not datasets:
            print("No usable datasets — artifact unchanged")
            return

        makers = {"numpy_logistic": make_numpy}
        try:
            import lightgbm  # noqa: F401

            makers["lightgbm_calibrated"] = make_lightgbm_calibrated
        except Exception as e:
            print(f"LightGBM unavailable ({e}), evaluating numpy only")

        print("\n--- Purged expanding walk-forward (embargo = horizon) ---")
        results = evaluate_models(datasets, makers, threshold=float(s.ml_threshold), horizon=TRIPLE_HORIZON)
        for name, res in results.items():
            print(f"POOLED {name}: {_fmt(res['pooled'])}")
            for sym, m in res["per_symbol"].items():
                print(f"  {sym}: {_fmt(m)} gate={'PASS' if passes_promotion_gate(m) else 'FAIL'}")
                for fold in res.get("folds", {}).get(sym, []):
                    print(f"    fold {fold['test_start']}..{fold['test_end']}: gate={'PASS' if passes_promotion_gate(fold) else 'FAIL'} {_fmt(fold)}")
        report["models"] = results

        candidates = []
        for name, res in results.items():
            m = res["pooled"]
            ok = promotion_gate(res)
            print(f"GATE {name}: {'PASS' if ok else 'FAIL'} (auc={m.get('auc', 0.0):.4f} sel_net_exp_atr={m.get('selective_net_expectancy_atr', 0.0):.4f} sel_cov={m.get('selective_coverage', 0.0):.3f} sel_n={m.get('selective_n', 0)})")
            if ok:
                candidates.append((name, m.get("auc", 0.0)))

        if candidates:
            best_name, _best_auc = max(candidates, key=lambda kv: kv[1])
            Xall = np.vstack([ds["X"] for ds in datasets])
            yall = np.concatenate([ds["y"] for ds in datasets])
            final_model = makers[best_name]()
            final_model.fit(Xall, yall)
            model = MLModel(threshold=float(s.ml_threshold))
            model.model = final_model
            model.features = list(FEATURES)
            pooled = results[best_name]["pooled"]
            model.metrics = {
                "accuracy": pooled.get("accuracy", 0.0),
                "auc": pooled.get("auc", 0.0),
                "logloss": pooled.get("logloss", 0.0),
                "brier": pooled.get("brier", 0.0),
                "selective_coverage": pooled.get("selective_coverage", 0.0),
                "selective_accuracy": pooled.get("selective_accuracy", 0.0),
                "selective_net_expectancy_atr": pooled.get("selective_net_expectancy_atr", 0.0),
                "train_rows": int(len(yall)),
                "test_rows": int(pooled.get("n", 0)),
                "backend": best_name,
                "cost_assumptions": cost_assumptions,
                "costs_by_symbol": report["costs"],
                "protocol": "purged_expanding_walk_forward_triple_barrier",
            }
            model.trained = True
            artifact.parent.mkdir(parents=True, exist_ok=True)
            model.save(str(artifact))
            report["promoted"] = True
            report["promoted_backend"] = best_name
            print(f"PROMOTED {best_name} -> {artifact} sha256={_sha256(artifact.read_bytes())}")
        else:
            if backup is not None and artifact.exists() and _sha256(artifact.read_bytes()) != sha_before:
                artifact.write_bytes(backup)
                print("Artifact restored from in-memory backup")
            print(f"NOT PROMOTED — artifact unchanged sha256={sha_before}")
        report["artifact_sha256_before"] = sha_before
        report["artifact_sha256_after"] = _sha256(artifact.read_bytes()) if artifact.exists() else None

        check = MLModel(threshold=float(s.ml_threshold))
        expected_sha = _sha256(artifact.read_bytes()) if artifact.exists() and report.get("promoted") else s.ml_model_sha256
        if artifact.exists() and check.load(str(artifact), expected_sha256=expected_sha):
            for sym in s.symbol_list[:3]:
                df = await bridge.rates(sym, count=300)
                if df is not None and len(df) > 50:
                    print(f"Latest proba for {sym}: {check.predict_proba_latest(df):.4f}")
    finally:
        if backup is not None and not report.get("promoted") and artifact.exists() and _sha256(artifact.read_bytes()) != sha_before:
            artifact.write_bytes(backup)
            print("Artifact restored from backup in finally")
        try:
            Path("runtime").mkdir(exist_ok=True)
            Path("runtime/ml_evaluation_report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
            print("Report written to runtime/ml_evaluation_report.json")
        except Exception as e:
            print(f"Report write failed: {e}")
        await bridge.shutdown()
    print("\nTraining complete!")


if __name__ == "__main__":
    asyncio.run(train_model())
