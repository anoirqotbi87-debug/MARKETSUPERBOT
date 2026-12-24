import numpy as np
import pandas as pd

TRIPLE_HORIZON = 12
TRIPLE_ATR_MULT = 1.0


def triple_barrier_labels(
    df: pd.DataFrame,
    horizon: int = TRIPLE_HORIZON,
    atr_mult: float = TRIPLE_ATR_MULT,
    cost: float = 0.0,
    atr_col: str = "atr_14",
) -> pd.DataFrame:
    close = df["close"].astype(float).to_numpy()
    high = df["high"].astype(float).to_numpy()
    low = df["low"].astype(float).to_numpy()
    atr = df[atr_col].astype(float).to_numpy()
    n = len(df)
    label = np.full(n, np.nan)
    move_atr = np.full(n, np.nan)
    cost_atr = np.full(n, np.nan)
    for t in range(n):
        a = atr[t]
        if not np.isfinite(a) or a <= 0 or t + horizon >= n:
            continue
        if atr_mult * a <= cost:
            continue
        entry = close[t]
        if not np.isfinite(entry):
            continue
        up = entry + atr_mult * a
        dn = entry - atr_mult * a
        if not np.isfinite(up) or not np.isfinite(dn):
            continue
        exit_price = None
        lab = None
        ambiguous = False
        for k in range(t + 1, t + horizon + 1):
            if not np.isfinite(high[k]) or not np.isfinite(low[k]):
                ambiguous = True
                break
            hit_up = high[k] >= up
            hit_dn = low[k] <= dn
            if hit_up and hit_dn:
                ambiguous = True
                break
            if hit_up:
                lab = 1.0
                exit_price = up
                break
            if hit_dn:
                lab = 0.0
                exit_price = dn
                break
        if ambiguous:
            continue
        if exit_price is None and lab is None:
            net = close[t + horizon] - entry
            if not np.isfinite(net) or abs(net) <= cost:
                continue
            lab = 1.0 if net > 0 else 0.0
            exit_price = close[t + horizon]
        if not np.isfinite(exit_price):
            continue
        label[t] = lab
        move_atr[t] = (exit_price - entry) / a
        cost_atr[t] = cost / a
    return pd.DataFrame({"label": label, "move_atr": move_atr, "cost_atr": cost_atr}, index=df.index)
