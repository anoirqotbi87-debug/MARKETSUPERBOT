from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class TradeMode(str, Enum):
    DEMO = "DEMO"
    REAL = "REAL"
    UNKNOWN = "UNKNOWN"


class OrderStatus(str, Enum):
    ACCEPTED = "accepted"
    PENDING = "pending"
    PARTIAL = "partial"
    FILLED = "filled"
    FAILED = "failed"


@dataclass
class SymbolSpec:
    symbol: str
    base_symbol: str
    digits: int = 5
    point: float = 0.00001
    volume_min: float = 0.01
    volume_max: float = 50.0
    volume_step: float = 0.01
    trade_contract_size: float = 100000.0
    stops_level: int = 0
    spread_points: int = 0
    trade_tick_value: float = 1.0
    trade_tick_size: float = 0.00001
    filling_mode_mask: int = 3
    margin_initial: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class AccountState:
    login: int | None = None
    server: str | None = None
    currency: str = "USD"
    trade_mode: TradeMode = TradeMode.UNKNOWN
    balance: float = 0.0
    equity: float = 0.0
    margin: float = 0.0
    margin_free: float = 0.0
    profit: float = 0.0
    is_cent: bool = False
    connected: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "trade_mode": self.trade_mode.value}


@dataclass
class Tick:
    symbol: str
    bid: float
    ask: float
    time: int = 0
    point: float = 0.00001

    @property
    def spread_points(self) -> int:
        if not self.point:
            return 0
        return int(round((self.ask - self.bid) / self.point))


@dataclass
class OrderRequest:
    symbol: str
    side: Side
    volume: float
    stop_loss_points: float | None = None
    take_profit_points: float | None = None
    comment: str = "MARKETSUPERBOT"
    magic: int = 20261211
    entry_price: float | None = None
    planned_risk_amount: float | None = None
    planned_stop_loss: float | None = None


@dataclass
class OrderResult:
    ok: bool
    retcode: int | None = None
    ticket: int | None = None
    deal: int | None = None
    volume: float = 0.0
    price: float = 0.0
    message: str = ""
    raw: Any = None
    dry_run: bool = False
    status: OrderStatus | None = None
    requested_volume: float | None = None
    filled_volume: float = 0.0
    reconciliation_required: bool = False

    def __post_init__(self) -> None:
        if self.status is None:
            if not self.ok:
                self.status = OrderStatus.FAILED
            elif self.volume > 0:
                self.status = OrderStatus.FILLED
            else:
                self.status = OrderStatus.ACCEPTED
        if self.requested_volume is None and self.volume > 0:
            self.requested_volume = self.volume
        if self.status == OrderStatus.FILLED and self.filled_volume == 0:
            self.filled_volume = self.volume


@dataclass
class Position:
    ticket: int
    symbol: str
    side: str
    volume: float
    price_open: float
    sl: float = 0.0
    tp: float = 0.0
    profit: float = 0.0
    magic: int = 0
    comment: str = ""
    time: int = 0


@dataclass
class RiskDecision:
    allowed: bool
    volume: float = 0.0
    reasons: list[str] = field(default_factory=list)
    risk_amount: float = 0.0
    loss_per_lot: float = 0.0
    estimated_margin: float | None = None
    estimated_profit_at_tp: float | None = None


@dataclass
class Signal:
    symbol: str
    side: Side | None
    confidence: float = 0.0
    proba: float = 0.0
    reason: str = ""
    entry_price: float | None = None
    spread_points: int = 0
    stop_loss_points: float | None = None
    take_profit_points: float | None = None
