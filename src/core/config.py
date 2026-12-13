from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    mt5_login: int | None = None
    mt5_password: SecretStr | None = None
    mt5_server: str | None = None
    mt5_path: str = r"C:\Program Files\MetaTrader 5\terminal64.exe"
    mt5_timeout_ms: int = Field(default=60000, ge=1000, le=300000)
    exness_symbol_suffix: str = "c"
    symbols: str = "EURUSD,XAUUSD,BTCUSD,US30"
    timeframe: str = "M5"
    magic_number: int = 20261211
    allow_live_trading: bool = False
    allow_real_cent_trading: bool = False
    real_cent_max_lot: float = Field(default=0.01, gt=0, le=10.0)
    real_cent_max_trades: int = Field(default=3, ge=0, le=1000)
    dry_run: bool = True
    use_fake_broker: bool = False
    risk_per_trade_pct: float = Field(default=0.5, gt=0, le=10.0)
    risk_fixed_amount: float | None = Field(default=None, gt=0)
    max_daily_loss_pct: float = Field(default=2.0, gt=0, le=50.0)
    max_drawdown_pct: float = Field(default=5.0, gt=0, le=80.0)
    max_open_positions: int = Field(default=3, ge=1, le=100)
    max_positions_per_symbol: int = Field(default=1, ge=1, le=20)
    max_total_lots: float = Field(default=0.10, gt=0, le=1000.0)
    max_margin_usage_pct: float = Field(default=30.0, gt=0, le=100.0)
    max_spread_points: int = Field(default=300, ge=0, le=100000)
    max_strategy_lots: float = Field(default=0.10, gt=0, le=1000.0)
    allow_min_lot_override: bool = False
    stop_loss_points: int = Field(default=150, ge=1)
    take_profit_points: float = Field(default=300, ge=1)
    ml_threshold: float = Field(default=0.62, ge=0.0, le=1.0)
    ml_model_path: str = "runtime/model.pkl"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = "INFO"
    log_file: str = "logs/bot.log"
    log_retention_days: int = Field(default=14, ge=1, le=3650)

    @field_validator("timeframe")
    @classmethod
    def _tf_upper(cls, v: str) -> str:
        return v.strip().upper() or "M5"

    @property
    def mt5_password_plain(self) -> str:
        return self.mt5_password.get_secret_value() if self.mt5_password else ""

    @property
    def symbol_list(self) -> list[str]:
        return [s.strip().upper() for s in self.symbols.split(",") if s.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
