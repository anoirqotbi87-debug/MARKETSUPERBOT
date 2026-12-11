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
