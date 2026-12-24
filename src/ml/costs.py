"""Transaction-cost assumptions expressed in price units per trade."""

import math


def _nonnegative(value, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite non-negative number") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{name} must be a finite non-negative number")
    return number


def pnl_per_price_unit(spec) -> float:
    tick_value = _nonnegative(getattr(spec, "trade_tick_value", 0.0), "trade_tick_value")
    tick_size = _nonnegative(getattr(spec, "trade_tick_size", 0.0), "trade_tick_size")
    if tick_value > 0 and tick_size > 0:
        return tick_value / tick_size
    return _nonnegative(getattr(spec, "trade_contract_size", 0.0), "trade_contract_size")


def commission_cost_price(spec, reference_price, commission_bps: float) -> float:
    bps = _nonnegative(commission_bps, "commission_bps")
    if bps == 0:
        return 0.0
    try:
        reference = float(reference_price)
    except (TypeError, ValueError) as exc:
        raise ValueError("reference_price is required for commission costs") from exc
    if not math.isfinite(reference) or reference <= 0:
        raise ValueError("reference_price must be positive for commission costs")
    contract_size = _nonnegative(getattr(spec, "trade_contract_size", 0.0), "trade_contract_size")
    pnl_unit = pnl_per_price_unit(spec)
    if contract_size <= 0 or pnl_unit <= 0:
        raise ValueError("contract size and PnL per price unit are required for commission costs")
    return 2.0 * contract_size * reference * bps / 10000.0 / pnl_unit


def swap_cost_price(spec, swap_per_lot: float) -> float:
    amount = _nonnegative(swap_per_lot, "swap_per_lot")
    if amount == 0:
        return 0.0
    pnl_unit = pnl_per_price_unit(spec)
    if pnl_unit <= 0:
        raise ValueError("PnL per price unit is required for swap costs")
    return amount / pnl_unit


def training_cost_components(
    spread_points: float,
    point: float,
    *,
    slippage_points: float = 0.0,
    commission_bps: float = 0.0,
    reference_price=None,
    spec=None,
    swap_per_lot: float = 0.0,
) -> dict:
    spread = _nonnegative(spread_points, "spread_points")
    slippage = _nonnegative(slippage_points, "slippage_points")
    commission = _nonnegative(commission_bps, "commission_bps")
    swap = _nonnegative(swap_per_lot, "swap_per_lot")
    try:
        point_value = float(point)
    except (TypeError, ValueError) as exc:
        raise ValueError("point must be a positive finite number") from exc
    if not math.isfinite(point_value) or point_value <= 0:
        raise ValueError("point must be a positive finite number")
    if spec is None and (commission > 0 or swap > 0):
        raise ValueError("spec is required when commission or swap costs are non-zero")
    spread_cost = spread * point_value
    slippage_cost = 2.0 * slippage * point_value
    commission_cost = commission_cost_price(spec, reference_price, commission) if commission else 0.0
    swap_cost = swap_cost_price(spec, swap) if swap else 0.0
    total = spread_cost + slippage_cost + commission_cost + swap_cost
    return {
        "spread": spread_cost,
        "slippage_round_trip": slippage_cost,
        "commission_round_trip": commission_cost,
        "swap": swap_cost,
        "total": total,
    }


def training_cost_price(
    spread_points: float,
    point: float,
    *,
    slippage_points: float = 0.0,
    commission_bps: float = 0.0,
    reference_price=None,
    spec=None,
    swap_per_lot: float = 0.0,
) -> float:
    return training_cost_components(
        spread_points,
        point,
        slippage_points=slippage_points,
        commission_bps=commission_bps,
        reference_price=reference_price,
        spec=spec,
        swap_per_lot=swap_per_lot,
    )["total"]
