CENT_CURRENCIES = {"USC", "EUC", "GBC", "CHC", "JPC", "AUC", "CADc".upper(), "NZC"}
CENT_TO_STANDARD = {"USC": "USD", "EUC": "EUR", "GBC": "GBP", "CHC": "CHF", "JPC": "JPY", "AUC": "AUD", "CAC": "CAD", "NZC": "NZD"}


def is_cent_currency(currency: str | None) -> bool:
    if not currency:
        return False
    return currency.upper() in CENT_CURRENCIES or currency.upper().endswith("C") and currency.upper()[:-1] in {"US", "EU", "GB", "CH", "JP", "AU", "CA", "NZ"}


class CentConverter:
    def __init__(self, currency: str | None = None, cent_mode: bool = False, suffix: str = ""):
        self.currency = (currency or "USD").upper()
        self.cent_mode = bool(cent_mode or is_cent_currency(self.currency) or suffix.lower() == "c")
        self.scale = 100.0 if self.cent_mode else 1.0
        self.standard_currency = CENT_TO_STANDARD.get(self.currency, self.currency) if self.cent_mode else self.currency

    def to_standard(self, raw: float) -> float:
        return raw / self.scale

    def to_raw(self, standard_amount: float) -> float:
        return standard_amount * self.scale

    def dual(self, raw: float) -> dict:
        return {"raw": round(float(raw), 2), "currency_raw": self.currency, "standard": round(self.to_standard(raw), 2), "currency_standard": self.standard_currency, "cent_scale": self.scale, "is_cent": self.cent_mode, "label": f"{raw:,.2f} {self.currency} ({self.to_standard(raw):,.2f} {self.standard_currency})" if self.cent_mode else f"{raw:,.2f} {self.currency}"}

    def risk_amount(self, equity_raw: float, risk_pct: float, fixed: float | None = None) -> float:
        if fixed is not None:
            return float(fixed)
        return equity_raw * float(risk_pct) / 100.0
