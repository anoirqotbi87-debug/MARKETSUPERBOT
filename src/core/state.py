import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AppState:
    running: bool = False
    paused: bool = False
    kill_switch: bool = False
    dry_run: bool = True
    account: dict[str, Any] = field(default_factory=dict)
    positions: list[dict[str, Any]] = field(default_factory=list)
    ticks: dict[str, dict[str, Any]] = field(default_factory=dict)
    last_signal: dict[str, Any] | None = None
    day_start_equity: float | None = None
    peak_equity: float | None = None
    trades_today: int = 0
    last_error: str | None = None
    connected: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self.running, "paused": self.paused, "kill_switch": self.kill_switch,
                "dry_run": self.dry_run, "connected": self.connected,
                "account": dict(self.account), "positions": [dict(p) for p in self.positions],
                "ticks": {k: dict(v) for k, v in self.ticks.items()}, "last_signal": self.last_signal,
                "day_start_equity": self.day_start_equity, "peak_equity": self.peak_equity,
                "trades_today": self.trades_today, "last_error": self.last_error,
            }

    def update(self, **kw: Any) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def set_tick(self, symbol: str, tick: dict[str, Any]) -> None:
        with self._lock:
            self.ticks[symbol] = dict(tick)

    def incr_trades(self, n: int = 1) -> int:
        with self._lock:
            self.trades_today += n
            return self.trades_today
