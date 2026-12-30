import asyncio
import random
import time
from abc import ABC, abstractmethod
from collections import deque
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass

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
    ModifyLevelsRequest,
    ModifyLevelsResponse,
    ImpactEstimate,
)
from src.core.scanner import empty_scanner_snapshot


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

    def get_symbols(self) -> list[str]:
        return []

    def get_scanner_snapshot(self, limit: int = 200) -> dict:
        """Journal des decisions de scan (vide par defaut sur les providers sans orchestrateur)."""
        return empty_scanner_snapshot()

    def get_bot_magic(self) -> int:
        """Magic number du bot (0 si inconnu : les deals ne sont alors pas attribuables)."""
        try:
            return int(getattr(getattr(self, "_config", None), "magic_number", 0) or 0)
        except (TypeError, ValueError):
            return 0

    async def get_history_deals(self, days: int = 30) -> list | None:
        """Historique des deals (None si le provider ne l'expose pas). Lecture seule."""
        return None

    @property
    def kpi_source(self) -> str:
        """Origine des KPI exposee par /api/kpi : 'real' ou 'simulation'."""
        return "simulation"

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
    async def modify_position_levels(self, request: ModifyLevelsRequest) -> ModifyLevelsResponse:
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
        self._config = BotConfigPayload(symbols=list(self.SYMBOLS))
        self._account = AccountSnapshot(
            login=None,
            server="FAKE_BROKER_SIMULATION",
            account_mode=AccountMode.DEMO,
            currency="USD",
            cent_scale=1.0,
            balance_raw=154.21,
            balance_standard=154.21,
            equity_raw=155.81,
            equity_standard=155.81,
            margin_free_raw=123.40,
            floating_pnl_raw=1.60,
            floating_pnl_standard=1.60,
            daily_pnl_raw=0.45,
            daily_pnl_standard=0.45,
            daily_drawdown_pct=0.29,
            max_drawdown_pct=2.15,
        )
        self._health = SystemHealth(
            mt5_connected=False,
            algo_trading_enabled=True,
            bot_state=BotState.RUNNING,
            execution_mode=ExecutionMode.PAPER,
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
                spec["spread"] * spec["point"]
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
                open_time=datetime.now(timezone.utc) - timedelta(hours=2),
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
                open_time=datetime.now(timezone.utc) - timedelta(hours=1),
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
            timestamp=datetime.now(timezone.utc),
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
                    spec["spread"] * spec["point"]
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
                    spec["spread"] * spec["point"]
                    if pos.side == PositionSide.BUY:
                        pos.profit_raw = (pos.current_price - pos.open_price) * pos.volume_lots * 100000 / pos.current_price
                    else:
                        pos.profit_raw = (pos.open_price - pos.current_price) * pos.volume_lots * 100000 / pos.current_price
                    pos.profit_standard = pos.profit_raw / self._account.cent_scale
                total_pnl = sum(p.profit_raw for p in self._positions)
                self._account.equity_raw = self._account.balance_raw + total_pnl
                self._account.equity_standard = self._account.equity_raw / self._account.cent_scale
                self._account.floating_pnl_raw = total_pnl
                self._account.floating_pnl_standard = total_pnl / self._account.cent_scale
                self._equity_curve.append(self._account.equity_raw)
                self._notify({"topic": "positions", "payload": [p.model_dump(mode="json") for p in self._positions]})
                self._notify({"topic": "account", "payload": self._account.model_dump(mode="json")})
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(1)

    async def _log_loop(self) -> None:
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

    def get_symbols(self) -> list[str]:
        return list(self.SYMBOLS)

    def get_logs(self, count: int) -> list[LogEntry]:
        logs = list(self._logs)
        return logs[:count] if count > 0 else logs

    def get_config(self) -> BotConfigPayload:
        from src.core.asset_class import calibration_table

        self._config.symbols = list(self.SYMBOLS)
        self._config.calibration = calibration_table(
            self._config.stop_loss_points,
            self._config.take_profit_points,
            metals_sl=self._config.metals_stop_loss_points,
            metals_tp=self._config.metals_take_profit_points,
            crypto_sl=self._config.crypto_stop_loss_points,
            crypto_tp=self._config.crypto_take_profit_points,
        )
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
                self._account.balance_standard = self._account.balance_raw / self._account.cent_scale
                self._positions.pop(i)
                self._add_log(LogLevel.TRADE, "Control", "Position closed", {"ticket": ticket, "pnl_raw": pnl})
                self._notify({"topic": "positions", "payload": [p.model_dump(mode="json") for p in self._positions]})
                self._notify({"topic": "account", "payload": self._account.model_dump(mode="json")})
                return True
        return False

    async def close_all_positions(self) -> bool:
        for pos in list(self._positions):
            await self.close_position(pos.ticket)
        return True

    async def modify_position_levels(self, request: ModifyLevelsRequest) -> ModifyLevelsResponse:
        for pos in self._positions:
            if pos.ticket == request.ticket:
                old_sl = pos.sl
                old_tp = pos.tp
                new_sl = request.sl if request.sl is not None else pos.sl
                new_tp = request.tp if request.tp is not None else pos.tp
                self._notify({"topic": "position_levels_pending", "payload": {"request_id": request.request_id, "ticket": request.ticket, "symbol": pos.symbol, "sl": new_sl, "tp": new_tp}})
                
                spec = self.SYMBOL_SPECS.get(pos.symbol, {"base": pos.current_price, "spread": 10, "digits": 5, "point": 0.00001})
                digits = spec["digits"]
                point = spec["point"]
                spread_pts = spec["spread"]
                
                # Validate SL/TP for BUY: sl < bid, tp > ask
                # For SELL: sl > ask, tp < bid
                tick = pos.current_price
                bid = tick - (spread_pts * point / 2)
                ask = tick + (spread_pts * point / 2)
                
                min_dist = max(0 * point, spread_pts * point)  # stops_level = 0 for mock
                
                if pos.side == PositionSide.BUY:
                    if new_sl > 0 and not (new_sl < bid - min_dist):
                        return ModifyLevelsResponse(
                            ok=False,
                            retcode=10016,
                            ticket=request.ticket,
                            sl=old_sl,
                            tp=old_tp,
                            rollback_to={"sl": old_sl, "tp": old_tp},
                            error_code="STOPS_LEVEL_VIOLATION",
                            message=f"SL {new_sl} must be below bid - stops_level",
                        )
                    if new_tp > 0 and not (new_tp > ask + min_dist):
                        return ModifyLevelsResponse(
                            ok=False,
                            retcode=10016,
                            ticket=request.ticket,
                            sl=old_sl,
                            tp=old_tp,
                            rollback_to={"sl": old_sl, "tp": old_tp},
                            error_code="STOPS_LEVEL_VIOLATION",
                            message=f"TP {new_tp} must be above ask + stops_level",
                        )
                else:  # SELL
                    if new_sl > 0 and not (new_sl > ask + min_dist):
                        return ModifyLevelsResponse(
                            ok=False,
                            retcode=10016,
                            ticket=request.ticket,
                            sl=old_sl,
                            tp=old_tp,
                            rollback_to={"sl": old_sl, "tp": old_tp},
                            error_code="STOPS_LEVEL_VIOLATION",
                            message=f"SL {new_sl} must be above ask + stops_level",
                        )
                    if new_tp > 0 and not (new_tp < bid - min_dist):
                        return ModifyLevelsResponse(
                            ok=False,
                            retcode=10016,
                            ticket=request.ticket,
                            sl=old_sl,
                            tp=old_tp,
                            rollback_to={"sl": old_sl, "tp": old_tp},
                            error_code="STOPS_LEVEL_VIOLATION",
                            message=f"TP {new_tp} must be below bid - stops_level",
                        )
                
                # Round to digits
                if new_sl > 0:
                    new_sl = round(new_sl, digits)
                if new_tp > 0:
                    new_tp = round(new_tp, digits)
                
                # Calculate impact estimate
                volume = pos.volume_lots
                contract_size = 100000.0
                
                if pos.side == PositionSide.BUY:
                    estimated_loss_raw = (pos.open_price - new_sl) * volume * contract_size / pos.open_price if new_sl > 0 else 0
                    estimated_profit_raw = (new_tp - pos.open_price) * volume * contract_size / pos.open_price if new_tp > 0 else 0
                else:
                    estimated_loss_raw = (new_sl - pos.open_price) * volume * contract_size / pos.open_price if new_sl > 0 else 0
                    estimated_profit_raw = (pos.open_price - new_tp) * volume * contract_size / pos.open_price if new_tp > 0 else 0
                
                impact = ImpactEstimate(
                    estimated_loss_raw=round(estimated_loss_raw, 2),
                    estimated_loss_standard=round(estimated_loss_raw / 100.0, 2),
                    estimated_profit_raw=round(estimated_profit_raw, 2),
                    estimated_profit_standard=round(estimated_profit_raw / 100.0, 2),
                )
                
                # Update position
                pos.sl = new_sl
                pos.tp = new_tp
                
                # Notify
                self._notify({
                    "topic": "position_levels_updated",
                    "payload": {
                        "request_id": request.request_id,
                        "ticket": request.ticket,
                        "symbol": pos.symbol,
                        "sl": new_sl,
                        "tp": new_tp,
                        "impact": impact.model_dump(mode="json"),
                    }
                })
                
                self._notify({"topic": "positions", "payload": [p.model_dump(mode="json") for p in self._positions]})
                
                return ModifyLevelsResponse(
                    ok=True,
                    retcode=10009,
                    ticket=request.ticket,
                    sl=new_sl,
                    tp=new_tp,
                    impact=impact,
                    message="SL/TP updated",
                )
        
        return ModifyLevelsResponse(
            ok=False,
            retcode=10016,
            ticket=request.ticket,
            sl=0,
            tp=0,
            rollback_to={},
            error_code="POSITION_NOT_FOUND",
            message="Position not found",
        )

    def subscribe(self, callback) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def unsubscribe(self, callback) -> None:
        if callback in self._callbacks:
            self._callbacks.remove(callback)