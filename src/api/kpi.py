"""Instantane KPI en lecture seule pour le widget du lanceur (GET /api/kpi).

Aucune ecriture, aucun ordre : ce module ne fait que lire l'etat du provider
(compte, sante, positions, courbe d'equite) et, si le provider l'expose,
l'historique des deals pour calculer winrate et Sharpe. Toute erreur
d'historique est avalee : le snapshot reste servi avec des KPI a None
(le widget affiche alors « — »).

Scope strict magic_number : les deals manuels (magic 0) et ceux d'un autre EA
sont exclus des statistiques du bot.
"""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from typing import Any, Iterable

log = logging.getLogger(__name__)

WINRATE_WINDOW_DAYS = 30
SHARPE_WINDOW_DAYS = 30
SHARPE_MIN_OBSERVATIONS = 5
EQUITY_CURVE_MAX_POINTS = 120
DEALS_CACHE_TTL_S = 20.0
TRADING_DAYS_PER_YEAR = 252
SECONDS_PER_DAY = 86400

_STANDARD_CURRENCY = {
    "USC": "USD",
    "EUC": "EUR",
    "GBC": "GBP",
    "CHC": "CHF",
    "JPC": "JPY",
    "AUC": "AUD",
    "NZC": "NZD",
}
_CLOSING_ENTRY_TEXT = {"OUT", "INOUT", "OUT_BY", "1", "2", "3"}
_CLOSING_ENTRY_INT = {1, 2, 3}


def _deal_attr(deal, name: str, default=None):
    if isinstance(deal, dict):
        return deal.get(name, default)
    return getattr(deal, name, default)


