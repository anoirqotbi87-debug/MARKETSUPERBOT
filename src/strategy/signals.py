import math

from src.core.models import Signal, Side
from src.core.sl_tp import min_sl_tp_distance, validate_sl_tp_points
from src.data.features import build_features
from src.strategy.regime import adx_last, bar_hour, h1_trend_up, in_session


def _finite_float(value, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _engine_mode(settings) -> str:
    return str(getattr(settings, "signal_engine_mode", "OFF")).strip().upper()


def _engine_active(settings) -> bool:
    return _engine_mode(settings) in {"RULES", "ATR_HYBRID"}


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


def _atr_points(spec, atr_value: float) -> float:
    if spec is None or not spec.point or spec.point <= 0:
        return 0.0
    return float(atr_value) / float(spec.point)


class StrategyEngine:
    def __init__(self, settings, ml_model=None, risk_manager=None):
        self.s = settings
        self.ml = ml_model
        self.risk = risk_manager

    def evaluate(self, symbol: str, df, tick, spec, kill_switch: bool = False, h1_df=None) -> Signal:
        spread_pts = spec.spread_points if spec else 0
        if spec and tick and spec.point:
            spread_pts = int(round((tick.ask - tick.bid) / spec.point))
        max_spread = _max_spread_for(self.s, symbol)
        if spread_pts > max_spread:
            return Signal(symbol=symbol, side=None, confidence=0.0, proba=0.5, reason=f"spread_too_high {spread_pts}>{max_spread}", entry_price=None, spread_points=spread_pts)

        if kill_switch or (self.risk is not None and getattr(self.risk, "kill_switch", False)):
            return Signal(symbol=symbol, side=None, confidence=0.0, proba=0.5, reason="kill_switch_active", entry_price=None, spread_points=spread_pts)

        if not _engine_active(self.s):
            return Signal(symbol=symbol, side=None, confidence=0.0, proba=0.5, reason="engine_off", entry_price=None, spread_points=spread_pts)

        trend_up = False
        trend_down = False
        rsi = 50.0
        rsi_valid = False
        atr_value = float("nan")
        atr_valid = False
        eval_df = df
        if df is not None and not df.empty:
            closed_bar_only = bool(getattr(self.s, "signal_closed_bar_only", True))
            if closed_bar_only and len(df) > 1:
                # La derniere bougie d'un flux MT5 (copy_rates_from_pos index 0) est encore en
                # formation : on l'exclut pour eviter les signaux qui se repeignent.
                eval_df = df.iloc[:-1]
            f = build_features(eval_df)
            if f.empty:
                return Signal(symbol=symbol, side=None, confidence=0.0, proba=0.5, reason="insufficient_bars", entry_price=None, spread_points=spread_pts)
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
            atr_value = _finite_float(last.get("atr_14", float("nan")), float("nan"))
            atr_valid = math.isfinite(atr_value) and atr_value > 0

        rsi_label = f"{rsi:.1f}" if rsi_valid else "unavailable"
        reason = f"rsi={rsi_label} spread={spread_pts}pts mode={_engine_mode(self.s)}"

        side = None
        proba = 0.5
        if rsi_valid:
            rsi_buy_max = _finite_float(getattr(self.s, "signal_rsi_buy_max", 60.0), 60.0)
            rsi_sell_min = _finite_float(getattr(self.s, "signal_rsi_sell_min", 40.0), 40.0)
            if trend_up and rsi < rsi_buy_max:
                side = Side.BUY
                reason += " RULES_BUY"
            elif trend_down and rsi > rsi_sell_min:
                side = Side.SELL
                reason += " RULES_SELL"

        if side is not None and getattr(self.s, "signal_ml_overlay", False) and self.ml is not None and eval_df is not None and not eval_df.empty:
            raw_proba = self.ml.predict_proba_latest(eval_df)
            proba = min(max(_finite_float(raw_proba, 0.5), 0.0), 1.0)
            if side == Side.BUY and proba < _effective_threshold(self.s):
                side = None
                reason += " ML_REJECT_BUY"
            elif side == Side.SELL and proba > (1 - _effective_threshold(self.s)):
                side = None
                reason += " ML_REJECT_SELL"
            else:
                reason += f" ML_OK proba={proba:.3f}"

        if side is not None:
            reject = self._regime_reject(side, eval_df, h1_df)
            if reject:
                side = None
                reason += f" {reject}"
            else:
                cost_reject = self._cost_reject(spread_pts, atr_value if atr_valid else None, spec)
                if cost_reject:
                    side = None
                    reason += f" {cost_reject}"

        entry = None
        sl_points = None
        tp_points = None
        if side is not None and tick is not None:
            entry = tick.ask if side == Side.BUY else tick.bid
            sl_points, tp_points = self._stops(symbol, side, entry, atr_value if atr_valid else None, spec)
            if sl_points is None or tp_points is None:
                side = None
                entry = None
                reason += " stops_invalid"
            else:
                errs = validate_sl_tp_points(sl_points, tp_points, spec)
                if errs:
                    side = None
                    entry = None
                    sl_points = None
                    tp_points = None
                    reason += " " + ",".join(errs)
                else:
                    min_rr = _finite_float(getattr(self.s, "signal_min_rr", 1.0), 1.0)
                    if min_rr > 0 and sl_points > 0 and tp_points + 1e-9 < sl_points * min_rr:
                        reason += f" rr_below_min {tp_points / sl_points:.2f}<{min_rr:.2f}"
                        side = None
                        entry = None
                        sl_points = None
                        tp_points = None

        conf = abs((rsi - 50.0) / 50.0) if rsi_valid else 0.0
        conf = min(max(conf, 0.0), 1.0)
        min_conf = _finite_float(getattr(self.s, "signal_min_confidence", 0.0), 0.0)
        if side is not None and conf < min_conf:
            side = None
            entry = None
            sl_points = None
            tp_points = None
            reason += f" conf_below_min {conf:.2f}<{min_conf:.2f}"

        return Signal(symbol=symbol, side=side, confidence=conf, proba=proba, reason=reason.strip(), entry_price=entry, spread_points=spread_pts, stop_loss_points=sl_points, take_profit_points=tp_points)

    def _regime_reject(self, side: Side, df, h1_df) -> str | None:
        """Retourne un motif de rejet si un filtre de regime actif s'oppose au sens.

        Les trois filtres sont neutres par defaut (ADX 0, H1 desactive,
        session 0-24) : sans configuration explicite, cette methode ne rejette
        jamais un signal.
        """
        adx_min = _finite_float(getattr(self.s, "signal_adx_min", 0.0), 0.0)
        if adx_min > 0:
            value = adx_last(df)
            if value is None:
                return "adx_unavailable"
            if value < adx_min:
                return f"adx_below_min {value:.1f}<{adx_min:.1f}"

        if bool(getattr(self.s, "signal_h1_trend_filter", False)):
            reference = None
            if df is not None and not df.empty and "time" in df:
                reference = df["time"].iloc[-1]
            trend_up = h1_trend_up(h1_df, reference_time=reference)
            if trend_up is None:
                return "h1_unavailable"
            if (side == Side.BUY and not trend_up) or (side == Side.SELL and trend_up):
                return "h1_trend_conflict"

        start = int(_finite_float(getattr(self.s, "signal_session_start_hour", 0), 0.0))
        end = int(_finite_float(getattr(self.s, "signal_session_end_hour", 24), 24.0))
        end = 24 if end > 24 else end
        start = 0 if start < 0 else (23 if start > 23 else start)
        if not in_session(bar_hour(df), start, end):
            return "outside_session"
        return None

    def _cost_reject(self, spread_pts: float, atr_value, spec) -> str | None:
        """Filtre de cout relatif : refuse une entree dont le spread mange trop d'ATR.

        Neutre tant que ``signal_max_spread_atr_pct`` vaut 0 (defaut). Active, il
        exige ``spread <= pct % de l'ATR`` (memes unites : points de prix) et
        echoue ferme (aucune entree) si l'ATR n'est pas exploitable.
        """
        limit = _finite_float(getattr(self.s, "signal_max_spread_atr_pct", 0.0), 0.0)
        if limit <= 0:
            return None
        if atr_value is None or not math.isfinite(float(atr_value)) or float(atr_value) <= 0:
            return "spread_cost_unavailable"
        atr_pts = _atr_points(spec, atr_value)
        if atr_pts <= 0:
            return "spread_cost_unavailable"
        cost_pct = 100.0 * float(spread_pts) / atr_pts
        if cost_pct > limit:
            return f"spread_cost_too_high {cost_pct:.1f}%>{limit:.1f}%"
        return None

    def _stops(self, symbol: str, side: Side, entry: float, atr_value, spec) -> tuple[float | None, float | None]:
        if spec is None or not spec.point or spec.point <= 0 or entry is None:
            return None, None
        sl_mult = _finite_float(getattr(self.s, "signal_atr_sl_mult", 1.5), 1.5)
        tp_mult = _finite_float(getattr(self.s, "signal_atr_tp_mult", 3.0), 3.0)
        if atr_value is not None and math.isfinite(atr_value) and atr_value > 0:
            sl_pts = sl_mult * _atr_points(spec, atr_value)
            tp_pts = tp_mult * _atr_points(spec, atr_value)
        else:
            try:
                sl_pts, tp_pts = self.s.points_for_symbol(symbol)
            except Exception:
                return None, None
        sl_pts = max(float(sl_pts), spec.point)
        tp_pts = max(float(tp_pts), spec.point)
        min_dist = min_sl_tp_distance(spec)
        eps = spec.point * 0.5
        if sl_pts * spec.point < min_dist - eps:
            sl_pts = min_dist / spec.point
        if tp_pts * spec.point < min_dist - eps:
            tp_pts = min_dist / spec.point
        return sl_pts, tp_pts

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
