import asyncio
import random
import time
from abc import ABC, abstractmethod
from collections import deque
from datetime import datetime, timedelta
from typing import Any
from dataclasses import dataclass, field

from src.api.schemas import (
    AccountSnapshot,
    SystemHealth,
    PositionItem,
    CandlePoint,
    SignalMarker,
    LogEntry,
    BotConfigPayload,
    AccountMode,
    BotState,
    ExecutionMode,
    PositionSide,
    SignalType,
    LogLevel,
)


@dataclass
class TickData:
    symbol: str
    bid: float
    ask: float
    time: int
    spread_points: int


class TelemetryProvider(ABC):
    @abstractmethod
    async def start(self) -> None:
        pass

    @abstractmethod
    async def stop(self) -> None:
        pass

    @abstractmethod
    def get_account_snapshot(self) -> AccountSnapshot:
        pass

    @abstractmethod
    def get_system_health(self) -> SystemHealth:
        pass

    @abstractmethod
    def get_positions(self) -> list[PositionItem]:
        pass

    @abstractmethod
    def get_candles(self, symbol: str, timeframe: str, count: int) -> list[CandlePoint]:
        pass

    @abstractmethod
    def get_signals(self, symbol: str, count: int) -> list[SignalMarker]:
        pass

    @abstractmethod
    def get_logs(self, count: int) -> list[LogEntry]:
        pass

    @abstractmethod
    def get_config(self) -> BotConfigPayload:
        pass

    @abstractmethod
    async def set_config(self, config: BotConfigPayload) -> bool:
        pass

    @abstractmethod
    async def control_start(self) -> bool:
        pass

    @abstractmethod
    async def control_pause(self) -> bool:
        pass

    @abstractmethod
    async def control_kill_switch(self, activate: bool) -> bool:
        pass

    @abstractmethod
    async def close_position(self, ticket: int) -> bool:
        pass

    @abstractmethod
    async def close_all_positions(self) -> bool:
        pass

    @abstractmethod
    def subscribe(self, callback) -> None:
        pass

    @abstractmethod
    def unsubscribe(self, callback) -> None:
        pass


