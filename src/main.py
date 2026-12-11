import asyncio
import logging
import os
import time

from src.agents.agents import HealthWatchdogAgent, LogRetentionAgent, RiskGuardAgent
from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
from src.brokers.mt5_exness.fake import FakeBroker
from src.core.cent import CentConverter
from src.core.models import OrderRequest
from src.ml.model import MLModel
from src.risk.manager import RiskManager
from src.strategy.signals import StrategyEngine

log = logging.getLogger(__name__)


class BotOrchestrator:
    def __init__(self, settings, state, bus):
        self.s = settings
        self.state = state
        self.bus = bus
        self.risk = RiskManager(settings)
        use_fake = os.environ.get("USE_FAKE_BROKER", "").lower() in {"1", "true", "yes"}
        self.broker = FakeBroker() if use_fake else ExnessMT5Bridge(settings)
        self.ml = MLModel(settings.ml_threshold)
        self.ml.load(settings.ml_model_path)
        self.strategy = StrategyEngine(settings, self.ml)
        self.agents = [HealthWatchdogAgent(state, bus), RiskGuardAgent(self.risk, state, bus), LogRetentionAgent(settings.log_file.rsplit("/", 1)[0] if "/" in settings.log_file else "logs", settings.log_retention_days)]
        self._tasks: list[asyncio.Task] = []
        self._stop = False

    async def execute(self, req: OrderRequest):
        account = await self.broker.account()
        spec = await self.broker.spec(req.symbol)
        tick = await self.broker.tick(req.symbol)
        spread_pts = int(round((tick.ask - tick.bid) / spec.point)) if spec.point else spec.spread_points
        positions = await self.broker.positions()
        margin = None
        try:
            margin = await self.broker.calc_margin(req)
        except Exception:
            margin = None
        decision = await self.risk.evaluate_order(req, spec, account, positions, margin_estimate=margin, spread_points=spread_pts)
        self.state.update(kill_switch=self.risk.kill_switch)
        if not decision.allowed:
            await self.bus.publish("risk.rejected", {"symbol": req.symbol, "side": req.side.value, "reasons": decision.reasons})
            from src.core.models import OrderResult
            return OrderResult(ok=False, message=";".join(decision.reasons))
        req.volume = decision.volume
        result = await self.broker.open_position(req)
        await self.bus.publish("trade.opened" if result.ok else "trade.failed", {"symbol": req.symbol, "side": req.side.value, "volume": req.volume, "ticket": result.ticket, "price": result.price, "decision": decision.reasons})
        self.state.update(trades_today=self.state.trades_today + 1 if result.ok else self.state.trades_today)
        return result

    async def cycle_symbol(self, symbol: str):
        spec = await self.broker.spec(symbol)
        tick = await self.broker.tick(symbol)
        now_ts = time.time()
        self.state.ticks[symbol] = {"symbol": tick.symbol, "bid": tick.bid, "ask": tick.ask, "time": tick.time, "_ts": now_ts}
        await self.bus.publish("tick", {"symbol": tick.symbol, "bid": tick.bid, "ask": tick.ask, "time": tick.time})
        df = None
        try:
            df = await self.broker.rates(symbol, count=300)
        except Exception as e:
            log.warning("rates %s: %s", symbol, e)
        signal = self.strategy.evaluate(symbol, df, tick, spec)
        self.state.update(last_signal={"symbol": signal.symbol, "side": signal.side.value if signal.side else None, "proba": signal.proba, "confidence": signal.confidence, "reason": signal.reason, "spread_points": signal.spread_points})
        await self.bus.publish("signal", {"symbol": signal.symbol, "side": signal.side.value if signal.side else None, "proba": signal.proba, "reason": signal.reason})
        snap = self.state.snapshot()
        if signal.side and snap.get("running") and not snap.get("paused") and not snap.get("kill_switch"):
            req = OrderRequest(symbol=symbol, side=signal.side, volume=spec.volume_min, stop_loss_points=float(self.s.stop_loss_points), take_profit_points=float(self.s.take_profit_points), comment=f"ML{signal.proba:.2f} MSB", magic=self.s.magic_number, entry_price=tick.ask if signal.side.value == "BUY" else tick.bid)
            await self.execute(req)

    async def refresh_state(self):
        try:
            account = await self.broker.account()
            d = account.to_dict()
            conv = CentConverter(account.currency, cent_mode=account.is_cent)
            d["dual"] = {k: conv.dual(getattr(account, k)) for k in ("balance", "equity", "margin_free", "profit")}
            positions = await self.broker.positions()
            self.risk.update_day(account)
            self.state.update(account=d, positions=[{"ticket": p.ticket, "symbol": p.symbol, "side": p.side, "volume": p.volume, "price_open": p.price_open, "sl": p.sl, "tp": p.tp, "profit": p.profit} for p in positions])
        except Exception as e:
            self.state.update(last_error=str(e))
            log.warning("refresh_state: %s", e)

    async def run_forever(self):
        for a in self.agents:
            self._tasks.append(asyncio.create_task(a.run()))
        connected = False
        try:
            if isinstance(self.broker, ExnessMT5Bridge):
                await self.broker.connect()
                connected = True
            else:
                connected = True
            self.state.update(running=True, last_error=None)
            while not self._stop:
                await self.refresh_state()
                snap = self.state.snapshot()
                if snap.get("running") and not snap.get("paused"):
                    for sym in self.s.symbol_list:
                        try:
                            await self.cycle_symbol(sym)
                        except Exception as e:
                            log.warning("cycle %s: %s", sym, e)
                            await self.bus.publish("error", {"symbol": sym, "error": str(e)})
                await self.bus.publish("state.snapshot", self.state.snapshot())
                await asyncio.sleep(5)
        except Exception as e:
            self.state.update(last_error=str(e), running=False)
            log.exception("orchestrator stopped: %s", e)
        finally:
            for a in self.agents:
                a.stop()
            for t in self._tasks:
                t.cancel()

    async def stop(self):
        self._stop = True
        self.state.update(running=False)
        if isinstance(self.broker, ExnessMT5Bridge):
            try:
                await self.broker.shutdown()
            except Exception:
                pass


async def amain():
    from src.core.config import get_settings
    from src.core.events import EventBus
    from src.core.state import AppState
    import logging as lg
    s = get_settings()
    lg.basicConfig(level=getattr(lg, s.log_level.upper(), lg.INFO), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    orch = BotOrchestrator(s, AppState(dry_run=s.dry_run), EventBus())
    await orch.run_forever()


if __name__ == "__main__":
    asyncio.run(amain())