def _to_float(value, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def is_closing_deal(entry) -> bool:
    """Deal de cloture (OUT/INOUT/OUT_BY ou code MT5 1/2/3)."""
    if isinstance(entry, bool):
        return False
    if isinstance(entry, str):
        return entry.strip().upper() in _CLOSING_ENTRY_TEXT
    try:
        return int(entry) in _CLOSING_ENTRY_INT
    except (TypeError, ValueError):
        return False


def closed_deal_nets(deals: Iterable, magic: int, since_epoch: float | None = None) -> list[tuple[float, float]]:
    """Clotures nettes (profit + commission + swap) du bot, triees par temps.

    Scope strict : un deal n'est retenu que si son magic_number egale celui du
    bot. magic <= 0 → aucune attribution possible → liste vide.
    """
    try:
        magic_int = int(magic or 0)
    except (TypeError, ValueError):
        magic_int = 0
    if magic_int <= 0:
        return []
    closing: list[tuple[float, float]] = []
    for deal in deals or []:
        try:
            deal_magic = int(_deal_attr(deal, "magic", 0) or 0)
        except (TypeError, ValueError):
            continue
        if deal_magic != magic_int:
            continue
        if not is_closing_deal(_deal_attr(deal, "entry", 0)):
            continue
        deal_time = _to_float(_deal_attr(deal, "time", 0.0))
        if deal_time <= 0:
            continue
        if since_epoch is not None and deal_time < float(since_epoch):
            continue
        net = (
            _to_float(_deal_attr(deal, "profit", 0.0))
            + _to_float(_deal_attr(deal, "commission", 0.0))
            + _to_float(_deal_attr(deal, "swap", 0.0))
        )
        if not math.isfinite(net):
            continue
        closing.append((deal_time, net))
    closing.sort(key=lambda item: item[0])
    return closing


def compute_winrate(nets: Iterable[float]) -> dict[str, Any]:
    """Wins / losses / breakeven sur les clotures nettes. Winrate = wins / (wins + losses)."""
    wins = losses = breakeven = 0
    for value in nets or []:
        net = _to_float(value, 0.0)
        if net > 0:
            wins += 1
        elif net < 0:
            losses += 1
        else:
            breakeven += 1
    closed = wins + losses
    return {
        "wins": wins,
        "losses": losses,
        "breakeven": breakeven,
        "closed": closed,
        "winrate": (wins / closed) if closed > 0 else None,
    }


def daily_pnl_buckets(
    closing: Iterable[tuple[float, float]],
    days: int = SHARPE_WINDOW_DAYS,
    now_epoch: float | None = None,
) -> tuple[list[float], int]:
    """P&L net par jour UTC sur `days` jours (le dernier bucket = aujourd'hui).

    Les jours sans cloture valent 0.0. Retourne (buckets, jours_actifs).
    """
    count = max(1, int(days))
    now = float(now_epoch if now_epoch is not None else time.time())
    today = int(now // SECONDS_PER_DAY)
    start_day = today - count + 1
    buckets = [0.0] * count
    active: set[int] = set()
    for ts, net in closing or []:
        stamp = _to_float(ts, 0.0)
        if stamp <= 0:
            continue
        day = int(stamp // SECONDS_PER_DAY)
        if day < start_day or day > today:
            continue
        index = day - start_day
        buckets[index] += _to_float(net, 0.0)
        active.add(index)
    return buckets, len(active)


def compute_sharpe(
    daily: Iterable[float],
    active_days: int | None = None,
    min_observations: int = SHARPE_MIN_OBSERVATIONS,
) -> float | None:
    """Sharpe annualise (sqrt(252)) sur la serie quotidienne, zero inclus.

    Retourne None si moins de `min_observations` jours actifs, moins de 2
    points ou si l'ecart-type est nul.
    """
    values = [_to_float(v, 0.0) for v in (daily or [])]
    if len(values) < 2:
        return None
    active = sum(1 for v in values if v != 0.0) if active_days is None else int(active_days)
    if active < max(2, int(min_observations)):
        return None
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    if variance <= 1e-12:
        return None
    std = math.sqrt(variance)
    return round(mean / std * math.sqrt(TRADING_DAYS_PER_YEAR), 4)


def sample_curve(values: Iterable[Any], max_points: int = EQUITY_CURVE_MAX_POINTS) -> list[float]:
    """Echantillonne regulierement une serie (premier et dernier conserves)."""
    clean: list[float] = []
    for value in values or []:
        number = _to_float(value, float("nan"))
        if math.isfinite(number):
            clean.append(number)
    if not clean:
        return []
    limit = max(2, int(max_points))
    if len(clean) <= limit:
        return [round(v, 4) for v in clean]
    if limit == 2:
        return [round(clean[0], 4), round(clean[-1], 4)]
    step = (len(clean) - 1) / (limit - 1)
    sampled: list[float] = []
    last_index = len(clean) - 1
    for i in range(limit):
        index = min(last_index, max(0, int(round(i * step))))
        sampled.append(round(clean[index], 4))
    return sampled


def equity_summary(values: Iterable[float]) -> dict[str, Any]:
    clean = [_to_float(v, float("nan")) for v in values or []]
    clean = [v for v in clean if math.isfinite(v)]
    if not clean:
        return {"first": None, "last": None, "min": None, "max": None, "change_pct": None}
    first, last = clean[0], clean[-1]
    change_pct = round((last - first) / abs(first) * 100.0, 4) if first != 0 else None
    return {
        "first": round(first, 4),
        "last": round(last, 4),
        "min": round(min(clean), 4),
        "max": round(max(clean), 4),
        "change_pct": change_pct,
    }


async def _load_history_deals(
    provider,
    days: int,
    now_epoch: float,
    cache_ttl: float,
) -> tuple[list | None, str | None]:
    """Retourne (deals, erreur). Cache ~20 s sur le provider ; ne leve jamais."""
    cache = getattr(provider, "_kpi_deals_cache", None)
    if isinstance(cache, dict):
        age = now_epoch - _to_float(cache.get("ts"), 0.0)
        cached_deals = cache.get("deals")
        if (
            cached_deals is not None
            and 0.0 <= age < float(cache_ttl)
            and int(cache.get("days", 0) or 0) >= days
        ):
            return list(cached_deals), None
    loader = getattr(provider, "get_history_deals", None)
    if not callable(loader):
        return None, None
    try:
        deals = await loader(days=days)
    except Exception as exc:  # historique indisponible : on degrade sans casser l'endpoint
        log.warning("KPI: historique des deals indisponible (%s)", exc)
        message = f"{type(exc).__name__}: {exc}"
        if isinstance(cache, dict) and cache.get("deals") is not None:
            return list(cache.get("deals") or []), message
        return None, message
    if deals is None:
        return None, None
    try:
        rows = list(deals)
    except TypeError:
        return None, "history_deals: resultat non iterable"
    try:
        provider._kpi_deals_cache = {"ts": now_epoch, "days": days, "deals": rows}
    except Exception:  # provider atypique (__slots__) : calcul sans cache
        pass
    return rows, None


async def build_kpi_snapshot(
    provider,
    *,
    now: float | None = None,
    window_days: int = SHARPE_WINDOW_DAYS,
    cache_ttl: float = DEALS_CACHE_TTL_S,
) -> dict[str, Any]:
    """Construit l'instantane JSON de /api/kpi (lecture seule, ne leve jamais sur l'historique)."""
    now_epoch = float(now if now is not None else time.time())
    days = max(1, int(window_days))

    account = provider.get_account_snapshot()
    health = provider.get_system_health()
    positions = list(provider.get_positions() or [])
    try:
        config = provider.get_config()
    except Exception:
        config = None
    try:
        magic = int(provider.get_bot_magic() or 0)
    except Exception:
        magic = 0

    positions_bot = positions_manual = positions_other = 0
    for position in positions:
        try:
            position_magic = int(getattr(position, "magic_number", 0) or 0)
        except (TypeError, ValueError):
            position_magic = 0
        if position_magic == 0:
            positions_manual += 1
        elif magic and position_magic == magic:
            positions_bot += 1
        else:
            positions_other += 1

    deals, deals_error = await _load_history_deals(provider, days, now_epoch, cache_ttl)
    winrate_stats: dict[str, Any] = {"wins": 0, "losses": 0, "breakeven": 0, "closed": 0, "winrate": None}
    daily_pnl: list[float] = []
    active_days = 0
    sharpe: float | None = None
    if deals is not None:
        since_epoch = now_epoch - days * SECONDS_PER_DAY
        closing = closed_deal_nets(deals, magic, since_epoch=since_epoch)
        winrate_stats = compute_winrate([net for _ts, net in closing])
        daily_pnl, active_days = daily_pnl_buckets(closing, days=days, now_epoch=now_epoch)
        sharpe = compute_sharpe(daily_pnl, active_days=active_days)

    curve = sample_curve(list(getattr(provider, "_equity_curve", []) or []))
    summary = equity_summary(curve)

    try:
        cent_scale = float(getattr(account, "cent_scale", 1.0) or 1.0)
    except (TypeError, ValueError):
        cent_scale = 1.0
    is_cent = cent_scale > 1.0
    currency = str(getattr(account, "currency", "") or "")
    currency_standard = _STANDARD_CURRENCY.get(
        currency,
        "USD" if is_cent and currency.endswith("C") else currency,
    )

    max_drawdown_limit = _to_float(getattr(config, "max_drawdown_pct", 0.0), 0.0) if config is not None else 0.0
    max_open_limit = int(getattr(config, "max_open_positions", 0) or 0) if config is not None else 0

    bot_state = getattr(health, "bot_state", None)
    execution_mode = getattr(health, "execution_mode", None)
    account_mode = getattr(account, "account_mode", None)
    winrate = winrate_stats["winrate"]

    return {
        "generated_at": datetime.fromtimestamp(now_epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        "window_days": days,
        "source": str(getattr(provider, "kpi_source", "simulation") or "simulation"),
        "bot_state": getattr(bot_state, "value", str(bot_state or "")),
        "execution_mode": getattr(execution_mode, "value", str(execution_mode or "")),
        "kill_switch": bool(getattr(health, "kill_switch", False)),
        "kill_reason": getattr(health, "kill_reason", None),
        "mt5_connected": bool(getattr(health, "mt5_connected", False)),
        "dry_run": bool(getattr(health, "dry_run", False)),
        "account_mode": getattr(account_mode, "value", str(account_mode or "")),
        "currency": currency,
        "currency_standard": currency_standard,
        "cent_scale": cent_scale,
        "is_cent": is_cent,
        "balance_standard": _to_float(getattr(account, "balance_standard", 0.0)),
        "equity_standard": _to_float(getattr(account, "equity_standard", 0.0)),
        "equity_raw": _to_float(getattr(account, "equity_raw", 0.0)),
        "floating_pnl_standard": _to_float(getattr(account, "floating_pnl_standard", 0.0)),
        "floating_pnl_raw": _to_float(getattr(account, "floating_pnl_raw", 0.0)),
        "daily_pnl_standard": _to_float(getattr(account, "daily_pnl_standard", 0.0)),
        "daily_pnl_raw": _to_float(getattr(account, "daily_pnl_raw", 0.0)),
        "day_start_equity_raw": _to_float(getattr(account, "day_start_equity_raw", 0.0)),
        "peak_equity_raw": _to_float(getattr(account, "peak_equity_raw", 0.0)),
        "daily_drawdown_pct": _to_float(getattr(account, "daily_drawdown_pct", 0.0)),
        "max_drawdown_pct": _to_float(getattr(account, "max_drawdown_pct", 0.0)),
        "max_drawdown_limit_pct": max_drawdown_limit,
        "max_open_positions": max_open_limit,
        "bot_guard_enabled": bool(getattr(account, "bot_guard_enabled", False)),
        "bot_pnl_today_standard": _to_float(getattr(account, "bot_pnl_today_standard", 0.0)),
        "bot_pnl_today_raw": _to_float(getattr(account, "bot_pnl_today_raw", 0.0)),
        "bot_daily_loss_pct": _to_float(getattr(account, "bot_daily_loss_pct", 0.0)),
        "bot_drawdown_pct": _to_float(getattr(account, "bot_drawdown_pct", 0.0)),
        "bot_consecutive_losses": int(getattr(account, "bot_consecutive_losses", 0) or 0),
        "winrate": round(winrate, 4) if winrate is not None else None,
        "winrate_pct": round(winrate * 100.0, 2) if winrate is not None else None,
        "winrate_available": winrate is not None,
        "wins": int(winrate_stats["wins"]),
        "losses": int(winrate_stats["losses"]),
        "breakeven": int(winrate_stats["breakeven"]),
        "closed_trades": int(winrate_stats["closed"]),
        "winrate_window_days": days,
        "deals_available": deals is not None,
        "deals_error": deals_error,
        "sharpe_30d": sharpe,
        "sharpe_available": sharpe is not None,
        "sharpe_days": days,
        "sharpe_observations": int(active_days),
        "daily_pnl_30d": [round(v, 4) for v in daily_pnl],
        "positions_open": len(positions),
        "positions_bot": positions_bot,
        "positions_manual": positions_manual,
        "positions_other": positions_other,
        "equity_curve": curve,
        "equity_curve_points": len(curve),
        "equity_curve_first": summary["first"],
        "equity_curve_last": summary["last"],
        "equity_curve_min": summary["min"],
        "equity_curve_max": summary["max"],
        "equity_change_pct": summary["change_pct"],
    }
