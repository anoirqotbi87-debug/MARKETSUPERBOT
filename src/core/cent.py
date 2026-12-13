CENT_CURRENCIES = {"USC", "EUC", "GBC", "CHC", "JPC", "AUC", "CAC", "NZC"}
CENT_TO_STANDARD = {"USC": "USD", "EUC": "EUR", "GBC": "GBP", "CHC": "CHF", "JPC": "JPY", "AUC": "AUD", "CAC": "CAD", "NZC": "NZD"}
_CENT_BASES = {"US", "EU", "GB", "CH", "JP", "AU", "CA", "NZ"}


def is_cent_currency(currency: str | None) -> bool:
    if not currency:
        return False
    cur = currency.strip().upper()
    if cur in CENT_CURRENCIES:
        return True
    return len(cur) == 3 and cur.endswith("C") and cur[:-1] in _CENT_BASES


class CentConverter:
    def __init__(self, currency: str | None = None, cent_mode: bool = False, suffix: str = ""):
        self.currency = (currency or "USD").upper()
        self.suffix = suffix or ""
        self.cent_mode = bool(cent_mode or is_cent_currency(self.currency))
        self.scale = 100.0 if self.cent_mode else 1.0
        self.standard_currency = CENT_TO_STANDARD.get(self.currency, self.currency) if self.cent_mode else self.currency

    def to_standard(self, raw: float) -> float:
        return raw / self.scale

    def to_raw(self, standard_amount: float) -> float:
        return standard_amount * self.scale

    def dual(self, raw: float) -> dict:
        standard = self.to_standard(raw)
        if self.cent_mode:
            label = f"{raw:,.2f} {self.currency} ({standard:,.2f} {self.standard_currency})"
        else:
            label = f"{raw:,.2f} {self.currency}"
        return {"raw": round(float(raw), 2), "currency_raw": self.currency, "standard": round(standard, 2), "currency_standard": self.standard_currency, "cent_scale": self.scale, "is_cent": self.cent_mode, "label": label}

    def risk_amount(self, equity_raw: float, risk_pct: float, fixed: float | None = None) -> float:
        if fixed is not None:
            return float(fixed)
        return equity_raw * float(risk_pct) / 100.0
