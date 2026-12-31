from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, computed_field, field_validator, Field, ConfigDict, model_validator

# Timeframes reellement alimentees par le bridge MT5 (voir bridge.TIMEFRAMES).
TIMEFRAMES_SUPPORTED = frozenset({"M1", "M5", "M15", "H1", "H4", "D1"})


class AccountMode(str, Enum):
    DEMO = "DEMO"
    REAL_CENT = "REAL_CENT"
    REAL_STANDARD = "REAL_STANDARD"
    UNKNOWN = "UNKNOWN"


class BotState(str, Enum):
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    KILL_SWITCH_ACTIVE = "KILL_SWITCH_ACTIVE"
    DEGRADED = "DEGRADED"


class ExecutionMode(str, Enum):
    OBSERVATION = "OBSERVATION"
    PAPER = "PAPER"
    LIVE_MT5 = "LIVE_MT5"


class PositionSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class SignalType(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    NONE = "NONE"


class LogLevel(str, Enum):
    INFO = "INFO"
    WARN = "WARN"
    ERROR = "ERROR"
    RISK = "RISK"
    TRADE = "TRADE"


class DualAmount(BaseModel):
    model_config = ConfigDict(extra="allow")
    raw: float
    currency_raw: str
    standard: float
    currency_standard: str
    cent_scale: float
    is_cent: bool
    label: str


class AccountSnapshot(BaseModel):
    model_config = ConfigDict(extra="allow")
    login: int | None = None
    server: str | None = None
    account_mode: AccountMode = AccountMode.DEMO
    currency: str = "USC"
    cent_scale: float = 100.0
    balance_raw: float = 0.0
    balance_standard: float = 0.0
    equity_raw: float = 0.0
    equity_standard: float = 0.0
    margin_free_raw: float = 0.0
    margin_used_raw: float = 0.0
    margin_used_standard: float = 0.0
    floating_pnl_raw: float = 0.0
    floating_pnl_standard: float = 0.0
    day_start_equity_raw: float = 0.0
    peak_equity_raw: float = 0.0
    daily_pnl_raw: float = 0.0
    daily_pnl_standard: float = 0.0
    daily_drawdown_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    day_start_equity_raw: float = 0.0
    peak_equity_raw: float = 0.0
    # Garde-fou bot (scope magic_number) + niveau de marge compte (lecture seule, telemetrie).
    bot_guard_enabled: bool = False
    bot_pnl_today_raw: float = 0.0
    bot_pnl_today_standard: float = 0.0
    bot_daily_loss_pct: float = 0.0
    bot_drawdown_pct: float = 0.0
    bot_consecutive_losses: int = 0
    account_margin_level_pct: float | None = None

    @property
    def is_cent(self) -> bool:
        return bool(self.cent_scale and self.cent_scale > 1.0)

    @computed_field
    @property
    def margin_usage_pct(self) -> float:
        total = self.margin_used_raw + self.margin_free_raw
        if total <= 0:
            return 0.0
        return self.margin_used_raw / total * 100.0

    @property
    def balance(self) -> DualAmount:
        std_cur = {"USC": "USD", "EUC": "EUR", "GBC": "GBP", "CHC": "CHF", "JPC": "JPY", "AUC": "AUD", "NZC": "NZD"}.get(self.currency, "USD" if self.is_cent and self.currency.endswith("C") else self.currency)
        label = f"{self.balance_raw:,.2f} {self.currency} ({self.balance_standard:,.2f} {std_cur})" if self.is_cent else f"{self.balance_raw:,.2f} {self.currency}"
        return DualAmount(raw=self.balance_raw, currency_raw=self.currency, standard=self.balance_standard, currency_standard=std_cur, cent_scale=self.cent_scale, is_cent=self.is_cent, label=label)

    @property
    def equity(self) -> DualAmount:
        std_cur = {"USC": "USD", "EUC": "EUR", "GBC": "GBP", "CHC": "CHF", "JPC": "JPY", "AUC": "AUD", "NZC": "NZD"}.get(self.currency, "USD" if self.is_cent and self.currency.endswith("C") else self.currency)
        label = f"{self.equity_raw:,.2f} {self.currency} ({self.equity_standard:,.2f} {std_cur})" if self.is_cent else f"{self.equity_raw:,.2f} {self.currency}"
        return DualAmount(raw=self.equity_raw, currency_raw=self.currency, standard=self.equity_standard, currency_standard=std_cur, cent_scale=self.cent_scale, is_cent=self.is_cent, label=label)


class SystemHealth(BaseModel):
    model_config = ConfigDict(extra="allow")
    mt5_connected: bool = False
    algo_trading_enabled: bool = False
    bot_state: BotState = BotState.PAUSED
    execution_mode: ExecutionMode = ExecutionMode.OBSERVATION
    kill_switch: bool = False
    kill_reason: str | None = None
    dry_run: bool = True
    ping_ms: int = 0
    tick_lag_ms: int = 0
    active_agents: list[str] = Field(default_factory=list)


class PositionItem(BaseModel):
    model_config = ConfigDict(extra="allow")
    ticket: int
    symbol: str
    side: PositionSide
    volume_lots: float
    open_price: float
    current_price: float
    sl: float = 0.0
    tp: float = 0.0
    profit_raw: float = 0.0
    profit_standard: float = 0.0
    ml_confidence: float = 0.0
    open_time: datetime | None = None
    magic_number: int = 0


class CandlePoint(BaseModel):
    model_config = ConfigDict(extra="allow")
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class SignalMarker(BaseModel):
    model_config = ConfigDict(extra="allow")
    time: int
    signal: SignalType
    confidence: float
    regime: str


class LogEntry(BaseModel):
    model_config = ConfigDict(extra="allow")
    timestamp: datetime
    level: LogLevel
    source: str
    message: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class BotConfigPayload(BaseModel):
    model_config = ConfigDict(extra="allow")
    symbol: str = "EURUSD"
    symbol_suffix: str = "c"
    symbols: list[str] = Field(default_factory=list)
    signal_engine_mode: str = "OFF"
    timeframe: str = "M5"
    risk_per_trade_pct: float = Field(default=0.5, gt=0, le=10.0)
    max_daily_loss_pct: float = Field(default=2.0, gt=0, le=50.0)
    max_drawdown_pct: float = Field(default=5.0, gt=0, le=80.0)
    max_open_positions: int = Field(default=3, ge=1, le=100)
    max_open_positions_auto: bool | None = None
    max_positions_per_symbol: int = Field(default=1, ge=1, le=20)
    max_total_lots: float = Field(default=0.10, gt=0, le=1000.0)
    max_margin_usage_pct: float = Field(default=30.0, gt=0, le=100.0)
    max_spread_points: int = Field(default=300, ge=0, le=100000)
    max_spread_points_metals: int | None = Field(default=None, ge=0, le=100000)
    max_spread_points_crypto: int | None = Field(default=None, ge=0, le=100000)
    real_cent_max_lot: float = Field(default=0.01, gt=0, le=10.0)
    allow_min_lot_override: bool = False
    stop_loss_points: int = Field(default=150, ge=1, le=1_000_000)
    take_profit_points: float = Field(default=300, ge=1, le=1_000_000)
    sl_tp_profile: str = "AUTO"
    metals_stop_loss_points: float | None = Field(default=None, ge=1, le=1_000_000)
    metals_take_profit_points: float | None = Field(default=None, ge=1, le=1_000_000)
    crypto_stop_loss_points: float | None = Field(default=None, ge=1, le=1_000_000)
    crypto_take_profit_points: float | None = Field(default=None, ge=1, le=1_000_000)
    calibration: dict[str, Any] | None = None
    ml_confidence_threshold: float = Field(default=0.62, ge=0.0, le=1.0)
    ml_model_path: str = "runtime/model.pkl"
    allow_live_trading: bool = False
    allow_real_cent_trading: bool = False
    dry_run: bool = True
    max_strategy_lots: float = Field(default=0.10, gt=0, le=1000.0)
    magic_number: int = Field(default=20261211, ge=1, le=2_147_483_647)
    # Garde-fou a deux niveaux (lecture seule via l'API : pilote par le .env).
    risk_bot_guard_enabled: bool = False
    risk_bot_max_daily_loss_pct: float = Field(default=10.0, gt=0, le=50.0)
    risk_bot_max_drawdown_pct: float = Field(default=20.0, gt=0, le=80.0)
    risk_bot_max_consecutive_losses: int = Field(default=4, ge=0, le=100)
    account_kill_margin_level_pct: float = Field(default=0.0, ge=0, le=10000)
    account_kill_equity_drop_pct: float = Field(default=0.0, ge=0, le=100)

    @field_validator("timeframe")
    @classmethod
    def _normalize_timeframe(cls, value: str) -> str:
        normalized = (value or "").strip().upper() or "M5"
        if normalized not in TIMEFRAMES_SUPPORTED:
            raise ValueError(f"timeframe must be one of {', '.join(sorted(TIMEFRAMES_SUPPORTED))}")
        return normalized

    @field_validator("sl_tp_profile")
    @classmethod
    def _validate_sl_tp_profile(cls, value: str) -> str:
        normalized = (value or "AUTO").strip().upper()
        if normalized not in {"AUTO", "FOREX", "METALS", "CRYPTO"}:
            raise ValueError("sl_tp_profile must be one of AUTO, FOREX, METALS, CRYPTO")
        return normalized

    @model_validator(mode="after")
    def _validate_risk_thresholds_coherent(self):
        if self.max_daily_loss_pct >= self.max_drawdown_pct:
            raise ValueError(
                "max_daily_loss_pct must be strictly lower than max_drawdown_pct "
                f"(got max_daily_loss_pct={self.max_daily_loss_pct}, max_drawdown_pct={self.max_drawdown_pct})"
            )
        if self.risk_bot_guard_enabled and self.risk_bot_max_daily_loss_pct >= self.risk_bot_max_drawdown_pct:
            raise ValueError(
                "risk_bot_max_daily_loss_pct must be strictly lower than risk_bot_max_drawdown_pct "
                f"(got risk_bot_max_daily_loss_pct={self.risk_bot_max_daily_loss_pct}, "
                f"risk_bot_max_drawdown_pct={self.risk_bot_max_drawdown_pct})"
            )
        pairs = (
            ("stop_loss_points", self.stop_loss_points, "take_profit_points", self.take_profit_points),
            ("metals_stop_loss_points", self.metals_stop_loss_points, "metals_take_profit_points", self.metals_take_profit_points),
            ("crypto_stop_loss_points", self.crypto_stop_loss_points, "crypto_take_profit_points", self.crypto_take_profit_points),
        )
        for sl_name, sl_value, tp_name, tp_value in pairs:
            if sl_value is None or tp_value is None:
                continue
            if float(tp_value) <= float(sl_value):
                raise ValueError(f"{tp_name} must be strictly greater than {sl_name} (ratio R:R > 1)")
        return self


class ControlAction(BaseModel):
    model_config = ConfigDict(extra="allow")
    action: str


class ClosePositionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    ticket: int


class TelemetryMessage(BaseModel):
    model_config = ConfigDict(extra="allow")
    topic: str
    payload: dict[str, Any]
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    ok: bool = True
    running: bool = False
    kill_switch: bool = False
    dry_run: bool = True
    paused: bool = False
    bot_state: str | None = None


class TradeResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    ok: bool
    retcode: int | None = None
    ticket: int | None = None
    volume: float = 0.0
    price: float = 0.0
    message: str = ""
    dry_run: bool = False


class ModifyLevelsRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    ticket: int = Field(default=0, ge=0)
    request_id: str = Field(min_length=1, max_length=128)
    symbol: str = Field(min_length=1, max_length=32)
    sl: float | None = Field(default=None, allow_inf_nan=False)
    tp: float | None = Field(default=None, allow_inf_nan=False)
    source: str = Field(default="CHART_DRAG", max_length=32)
    client_timestamp: str = Field(max_length=64)
    expected_version: int = Field(default=0, ge=0)


class ImpactEstimate(BaseModel):
    model_config = ConfigDict(extra="allow")
    estimated_loss_raw: float
    estimated_loss_standard: float
    estimated_profit_raw: float
    estimated_profit_standard: float


class ModifyLevelsResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    ok: bool
    retcode: int | None = None
    ticket: int
    sl: float
    tp: float
    rollback_to: dict[str, float] | None = None
    impact: ImpactEstimate | None = None
    message: str = ""
    error_code: str | None = None


class PositionLevelsPending(BaseModel):
    model_config = ConfigDict(extra="allow")
    topic: str = "POSITION_LEVELS_PENDING"
    request_id: str
    ticket: int
    symbol: str
    sl: float | None
    tp: float | None


class PositionLevelsUpdated(BaseModel):
    model_config = ConfigDict(extra="allow")
    topic: str = "POSITION_LEVELS_UPDATED"
    request_id: str
    ticket: int
    symbol: str
    sl: float
    tp: float
    impact: ImpactEstimate | None = None


class PositionLevelsRejected(BaseModel):
    model_config = ConfigDict(extra="allow")
    topic: str = "POSITION_LEVELS_REJECTED"
    request_id: str
    ticket: int
    symbol: str
    error_code: str
    message: str
    rollback_to: dict[str, float]