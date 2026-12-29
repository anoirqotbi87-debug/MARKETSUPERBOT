"""Filtres de regime optionnels appliques au moteur de signaux.

Trois filtres, tous **desactives par defaut** (``Settings`` fournit 0 / False /
0-24). Ils ne changent donc rien tant que la configuration ne les active pas :

- ``signal_adx_min`` : exige un ADX(14) superieur au seuil (tendance exploitable,
  evite les ranges ou le prix oscille autour des EMA) ;
- ``signal_h1_trend_filter`` : n'autorise un BUY que si la cloture H1 est
  au-dessus de son EMA50, un SELL que si elle est en dessous ;
- ``signal_session_start_hour`` / ``signal_session_end_hour`` : fenetre horaire
  (heures des bougies du flux, donc heure serveur MT5) pendant laquelle les
  entrees sont autorisees.

Justification chiffree : voir ``docs/AGENT_STATE.md`` (2026-12-29, phase 2).
Sur 60 jours d'historique MT5, la combinaison H1 + ADX>20 + session 07-17 +
SL 2.5xATR ramene l'esperance de -0.138R a ~0R par trade en divisant le nombre
de trades par ~5 ; pris seuls, chacun de ces filtres reduit la perte sans la
supprimer.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

DEFAULT_ADX_PERIOD = 14
DEFAULT_H1_EMA_SPAN = 50
_H1_MIN_BARS = DEFAULT_H1_EMA_SPAN + 5


def adx_series(df: pd.DataFrame, period: int = DEFAULT_ADX_PERIOD) -> pd.Series:
    """ADX Wilder, identique a la formule utilisee par le backtest de validation."""
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)
    up = high.diff()
    down = -low.diff()
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / period, adjust=False).mean()
    pdi = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / period, adjust=False).mean() / atr
    mdi = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / period, adjust=False).mean() / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / period, adjust=False).mean()


def adx_last(df: pd.DataFrame | None, period: int = DEFAULT_ADX_PERIOD) -> float | None:
    """Derniere valeur ADX disponible, ``None`` si l'historique est insuffisant."""
    if df is None or df.empty or len(df) < period * 2:
        return None
    series = adx_series(df, period)
    value = series.iloc[-1]
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _closed_h1(h1_df: pd.DataFrame | None, reference_time=None) -> pd.DataFrame | None:
    """Ne conserve que les bougies H1 terminees.

    ``reference_time`` (horodatage de la derniere bougie M5 cloturee) permet de
    garder la bougie H1 qui vient de se fermer ; sans reference, la derniere
    ligne du flux est systematiquement exclue (elle est en formation).
    """
    if h1_df is None or h1_df.empty:
        return None
    if reference_time is not None and "time" in h1_df:
        close_time = h1_df["time"] + pd.Timedelta(hours=1)
        closed = h1_df.loc[close_time <= reference_time]
        return closed if not closed.empty else None
    return h1_df.iloc[:-1] if len(h1_df) > 1 else None


def h1_trend_up(h1_df: pd.DataFrame | None, reference_time=None, span: int = DEFAULT_H1_EMA_SPAN) -> bool | None:
    """``True`` si la derniere cloture H1 terminee est au-dessus de l'EMA50 H1."""
    closed = _closed_h1(h1_df, reference_time)
    if closed is None or len(closed) < _H1_MIN_BARS:
        return None
    close = closed["close"].astype(float)
    ema = close.ewm(span=span, adjust=False).mean()
    last_close = float(close.iloc[-1])
    last_ema = float(ema.iloc[-1])
    if not (math.isfinite(last_close) and math.isfinite(last_ema)):
        return None
    return last_close > last_ema


def bar_hour(df: pd.DataFrame | None) -> int | None:
    """Heure (0-23) de la derniere bougie du DataFrame, telle que fournie par le flux."""
    if df is None or df.empty or "time" not in df:
        return None
    try:
        return int(pd.Timestamp(df["time"].iloc[-1]).hour)
    except (TypeError, ValueError):
        return None


def in_session(hour: int | None, start: int, end: int) -> bool:
    """Fenetre horaire inclusive au debut, exclusive a la fin.

    ``start == 0`` et ``end == 24`` signifient « pas de filtre ». Une fenetre
    ``start > end`` (ex. 22 -> 6) est interpretee comme un passage de minuit.
    """
    if start == 0 and end == 24:
        return True
    if hour is None:
        return False
    hour = int(hour) % 24
    if start < end:
        return start <= hour < end
    if start > end:
        return hour >= start or hour < end
    return False
