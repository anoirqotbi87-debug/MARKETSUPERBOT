import math

from src.core.models import Signal, Side
from src.data.features import build_features


def _finite_float(value, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _effective_threshold(settings) -> float:
    thr = _finite_float(getattr(settings, "ml_threshold", 0.62), 0.62)
    return min(max(thr, 0.5), 1.0)


def _max_spread_for(settings, symbol: str) -> int:
    helper = getattr(settings, "max_spread_for_symbol", None)
    if callable(helper):
        try:
            return int(helper(symbol))
        except Exception:
            pass
    return int(getattr(settings, "max_spread_points", 300))


class StrategyEngine:
    def __init__(self, settings, ml_model=None):
        self.s = settings
        self.ml = ml_model

    def evaluate(self, symbol: str, df, tick, spec) -> Signal:
        raw_proba = self.ml.predict_proba_latest(df) if self.ml and df is not None and not df.empty else 0.5
        proba = min(max(_finite_float(raw_proba, 0.5), 0.0), 1.0)
        conf = abs(proba - 0.5) * 2
        threshold = _effective_threshold(self.s)
        spread_pts = spec.spread_points if spec else 0
        if spec and tick:
            spread_pts = int(round((tick.ask - tick.bid) / spec.point)) if spec.point else spread_pts
        max_spread = _max_spread_for(self.s, symbol)
        trend_up = False
        trend_down = False
        rsi = 50.0
        rsi_valid = False
        if df is not None and not df.empty:
            f = build_features(df)
            last = f.iloc[-1]
            ema_fast = _finite_float(last.get("ema_fast", float("nan")), float("nan"))
            ema_slow = _finite_float(last.get("ema_slow", float("nan")), float("nan"))
            if math.isfinite(ema_fast) and math.isfinite(ema_slow):
                trend_up = ema_fast > ema_slow
                trend_down = ema_slow > ema_fast
            rsi_value = _finite_float(last.get("rsi_14", float("nan")), float("nan"))
            if len(f) >= 15 and math.isfinite(rsi_value):
                rsi = min(max(rsi_value, 0.0), 100.0)
                rsi_valid = True
        side = None
        rsi_label = f"{rsi:.1f}" if rsi_valid else "unavailable"
        reason = f"proba={proba:.3f} rsi={rsi_label} spread={spread_pts}pts"
        if spread_pts > max_spread:
            reason += " spread_too_high"
        elif not rsi_valid:
            reason += " rsi_unavailable"
        elif proba >= threshold and proba > 0.5 and trend_up and rsi < 72:
            side = Side.BUY
            reason += " ML_BUY+trend"
        elif proba <= (1 - threshold) and proba < 0.5 and trend_down and rsi > 28:
            side = Side.SELL
            reason += " ML_SELL+trend"
        entry = tick.ask if side == Side.BUY else tick.bid if side == Side.SELL else None
        return Signal(symbol=symbol, side=side, confidence=conf, proba=proba, reason=reason, entry_price=entry, spread_points=spread_pts)

    def breakeven_sl(self, side: str, entry: float, current: float, spec, trigger_points: float = 50) -> float | None:
        if spec is None or not spec.point:
            return None
        move_pts = (current - entry) / spec.point if side.upper() == "BUY" else (entry - current) / spec.point
        if move_pts >= trigger_points:
            return round(entry, spec.digits)
        return None

    def trailing_sl(self, side: str, entry: float, current: float, spec, trail_points: float = 80, start_points: float = 100) -> float | None:
        if spec is None or not spec.point:
            return None
        move_pts = (current - entry) / spec.point if side.upper() == "BUY" else (entry - current) / spec.point
        if move_pts < start_points:
            return None
        dist = trail_points * spec.point
        if side.upper() == "BUY":
            return round(current - dist, spec.digits)
        return round(current + dist, spec.digits)
