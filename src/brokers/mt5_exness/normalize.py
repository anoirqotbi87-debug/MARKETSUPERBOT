import math


def decimals_for_step(step: float) -> int:
    if step <= 0:
        return 2
    return max(0, math.ceil(-math.log10(step))) if step < 1 else 0


def normalize_volume(raw: float, vmin: float, vmax: float, step: float, max_allowed: float | None = None) -> tuple[float, str]:
    if step <= 0:
        step = 0.01
    cap = vmax if max_allowed is None else min(vmax, max_allowed)
    steps = math.floor(raw / step)
    vol = round(steps * step, decimals_for_step(step))
    if vol < vmin - 1e-12:
        return vol, "below_min"
    if vol > cap:
        vol = round(math.floor(cap / step) * step, decimals_for_step(step))
        return vol, "capped"
    return vol, "ok"


def normalize_price(price: float, digits: int) -> float:
    return round(float(price), int(digits))


def filling_mode(mt5_module, mask: int) -> int:
    if mask & 2:
        return mt5_module.ORDER_FILLING_IOC
    if mask & 1:
        return mt5_module.ORDER_FILLING_FOK
    return mt5_module.ORDER_FILLING_RETURN


def sl_tp_prices(side: str, entry: float, sl_points: float, tp_points: float, spec) -> tuple[float, float]:
    dist_sl = sl_points * spec.point
    dist_tp = tp_points * spec.point
    min_dist = max(spec.stops_level * spec.point, spec.spread_points * spec.point)
    dist_sl = max(dist_sl, min_dist)
    dist_tp = max(dist_tp, min_dist)
    if side.upper() == "BUY":
        return round(entry - dist_sl, spec.digits), round(entry + dist_tp, spec.digits)
    return round(entry + dist_sl, spec.digits), round(entry - dist_tp, spec.digits)


def estimate_pnl_at_price(side: str, entry: float, target: float, volume: float, spec) -> float:
    if spec is None or volume <= 0:
        return 0.0
    direction = 1.0 if side.upper() == "BUY" else -1.0
    if spec.trade_tick_value and spec.trade_tick_size:
        return direction * ((target - entry) / spec.trade_tick_size) * spec.trade_tick_value * volume
    if spec.trade_contract_size:
        return direction * (target - entry) * spec.trade_contract_size * volume
    return 0.0


def validate_levels(side: str, entry: float, sl: float | None, tp: float | None, spec) -> list[str]:
    errors: list[str] = []
    if spec is None:
        return ["spec_missing"]
    min_dist = max(spec.stops_level * spec.point, spec.spread_points * spec.point, 0.0)
    eps = spec.point * 0.5
    is_buy = side.upper() == "BUY"
    if sl is not None and sl > 0:
        if is_buy and sl >= entry - eps:
            errors.append("sl_direction_invalid_buy_requires_sl_below_entry")
        if not is_buy and sl <= entry + eps:
            errors.append("sl_direction_invalid_sell_requires_sl_above_entry")
        if abs(entry - sl) < min_dist - eps:
            errors.append("sl_too_close_stops_level")
    if tp is not None and tp > 0:
        if is_buy and tp <= entry + eps:
            errors.append("tp_direction_invalid_buy_requires_tp_above_entry")
        if not is_buy and tp >= entry - eps:
            errors.append("tp_direction_invalid_sell_requires_tp_below_entry")
        if abs(entry - tp) < min_dist - eps:
            errors.append("tp_too_close_stops_level")
    return errors