class MockExnessCentStream(TelemetryProvider):
    SYMBOLS = ["EURUSDc", "XAUUSDc", "BTCUSDc"]
    SYMBOL_SPECS = {
        "EURUSDc": {"base": 1.0850, "spread": 1.5, "digits": 5, "point": 0.00001},
        "XAUUSDc": {"base": 2040.0, "spread": 25, "digits": 2, "point": 0.01},
        "BTCUSDc": {"base": 43500.0, "spread": 120, "digits": 2, "point": 0.01},
    }

    def __init__(self):
        self._running = False
        self._callbacks: list[callable] = []
        self._config = BotConfigPayload()
        self._account = AccountSnapshot(
            login=12345678,
            server="Exness-MT5-Real",
            account_mode=AccountMode.REAL_CENT,
            currency="USC",
            cent_scale=100.0,
            balance_raw=15420.50,
            balance_standard=154.21,
            equity_raw=15580.75,
            equity_standard=155.81,
            margin_free_raw=12340.00,
            floating_pnl_raw=160.25,
            floating_pnl_standard=1.60,
            daily_pnl_raw=45.30,
            daily_pnl_standard=0.45,
            daily_drawdown_pct=0.29,
            max_drawdown_pct=2.15,
        )
        self._health = SystemHealth(
            mt5_connected=True,
            algo_trading_enabled=True,
            bot_state=BotState.RUNNING,
            execution_mode=ExecutionMode.LIVE_MT5,
            ping_ms=12,
            tick_lag_ms=3,
            active_agents=["HealthWatchdog", "RiskGuard", "LogRetention", "DocSync"],
        )
        self._positions: list[PositionItem] = []
        self._candles: dict[str, deque] = {s: deque(maxlen=500) for s in self.SYMBOLS}
        self._signals: dict[str, deque] = {s: deque(maxlen=100) for s in self.SYMBOLS}
        self._logs: deque = deque(maxlen=1000)
        self._tick_tasks: list[asyncio.Task] = []
        self._candle_tasks: list[asyncio.Task] = []
        self._position_tasks: list[asyncio.Task] = []
        self._log_tasks: list[asyncio.Task] = []
        self._equity_curve: deque = deque(maxlen=1000)
        self._init_mock_data()

    def _init_mock_data(self) -> None:
        base_time = int(time.time())
        for symbol in self.SYMBOLS:
            spec = self.SYMBOL_SPECS[symbol]
            price = spec["base"]
            for i in range(500):
                t = base_time - (500 - i) * 60
                change = random.uniform(-0.001, 0.001)
                price *= (1 + change)
                spread = spec["spread"] * spec["point"]
                self._candles[symbol].append(CandlePoint(
                    time=t,
                    open=price * (1 + random.uniform(-0.0005, 0.0005)),
                    high=price * (1 + abs(random.uniform(0, 0.001))),
                    low=price * (1 - abs(random.uniform(0, 0.001))),
                    close=price,
                    volume=random.uniform(100, 1000),
                ))
                if random.random() < 0.05:
                    self._signals[symbol].append(SignalMarker(
                        time=t,
                        signal=random.choice([SignalType.BUY, SignalType.SELL]),
                        confidence=random.uniform(0.6, 0.95),
                        regime=random.choice(["TREND", "RANGE", "BREAKOUT"]),
                    ))

        self._positions = [
            PositionItem(
                ticket=987654321,
                symbol="EURUSDc",
                side=PositionSide.BUY,
                volume_lots=0.01,
                open_price=1.08450,
                current_price=1.08520,
                sl=1.08300,
                tp=1.08700,
                profit_raw=70.00,
                profit_standard=0.70,
                ml_confidence=0.78,
                open_time=datetime.utcnow() - timedelta(hours=2),
                magic_number=20261211,
            ),
            PositionItem(
                ticket=987654322,
                symbol="XAUUSDc",
                side=PositionSide.SELL,
                volume_lots=0.02,
                open_price=2042.50,
                current_price=2039.80,
                sl=2046.00,
                tp=2035.00,
                profit_raw=54.00,
                profit_standard=0.54,
                ml_confidence=0.82,
                open_time=datetime.utcnow() - timedelta(hours=1),
                magic_number=20261211,
            ),
        ]

        for pos in self._positions:
            self._equity_curve.append(self._account.equity_raw + pos.profit_raw)

        self._add_log(LogLevel.INFO, "System", "MockExnessCentStream initialized")
        self._add_log(LogLevel.INFO, "HealthWatchdog", "MT5 connection established", {"ping_ms": 12})
        self._add_log(LogLevel.INFO, "RiskGuard", "Risk parameters validated", {"max_daily_loss_pct": 2.0})
        self._add_log(LogLevel.TRADE, "Strategy", "Position opened", {"ticket": 987654321, "symbol": "EURUSDc", "side": "BUY"})
        self._add_log(LogLevel.TRADE, "Strategy", "Position opened", {"ticket": 987654322, "symbol": "XAUUSDc", "side": "SELL"})

    def _add_log(self, level: LogLevel, source: str, message: str, metadata: dict | None = None) -> None:
        entry = LogEntry(
            timestamp=datetime.utcnow(),
            level=level,
            source=source,
            message=message,
            metadata=metadata or {},
        )
        self._logs.appendleft(entry)
        self._notify({"topic": "log", "payload": entry.model_dump(mode="json")})

    def _notify(self, event: dict) -> None:
        for cb in self._callbacks:
            try:
                cb(event)
            except Exception:
                pass

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._tick_tasks = [asyncio.create_task(self._tick_loop(s)) for s in self.SYMBOLS]
        self._candle_tasks = [asyncio.create_task(self._candle_loop(s)) for s in self.SYMBOLS]
        self._position_tasks = [asyncio.create_task(self._position_loop())]
        self._log_tasks = [asyncio.create_task(self._log_loop())]
        self._health.bot_state = BotState.RUNNING
        self._notify({"topic": "health", "payload": self._health.model_dump(mode="json")})
        self._add_log(LogLevel.INFO, "System", "Telemetry streams started")

    async def stop(self) -> None:
        self._running = False
        for task in self._tick_tasks + self._candle_tasks + self._position_tasks + self._log_tasks:
            task.cancel()
        await asyncio.gather(*self._tick_tasks, *self._candle_tasks, *self._position_tasks, *self._log_tasks, return_exceptions=True)
        self._tick_tasks.clear()
        self._candle_tasks.clear()
        self._position_tasks.clear()
        self._log_tasks.clear()
        self._health.bot_state = BotState.PAUSED
        self._notify({"topic": "health", "payload": self._health.model_dump(mode="json")})
        self._add_log(LogLevel.INFO, "System", "Telemetry streams stopped")

    async def _tick_loop(self, symbol: str) -> None:
        spec = self.SYMBOL_SPECS[symbol]
        price = spec["base"]
        while self._running:
            try:
                change = random.uniform(-0.0002, 0.0002)
                price *= (1 + change)
                spread = spec["spread"] * spec["point"]
                bid = price - spread / 2
                ask = price + spread / 2
                tick = TickData(
                    symbol=symbol,
                    bid=round(bid, spec["digits"]),
                    ask=round(ask, spec["digits"]),
                    time=int(time.time()),
                    spread_points=spec["spread"],
                )
                self._notify({"topic": "tick", "payload": {"symbol": symbol, "bid": tick.bid, "ask": tick.ask, "time": tick.time, "spread_points": tick.spread_points}})
                await asyncio.sleep(random.uniform(0.1, 0.3))
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(0.5)

    async def _candle_loop(self, symbol: str) -> None:
        spec = self.SYMBOL_SPECS[symbol]
        while self._running:
            try:
                await asyncio.sleep(60)
                last = self._candles[symbol][-1] if self._candles[symbol] else None
                if last:
                    change = random.uniform(-0.001, 0.001)
                    new_close = last.close * (1 + change)
                    spread = spec["spread"] * spec["point"]
                    candle = CandlePoint(
                        time=int(time.time()),
                        open=last.close,
                        high=max(last.close, new_close) * (1 + abs(random.uniform(0, 0.0005))),
                        low=min(last.close, new_close) * (1 - abs(random.uniform(0, 0.0005))),
                        close=new_close,
                        volume=random.uniform(100, 1000),
                    )
                    self._candles[symbol].append(candle)
                    self._notify({"topic": "candle", "payload": {"symbol": symbol, **candle.model_dump(mode="json")}})
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(5)

    async def _position_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(1)
                for pos in self._positions:
                    spec = self.SYMBOL_SPECS.get(pos.symbol, {"base": pos.current_price, "spread": 10, "digits": 5, "point": 0.00001})
                    change = random.uniform(-0.0005, 0.0005)
                    pos.current_price *= (1 + change)
                    spread = spec["spread"] * spec["point"]
                    if pos.side == PositionSide.BUY:
                        pos.profit_raw = (pos.current_price - pos.open_price) * pos.volume_lots * 100000 / pos.current_price
                    else:
                        pos.profit_raw = (pos.open_price - pos.current_price) * pos.volume_lots * 100000 / pos.current_price
                    pos.profit_standard = pos.profit_raw / 100.0
                total_pnl = sum(p.profit_raw for p in self._positions)
                self._account.equity_raw = self._account.balance_raw + total_pnl
                self._account.equity_standard = self._account.equity_raw / 100.0
                self._account.floating_pnl_raw = total_pnl
                self._account.floating_pnl_standard = total_pnl / 100.0
                self._equity_curve.append(self._account.equity_raw)
                self._notify({"topic": "positions", "payload": [p.model_dump(mode="json") for p in self._positions]})
                self._notify({"topic": "account", "payload": self._account.model_dump(mode="json")})
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(1)

    async def _log_loop(self) -> None:
        agents = ["HealthWatchdog", "RiskGuard", "LogRetention", "DocSync"]
        messages = [
            ("HealthWatchdog", "MT5 heartbeat OK", LogLevel.INFO),
            ("RiskGuard", "Daily loss check passed", LogLevel.INFO),
            ("LogRetention", "Rotated log files", LogLevel.INFO),
            ("DocSync", "Synced documentation", LogLevel.INFO),
            ("Strategy", "Signal generated", LogLevel.TRADE),
            ("RiskGuard", "Spread within limits", LogLevel.RISK),
        ]
        while self._running:
            try:
                await asyncio.sleep(random.uniform(5, 15))
                source, msg, level = random.choice(messages)
                self._add_log(level, source, msg)
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(5)

    def get_account_snapshot(self) -> AccountSnapshot:
        return self._account

    def get_system_health(self) -> SystemHealth:
        return self._health

    def get_positions(self) -> list[PositionItem]:
        return self._positions

    def get_candles(self, symbol: str, timeframe: str, count: int) -> list[CandlePoint]:
        candles = list(self._candles.get(symbol, []))
        return candles[-count:] if count > 0 else candles

    def get_signals(self, symbol: str, count: int) -> list[SignalMarker]:
        signals = list(self._signals.get(symbol, []))
        return signals[-count:] if count > 0 else signals

    def get_logs(self, count: int) -> list[LogEntry]:
        logs = list(self._logs)
        return logs[:count] if count > 0 else logs

    def get_config(self) -> BotConfigPayload:
        return self._config

    async def set_config(self, config: BotConfigPayload) -> bool:
        self._config = config
        self._add_log(LogLevel.INFO, "Config", "Configuration updated", config.model_dump(mode="json"))
        return True

    async def control_start(self) -> bool:
        self._health.bot_state = BotState.RUNNING
        self._notify({"topic": "health", "payload": self._health.model_dump(mode="json")})
        self._add_log(LogLevel.INFO, "Control", "Bot started")
        return True

    async def control_pause(self) -> bool:
        self._health.bot_state = BotState.PAUSED
        self._notify({"topic": "health", "payload": self._health.model_dump(mode="json")})
        self._add_log(LogLevel.INFO, "Control", "Bot paused")
        return True

    async def control_kill_switch(self, activate: bool) -> bool:
        self._health.bot_state = BotState.KILL_SWITCH_ACTIVE if activate else BotState.PAUSED
        self._health.algo_trading_enabled = not activate
        self._notify({"topic": "health", "payload": self._health.model_dump(mode="json")})
        self._add_log(LogLevel.WARN if activate else LogLevel.INFO, "Control", f"Kill switch {'activated' if activate else 'deactivated'}")
        return True

    async def close_position(self, ticket: int) -> bool:
        for i, pos in enumerate(self._positions):
            if pos.ticket == ticket:
                pnl = pos.profit_raw
                self._account.balance_raw += pnl
                self._account.balance_standard = self._account.balance_raw / 100.0
                self._positions.pop(i)
                self._add_log(LogLevel.TRADE, "Control", f"Position closed", {"ticket": ticket, "pnl_raw": pnl})
                self._notify({"topic": "positions", "payload": [p.model_dump(mode="json") for p in self._positions]})
                self._notify({"topic": "account", "payload": self._account.model_dump(mode="json")})
                return True
        return False

    async def close_all_positions(self) -> bool:
        for pos in list(self._positions):
            await self.close_position(pos.ticket)
        return True

    def subscribe(self, callback) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def unsubscribe(self, callback) -> None:
        if callback in self._callbacks:
            self._callbacks.remove(callback)