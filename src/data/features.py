import numpy as np
import pandas as pd

FEATURES = ["ret_1", "ret_5", "ret_20", "rsi_14", "ema_fast", "ema_slow", "macd_hist", "atr_14", "vol_20", "body", "upper_wick", "lower_wick", "vol_z"]


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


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
    out["ema_fast"] = c.ewm(span=12, adjust=False).mean()
    out["ema_slow"] = c.ewm(span=26, adjust=False).mean()
    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    out["macd_hist"] = macd - macd.ewm(span=9, adjust=False).mean()
    prev_close = c.shift(1)
    tr = pd.concat([h - lo, (h - prev_close).abs(), (lo - prev_close).abs()], axis=1).max(axis=1)
    out["atr_14"] = tr.rolling(14).mean()
    out["vol_20"] = out["ret_1"].rolling(20).std()
    out["body"] = (c - o) / (h - lo).replace(0, np.nan)
    rng = (h - lo).replace(0, np.nan)
    out["upper_wick"] = (h - pd.concat([o, c], axis=1).max(axis=1)) / rng
    out["lower_wick"] = (pd.concat([o, c], axis=1).min(axis=1) - lo) / rng
    tv = out.get("tick_volume", pd.Series(100, index=out.index)).astype(float)
    out["vol_z"] = (tv - tv.rolling(20).mean()) / tv.rolling(20).std().replace(0, np.nan)
    out["ema_gap"] = (out["ema_fast"] - out["ema_slow"]) / c
    out["target"] = (c.shift(-1) > c).astype(float)
    out["target"] = out["target"].where(out["target"].notna())
    return out


def feature_matrix(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    f = build_features(df)
    cols = FEATURES + ["ema_gap"]
    X = f[cols]
    y = f["target"]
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
