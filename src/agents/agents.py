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
        self._kill_logged = False

    async def run(self):
        while not self._stop:
            try:
                snap = self.state.snapshot()
                now = time.time()
                trading = bool(snap.get("running") and not snap.get("paused") and not snap.get("kill_switch"))
                stale = [s for s, t in snap.get("ticks", {}).items() if now - (t.get("_ts", now)) > 120] if trading else []
                if stale:
                    await self.bus.publish("health.stale", {"symbols": stale})
                    log.warning("stale ticks %s", stale)
                if snap.get("kill_switch"):
                    if not self._kill_logged:
                        log.warning("health: kill_switch active")
                        self._kill_logged = True
                elif self._kill_logged:
                    log.info("health: kill_switch cleared")
                    self._kill_logged = False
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

    def evaluate_guard(self, snap: dict):
        """Retourne (raison, valeur) a declencher, ou None.

        Ordre : (1) garde-fou catastrophique compte (marge / effondrement equity, seuils
        optionnels) ; (2) garde-fou bot scope magic_number si `risk_bot_guard_enabled` ;
        (3) comportement historique (perte journaliere / drawdown sur l'equity totale).
        """
        acct = snap.get("account", {}) or {}
        eq = float(acct.get("equity", 0) or 0)
        s = self.risk.s
        margin_threshold = float(getattr(s, "account_kill_margin_level_pct", 0.0) or 0.0)
        if margin_threshold > 0 and eq > 0:
            try:
                margin = float(acct.get("margin", 0) or 0)
            except (TypeError, ValueError):
                margin = 0.0
            if margin > 0:
                level = eq / margin * 100.0
                if level < margin_threshold:
                    return ("account_margin_level", level)
        day_start = self.risk.day_start_equity or snap.get("day_start_equity")
        drop_threshold = float(getattr(s, "account_kill_equity_drop_pct", 0.0) or 0.0)
        if drop_threshold > 0 and day_start and eq:
            drop_pct = (float(day_start) - eq) / float(day_start) * 100.0
            if drop_pct >= drop_threshold:
                return ("account_equity_low", drop_pct)
        if bool(getattr(s, "risk_bot_guard_enabled", False)):
            verdict = self.risk.bot_guard_verdict() if hasattr(self.risk, "bot_guard_verdict") else None
            return verdict
        peak = self.risk.peak_equity or snap.get("peak_equity")
        triggered = None
        if day_start and eq:
            loss_pct = (float(day_start) - eq) / float(day_start) * 100
            if loss_pct >= float(s.max_daily_loss_pct):
                triggered = ("max_daily_loss", loss_pct)
        if triggered is None and peak and eq:
            dd_pct = (float(peak) - eq) / float(peak) * 100
            if dd_pct >= float(s.max_drawdown_pct):
                triggered = ("max_drawdown", dd_pct)
        return triggered

    async def run(self):
        while not self._stop:
            try:
                snap = self.state.snapshot()
                triggered = self.evaluate_guard(snap)
                if triggered:
                    catastrophic = str(triggered[0]).startswith("account_")
                    if not self.risk.kill_switch:
                        self.state.update(kill_switch=True, running=False, paused=True)
                        self.risk.activate_kill(triggered[0])
                        await self.bus.publish("risk.kill", {"reason": triggered[0], "pct": triggered[1]})
                        log.warning("RiskGuard kill-switch: %s %.2f%%", triggered[0], triggered[1])
                    elif catastrophic and getattr(self.risk, "kill_reason", None) in getattr(self.risk, "AUTO_KILL_REASONS", set()):
                        # Escalade : un kill auto (bot/historique) ne doit pas masquer une
                        # defaillance catastrophique du compte, qui est permanente.
                        self.risk.activate_kill(triggered[0])
                        await self.bus.publish("risk.kill", {"reason": triggered[0], "pct": triggered[1], "escalated": True})
                        log.warning("RiskGuard kill-switch escalated: %s %.2f%%", triggered[0], triggered[1])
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
