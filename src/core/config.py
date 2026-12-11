from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    mt5_login: int | None = None
    mt5_password: str | None = None
    mt5_server: str | None = None
    mt5_path: str = r"C:\Program Files\MetaTrader 5\terminal64.exe"
    mt5_timeout_ms: int = 60000
    exness_symbol_suffix: str = "c"
    symbols: str = "EURUSD,XAUUSD,BTCUSD,US30"
    timeframe: str = "M5"
    magic_number: int = 20261211
    allow_live_trading: bool = False
    allow_real_cent_trading: bool = False
    real_cent_max_lot: float = 0.01
    real_cent_max_trades: int = 3
    dry_run: bool = True
    risk_per_trade_pct: float = 0.5
    risk_fixed_amount: float | None = None
    max_daily_loss_pct: float = 2.0
    max_drawdown_pct: float = 5.0
    max_open_positions: int = 3
    max_positions_per_symbol: int = 1
    max_total_lots: float = 0.10
    max_margin_usage_pct: float = 30.0
    max_spread_points: int = 300
    max_strategy_lots: float = 0.10
    allow_min_lot_override: bool = False
    stop_loss_points: int = 150
    take_profit_points: float = 300
    ml_threshold: float = 0.62
    ml_model_path: str = "runtime/model.pkl"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    log_level: str = "INFO"
    log_file: str = "logs/bot.log"
    log_retention_days: int = 14

    @property
    def symbol_list(self) -> list[str]:
        return [s.strip().upper() for s in self.symbols.split(",") if s.strip()]


def get_settings() -> Settings:
    return Settings()
