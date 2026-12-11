from datetime import datetime, timezone

from src.core.models import Signal, Side
from src.data.features import build_features


class StrategyEngine:
    def __init__(self, settings, ml_model=None):
        self.s = settings
        self.ml = ml_model

    def evaluate(self, symbol: str, df, tick, spec) -> Signal:
        proba = self.ml.predict_proba_latest(df) if self.ml and df is not None and not df.empty else 0.5
        conf = abs(proba - 0.5) * 2
        spread_pts = spec.spread_points if spec else 0
        if spec and tick:
            spread_pts = int(round((tick.ask - tick.bid) / spec.point)) if spec.point else spread_pts
        now = datetime.now(timezone.utc)
        hour = now.hour
        if hour in {7, 8, 9, 10, 11}:
            pass
        trend_up = False
        trend_down = False
        rsi = 50.0
        if df is not None and not df.empty:
            f = build_features(df)
            last = f.iloc[-1]
            trend_up = float(last.get("ema_fast", 0)) > float(last.get("ema_slow", 0))
            trend_down = not trend_up
            rsi = float(last.get("rsi_14", 50) or 50)
        side = None
        reason = f"proba={proba:.3f} rsi={rsi:.1f} spread={spread_pts}pts"
        if spread_pts > self.s.max_spread_points:
            reason += " spread_too_high"
        elif proba >= self.s.ml_threshold and trend_up and rsi < 72:
            side = Side.BUY
            reason += " ML_BUY+trend"
        elif proba <= (1 - self.s.ml_threshold) and trend_down and rsi > 28:
            side = Side.SELL
            reason += " ML_SELL+trend"
        entry = tick.ask if side == Side.BUY else tick.bid if side == Side.SELL else None
        return Signal(symbol=symbol, side=side, confidence=conf, proba=proba, reason=reason, entry_price=entry, spread_points=spread_pts)

    def breakeven_sl(self, side: str, entry: float, current: float, spec, trigger_points: float = 50) -> float | None:
        if spec is None:
            return None
        move_pts = (current - entry) / spec.point if side.upper() == "BUY" else (entry - current) / spec.point
        if move_pts >= trigger_points:
            return round(entry, spec.digits)
        return None

    def trailing_sl(self, side: str, entry: float, current: float, spec, trail_points: float = 80, start_points: float = 100) -> float | None:
        if spec is None:
            return None
        move_pts = (current - entry) / spec.point if side.upper() == "BUY" else (entry - current) / spec.point
        if move_pts < start_points:
            return None
        dist = trail_points * spec.point
        if side.upper() == "BUY":
            return round(current - dist, spec.digits)
        return round(current + dist, spec.digits)
