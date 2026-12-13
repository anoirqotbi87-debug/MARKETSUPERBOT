"""Calibrage des distances SL/TP par classe d'actif.

Les points SL/TP des reglages historiques (`stop_loss_points=150`,
`take_profit_points=300`) sont calibres pour le Forex 5 chiffres
(point 0.00001 : 150 pts = 0.0015, soit 15 pips). Appliques tels quels
a BTCUSD ou XAUUSD (point 0.01), ils donneraient des distances absurdes
(1.50 USD sur BTC). Ce module derive, pour chaque classe d'instrument,
des points entierement determines par le ratio entre la reference de
classe et la reference Forex :

- FOREX  : reference (150, 300) — comportement historique inchange.
- METALS : reference (500, 1000) — XAUUSD point 0.01 -> SL 5.00 / TP 10.00.
- CRYPTO : reference (15000, 30000) — BTCUSD point 0.01 -> SL 150 / TP 300.
- OTHER  : repli sur la reference Forex (indices, inconnus).

Si l'utilisateur ajuste les points de reference Forex, les autres
classes suivent proportionnellement (SL=200 -> metaux 667, crypto
20000). Des surcharges explicites par classe (None = derivation
automatique) permettent un calibrage independant. La validation
`stops_level * point` et le spread restent appliques par RiskManager.
"""

from enum import Enum
from typing import Any


class AssetClass(str, Enum):
    FOREX = "FOREX"
    METALS = "METALS"
    CRYPTO = "CRYPTO"
    OTHER = "OTHER"


_METAL_BASES = ("XAU", "XAG", "XPT", "XPD")
_CRYPTO_BASES = ("BTC", "ETH", "LTC", "XRP", "SOL", "DOGE", "ADA", "BNB", "DOT", "AVAX")
_FX_CURRENCIES = {"USD", "EUR", "GBP", "JPY", "AUD", "NZD", "CAD", "CHF", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "TRY", "ZAR", "MXN", "SGD", "HKD"}

CLASS_REFERENCE_POINTS: dict[AssetClass, tuple[float, float]] = {
    AssetClass.FOREX: (150.0, 300.0),
    AssetClass.METALS: (500.0, 1000.0),
    AssetClass.CRYPTO: (15000.0, 30000.0),
    AssetClass.OTHER: (150.0, 300.0),
}

_CLASS_REPRESENTATIVE_SYMBOL = {
    AssetClass.FOREX: "EURUSD",
    AssetClass.METALS: "XAUUSD",
    AssetClass.CRYPTO: "BTCUSD",
    AssetClass.OTHER: "US30",
}


def _clean(symbol: str) -> str:
    return "".join(ch for ch in str(symbol or "").upper() if ch.isalnum())


def _classify_clean(cleaned: str) -> AssetClass:
    if not cleaned:
        return AssetClass.OTHER
    for base in _METAL_BASES:
        if cleaned.startswith(base):
            return AssetClass.METALS
    for base in _CRYPTO_BASES:
        if cleaned.startswith(base):
            return AssetClass.CRYPTO
    if len(cleaned) >= 6 and cleaned[:3] in _FX_CURRENCIES and cleaned[3:6] in _FX_CURRENCIES:
        return AssetClass.FOREX
    return AssetClass.OTHER


def classify_symbol(symbol: str) -> AssetClass:
    cleaned = _clean(symbol)
    cls = _classify_clean(cleaned)
    if cls is not AssetClass.OTHER:
        return cls
    if cleaned and cleaned[-1] in {"M", "C"} and len(cleaned) > 3:
        stripped = _classify_clean(cleaned[:-1])
        if stripped is not AssetClass.OTHER:
            return stripped
    return AssetClass.OTHER


def calibrated_points(
    symbol: str,
    sl_points: float,
    tp_points: float,
    *,
    metals_sl: float | None = None,
    metals_tp: float | None = None,
    crypto_sl: float | None = None,
    crypto_tp: float | None = None,
) -> tuple[float, float]:
    cls = classify_symbol(symbol)
    if cls in (AssetClass.FOREX, AssetClass.OTHER):
        return float(sl_points), float(tp_points)
    ref_sl, ref_tp = CLASS_REFERENCE_POINTS[cls]
    fx_sl, fx_tp = CLASS_REFERENCE_POINTS[AssetClass.FOREX]
    if cls is AssetClass.METALS:
        out_sl = float(metals_sl) if metals_sl is not None else float(sl_points) * ref_sl / fx_sl
        out_tp = float(metals_tp) if metals_tp is not None else float(tp_points) * ref_tp / fx_tp
    else:
        out_sl = float(crypto_sl) if crypto_sl is not None else float(sl_points) * ref_sl / fx_sl
        out_tp = float(crypto_tp) if crypto_tp is not None else float(tp_points) * ref_tp / fx_tp
    return max(1.0, float(round(out_sl))), max(1.0, float(round(out_tp)))


def calibration_table(
    sl_points: float,
    tp_points: float,
    *,
    metals_sl: float | None = None,
    metals_tp: float | None = None,
    crypto_sl: float | None = None,
    crypto_tp: float | None = None,
) -> dict[str, dict[str, Any]]:
    table: dict[str, dict[str, Any]] = {}
    for cls, rep_symbol in _CLASS_REPRESENTATIVE_SYMBOL.items():
        sl, tp = calibrated_points(rep_symbol, sl_points, tp_points, metals_sl=metals_sl, metals_tp=metals_tp, crypto_sl=crypto_sl, crypto_tp=crypto_tp)
        table[cls.value] = {"sl_points": sl, "tp_points": tp, "representative_symbol": rep_symbol}
    return table


def points_distance(points: float, point: float) -> float:
    return float(points) * float(point)
