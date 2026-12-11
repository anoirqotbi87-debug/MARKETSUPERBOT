import asyncio
import logging
import time
from pathlib import Path

log = logging.getLogger(__name__)


class HealthWatchdogAgent:
    def __init__(self, state, bus, interval=10):
        self.state = state
        self.bus = bus
        self.interval = interval
        self._stop = False
        self.last_tick: dict[str, float] = {}

    async def run(self):
        while not self._stop:
            try:
                snap = self.state.snapshot()
                now = time.time()
                stale = [s for s, t in snap.get("ticks", {}).items() if now - (t.get("_ts", now)) > 120]
                if stale:
                    await self.bus.publish("health.stale", {"symbols": stale})
                    log.warning("stale ticks %s", stale)
                if snap.get("kill_switch"):
                    log.warning("health: kill_switch active")
                await self.bus.publish("health.ok", {"ts": now})
            except Exception as e:
                log.exception("watchdog %s", e)
            await asyncio.sleep(self.interval)

    def stop(self):
        self._stop = True


class RiskGuardAgent:
    def __init__(self, risk, state, bus, interval=15):
        self.risk = risk
        self.state = state
        self.bus = bus
        self.interval = interval
        self._stop = False

    async def run(self):
        while not self._stop:
            try:
                snap = self.state.snapshot()
                acct = snap.get("account", {})
                eq = acct.get("equity", 0)
                if self.risk.day_start_equity and acct.get("equity"):
                    loss_pct = (self.risk.day_start_equity - eq) / self.risk.day_start_equity * 100 if self.risk.day_start_equity else 0
                    if loss_pct >= 2.0:
                        self.risk.activate_kill()
                        await self.bus.publish("risk.kill", {"loss_pct": loss_pct})
            except Exception as e:
                log.exception("riskguard %s", e)
            await asyncio.sleep(self.interval)

    def stop(self):
        self._stop = True


class LogRetentionAgent:
    def __init__(self, log_dir="logs", retention_days=14, interval=3600):
        self.log_dir = Path(log_dir)
        self.retention_days = retention_days
        self.interval = interval
        self._stop = False

    async def run(self):
        while not self._stop:
            self.purge_once()
            await asyncio.sleep(self.interval)

    def purge_once(self) -> int:
        now = time.time()
        max_age = self.retention_days * 86400
        deleted = 0
        if self.log_dir.exists():
            for f in self.log_dir.glob("*.log*"):
                try:
                    if now - f.stat().st_mtime > max_age:
                        f.unlink()
                        deleted += 1
                except Exception:
                    pass
        return deleted

    def stop(self):
        self._stop = True


class DocSyncAgent:
    def __init__(self, state_path="docs/AGENT_STATE.md", interval=300):
        self.state_path = Path(state_path)
        self.interval = interval
        self._stop = False

    async def run(self):
        while not self._stop:
            await asyncio.sleep(self.interval)

    def touch(self, note: str) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        if not self.state_path.exists():
            self.state_path.write_text("# AGENT_STATE\n", encoding="utf-8")
        with self.state_path.open("a", encoding="utf-8") as fh:
            fh.write(f"\n- [{stamp}] {note}\n")

    def stop(self):
        self._stop = True
