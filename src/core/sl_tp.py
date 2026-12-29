"""Résolution des distances SL/TP pour une OrderRequest.

Point d'entrée unique : les valeurs explicites fournies dans la requête
priment ; sinon les points sont calibres pour la classe de l'actif via
`Settings.points_for_symbol` (voir `src.core.asset_class`).

`profile` (SL_TP_PROFILE) force la table de calibrage :
- None / "AUTO" : calibrage par classe de l'instrument (defaut) ;
- "FOREX" / "METALS" / "CRYPTO" : les valeurs par defaut sont celles de la
  classe imposee, pour tous les symboles. Utile quand la classification
  automatique est fausse (indices, symboles exotiques). Les points
  explicites de la requete restent prioritaires.
"""

import math

from src.core.asset_class import calibrated_points

_PROFILE_REPRESENTATIVE = {"FOREX": "EURUSD", "METALS": "XAUUSD", "CRYPTO": "BTCUSD"}


def _explicit_points(value, name):
    if value is None:
        return None
    try:
        points = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be finite and non-negative") from exc
    if not math.isfinite(points) or points < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return points


def _defaults_for(symbol, settings=None) -> tuple[float, float]:
    if settings is not None:
        try:
            return settings.points_for_symbol(symbol)
        except Exception:
            pass
    return calibrated_points(symbol, 150.0, 300.0)


def _defaults_for_profile(symbol, profile, settings=None) -> tuple[float, float]:
    representative = _PROFILE_REPRESENTATIVE.get(str(profile or "").strip().upper())
    if representative is None:
        return _defaults_for(symbol, settings)
    return _defaults_for(representative, settings)


def resolve_sl_tp_points(symbol, sl_points=None, tp_points=None, profile=None, settings=None) -> tuple[float, float]:
    sl_points = _explicit_points(sl_points, "sl_points")
    tp_points = _explicit_points(tp_points, "tp_points")
    if (sl_points is None or sl_points <= 0) or (tp_points is None or tp_points <= 0):
        default_sl, default_tp = _defaults_for_profile(symbol, profile, settings)
        if sl_points is None or sl_points <= 0:
            sl_points = default_sl
        if tp_points is None or tp_points <= 0:
            tp_points = default_tp
    return float(sl_points), float(tp_points)


def min_sl_tp_distance(spec) -> float:
    if spec is None:
        return 0.0
    return max(spec.stops_level * spec.point, spec.spread_points * spec.point, 0.0)


def validate_sl_tp_points(sl_points: float, tp_points: float, spec) -> list[str]:
    if spec is None:
        return []
    min_dist = min_sl_tp_distance(spec)
    eps = spec.point * 0.5
    errors: list[str] = []
    if sl_points * spec.point < min_dist - eps:
        errors.append("sl_too_close_stops_level")
    if tp_points * spec.point < min_dist - eps:
        errors.append("tp_too_close_stops_level")
    return errors
