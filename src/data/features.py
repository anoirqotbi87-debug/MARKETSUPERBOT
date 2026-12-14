import numpy as np
import pandas as pd

FEATURES = [
    "ret_1",
    "ret_5",
    "ret_20",
    "ret_1_atr",
    "ret_5_atr",
    "ret_20_atr",
    "rsi_14_n",
    "ema_gap",
    "ema_fast_dev",
    "macd_hist_atr",
    "atr_pct",
    "vol_20",
    "range_atr",
    "body",
    "upper_wick",
    "lower_wick",
    "vol_z",
]


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - 100 / (1 + rs)
    rsi = rsi.mask((loss == 0) & (gain > 0), 100.0)
    rsi = rsi.mask((loss == 0) & (gain == 0), 50.0)
    return rsi


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    c = out["close"].astype(float)
    h = out["high"].astype(float)
    lo = out["low"].astype(float)
    o = out["open"].astype(float)
    out["ret_1"] = c.pct_change(1)
    out["ret_5"] = c.pct_change(5)
    out["ret_20"] = c.pct_change(20)
    out["rsi_14"] = _rsi(c, 14)
    out["rsi_14_n"] = (out["rsi_14"] - 50.0) / 50.0
    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    out["ema_fast"] = ema12
    out["ema_slow"] = ema26
    macd = ema12 - ema26
    out["macd_hist"] = macd - macd.ewm(span=9, adjust=False).mean()
    prev_close = c.shift(1)
    tr = pd.concat([h - lo, (h - prev_close).abs(), (lo - prev_close).abs()], axis=1).max(axis=1)
    out["atr_14"] = tr.rolling(14).mean()
    atr = out["atr_14"].replace(0, np.nan)
    out["ret_1_atr"] = (c - c.shift(1)) / atr
    out["ret_5_atr"] = (c - c.shift(5)) / atr
    out["ret_20_atr"] = (c - c.shift(20)) / atr
    out["ema_gap"] = (ema12 - ema26) / c
    out["ema_fast_dev"] = ema12 / c - 1.0
    out["macd_hist_atr"] = out["macd_hist"] / atr
    out["atr_pct"] = atr / c
    out["vol_20"] = out["ret_1"].rolling(20).std()
    out["range_atr"] = (h - lo) / atr
    rng = (h - lo).replace(0, np.nan)
    out["body"] = (c - o) / rng
    out["upper_wick"] = (h - pd.concat([o, c], axis=1).max(axis=1)) / rng
    out["lower_wick"] = (pd.concat([o, c], axis=1).min(axis=1) - lo) / rng
    tv = out.get("tick_volume", pd.Series(100, index=out.index)).astype(float)
    out["vol_z"] = (tv - tv.rolling(20).mean()) / tv.rolling(20).std().replace(0, np.nan)
    return out


def feature_matrix(df: pd.DataFrame, cost: float = 0.0) -> tuple[pd.DataFrame, pd.Series]:
    from src.ml.labels import triple_barrier_labels

    f = build_features(df)
    lab = triple_barrier_labels(f, cost=cost)
    X = f[FEATURES].copy()
    y = lab["label"]
    mask = X.notna().all(axis=1) & y.notna()
    return X.loc[mask], y.loc[mask].astype(int)


def quality_check(df: pd.DataFrame) -> dict:
    issues = []
    if df.empty:
        issues.append("empty")
    if df.isna().sum().sum() > 0:
        issues.append("nan_rows")
    if "time" in df and df["time"].duplicated().any():
        issues.append("duplicate_time")
    close = df.get("close", pd.Series(dtype=float))
    if (close <= 0).any():
        issues.append("non_positive_close")
    return {"ok": len(issues) == 0, "issues": issues, "rows": len(df)}
