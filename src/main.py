import asyncio
import logging
import math
import os
import time

from src.agents.agents import HealthWatchdogAgent, LogRetentionAgent, RiskGuardAgent
from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
from src.brokers.mt5_exness.fake import FakeBroker
from src.brokers.paper import ReproduciblePaperBroker
from src.core.cent import CentConverter
from src.core.models import OrderRequest, OrderResult, OrderStatus
from src.ml.model import MLModel
from src.risk.manager import RiskManager
from src.strategy.signals import StrategyEngine

log = logging.getLogger(__name__)


# Intervalle minimal (secondes) entre deux rafraîchissements complets de barres
# par symbole dans le cycle de l'orchestrateur. Reduit la contention IPC vers
# MetaTrader 5 (copy_rates_from_pos count=300 x symboles x cycle de 5s) tout en
# conservant la fraicheur des ticks/cours et des garde-fous risque/marge/deals.
RATES_REFRESH_INTERVAL = 60.0


def _use_fake(settings) -> bool:
    env = os.environ.get("USE_FAKE_BROKER", "").strip().lower()
    if env in {"1", "true", "yes"}:
        return True
    if env in {"0", "false", "no"}:
        return False
    return bool(getattr(settings, "use_fake_broker", False))


class BotOrchestrator:
    def __init__(self, settings, state, bus):
        self.s = settings
        self.state = state
        self.bus = bus
        risk_state_path = None
        if not getattr(settings, "use_paper_broker", False) and not _use_fake(settings):
            risk_state_path = getattr(settings, "risk_state_path", None)
        self.risk = RiskManager(settings, state_path=risk_state_path)
        if getattr(settings, "use_paper_broker", False):
            if not settings.dry_run:
                raise RuntimeError("Paper broker requires DRY_RUN=true")
            self.broker = ReproduciblePaperBroker(ticks_csv_path=settings.paper_ticks_csv)
        elif _use_fake(settings):
            self.broker = FakeBroker()
        else:
            self.broker = ExnessMT5Bridge(settings)
        self.ml = MLModel(settings.ml_threshold)
        self.ml.load(settings.ml_model_path, expected_sha256=settings.ml_model_sha256)
        self.strategy = StrategyEngine(settings, self.ml)
        log_dir = settings.log_file.rsplit("/", 1)[0] if "/" in settings.log_file else "logs"
        if "\\" in log_dir:
            log_dir = log_dir.rsplit("\\", 1)[0]
        self.agents = [HealthWatchdogAgent(state, bus), RiskGuardAgent(self.risk, state, bus), LogRetentionAgent(log_dir, settings.log_retention_days)]
        self._tasks: list[asyncio.Task] = []
        self._stop = False
        self._rates_cache: dict[str, tuple[float, object | None]] = {}

    def sync_kill_from_state(self) -> None:
        snap = self.state.snapshot()
        if snap.get("kill_switch") and not self.risk.kill_switch:
            self.risk.activate_kill()
        elif not snap.get("kill_switch") and self.risk.kill_switch:
            self.risk.deactivate_kill()

    async def _sync_external_trades(self) -> None:
        counter = getattr(self.broker, "deals_count_since", None)
        if counter is None:
            return
        try:
            counts = await counter(self.risk.day_epoch_start())
        except Exception as e:
            log.warning("external trades sync unavailable: %s", e)
            return
        if counts is not None:
            self.risk.sync_external_trades(int(counts.get("total_entry", 0) or 0))

    async def execute(self, req: OrderRequest):
        self.sync_kill_from_state()
        account = await self.broker.account()
        if not account.connected:
            raise RuntimeError("account data unavailable; refusing order")
        spec = await self.broker.spec(req.symbol)
        tick = await self.broker.tick(req.symbol)
        spread_pts = tick.spread_points if tick.point else spec.spread_points
        positions = await self.broker.positions()
        margin = await self.broker.calc_margin(req)
        if margin is None or not math.isfinite(float(margin)) or float(margin) <= 0:
            return OrderResult(
                ok=False,
                message="margin_unavailable",
                status=OrderStatus.FAILED,
                requested_volume=req.volume,
            )
        snap = self.state.snapshot()
        await self._sync_external_trades()
        decision = await self.risk.evaluate_order(req, spec, account, positions, margin_estimate=margin, spread_points=spread_pts, trades_today=int(snap.get("trades_today") or 0))
        self.state.update(kill_switch=self.risk.kill_switch)
        if not decision.allowed:
            await self.bus.publish("risk.rejected", {"symbol": req.symbol, "side": req.side.value, "reasons": decision.reasons})
            return OrderResult(ok=False, message=";".join(decision.reasons))
        req.volume = decision.volume
        req.planned_risk_amount = decision.risk_amount
        req.planned_stop_loss = decision.loss_per_lot * decision.volume
        final_margin = await self.broker.calc_margin(req)
        if final_margin is None or not math.isfinite(float(final_margin)) or float(final_margin) <= 0:
            await self.bus.publish("risk.rejected", {"symbol": req.symbol, "side": req.side.value, "reasons": ["margin_unavailable_at_final_volume"]})
            return OrderResult(
                ok=False,
                message="margin_unavailable_at_final_volume",
                status=OrderStatus.FAILED,
                requested_volume=req.volume,
            )
        if decision.estimated_margin is not None and final_margin > decision.estimated_margin * 1.05 + 1e-9:
            await self.bus.publish("risk.rejected", {"symbol": req.symbol, "side": req.side.value, "reasons": [f"margin_grew_after_sizing est={decision.estimated_margin:.2f} final={final_margin:.2f}"]})
            return OrderResult(ok=False, message="margin_exceeds_risk_decision", status=OrderStatus.FAILED, requested_volume=req.volume)
        result = await self.broker.open_position(req)
        event_topic = "trade.opened" if result.status == OrderStatus.FILLED else "trade.reconciliation_required" if result.reconciliation_required else "trade.failed"
        await self.bus.publish(event_topic, {"symbol": req.symbol, "side": req.side.value, "volume": result.volume, "requested_volume": result.requested_volume or req.volume, "filled_volume": result.filled_volume, "status": result.status.value if result.status else "unknown", "reconciliation_required": result.reconciliation_required, "ticket": result.ticket, "price": result.price, "decision": decision.reasons})
        if result.filled_volume > 0:
            self.state.incr_trades(1)
        return result

    async def cycle_symbol(self, symbol: str):
        spec = await self.broker.spec(symbol)
        tick = await self.broker.tick(symbol)
        now_ts = time.time()
        self.state.set_tick(symbol, {"symbol": tick.symbol, "bid": tick.bid, "ask": tick.ask, "time": tick.time, "point": tick.point, "_ts": now_ts})
        await self.bus.publish("tick", {"symbol": tick.symbol, "bid": tick.bid, "ask": tick.ask, "time": tick.time})
        df = None
        try:
            now = time.time()
            cached = self._rates_cache.get(symbol)
            if cached is None or (now - cached[0]) > RATES_REFRESH_INTERVAL:
                df = await self.broker.rates(symbol, count=300)
                self._rates_cache[symbol] = (now, df)
            else:
                df = cached[1]
        except Exception as e:
            log.warning("rates %s: %s", symbol, e)
            cached = self._rates_cache.get(symbol)
            if cached is not None:
                df = cached[1]
        signal = self.strategy.evaluate(symbol, df, tick, spec)
        self.state.update(last_signal={"symbol": signal.symbol, "side": signal.side.value if signal.side else None, "proba": signal.proba, "confidence": signal.confidence, "reason": signal.reason, "spread_points": signal.spread_points, "sl_points": signal.stop_loss_points, "tp_points": signal.take_profit_points})
        await self.bus.publish("signal", {"symbol": signal.symbol, "side": signal.side.value if signal.side else None, "proba": signal.proba, "reason": signal.reason})
        snap = self.state.snapshot()
        if signal.side and snap.get("running") and not snap.get("paused") and not snap.get("kill_switch") and not self.risk.kill_switch:
            sl_pts = signal.stop_loss_points if signal.stop_loss_points is not None else self.s.points_for_symbol(symbol)[0]
            tp_pts = signal.take_profit_points if signal.take_profit_points is not None else self.s.points_for_symbol(symbol)[1]
            req = OrderRequest(symbol=symbol, side=signal.side, volume=spec.volume_min, stop_loss_points=sl_pts, take_profit_points=tp_pts, comment=f"ML{signal.proba:.2f} MSB", magic=self.s.magic_number, entry_price=tick.ask if signal.side.value == "BUY" else tick.bid)
            await self.execute(req)

    async def refresh_state(self):
        try:
            account = await self.broker.account()
            if not account.connected:
                raise RuntimeError("account data unavailable")
            d = account.to_dict()
            conv = CentConverter(account.currency, cent_mode=account.is_cent)
            d["dual"] = {k: conv.dual(getattr(account, k)) for k in ("balance", "equity", "margin_free", "profit")}
            positions = await self.broker.positions()
            rolled_day = self.risk.update_day(account)
            if rolled_day:
                self.state.update(trades_today=0)
            await self._sync_external_trades()
            self.state.update(account=d, connected=True, day_start_equity=self.risk.day_start_equity, peak_equity=self.risk.peak_equity, positions=[{"ticket": p.ticket, "symbol": p.symbol, "side": p.side, "volume": p.volume, "price_open": p.price_open, "sl": p.sl, "tp": p.tp, "profit": p.profit, "magic": p.magic, "time": p.time} for p in positions])
        except Exception as e:
            self.state.update(last_error=str(e), connected=False, account={}, positions=[])
            log.warning("refresh_state: %s", e)

    async def _connect_broker(self) -> bool:
        if isinstance(self.broker, FakeBroker):
            self.state.update(connected=True)
            return True
        while not self._stop:
            try:
                await self.broker.connect()
                self.state.update(connected=True, last_error=None)
                return True
            except Exception as e:
                log.error("MT5 connection failed: %s. Nouvelle tentative dans 10s (aucun basculement silencieux vers un faux broker en mode reel).", e)
                self.state.update(last_error=f"MT5 indisponible: {e}", running=False, connected=False)
                await asyncio.sleep(10)
        return False

    async def run_forever(self):
        for a in self.agents:
            self._tasks.append(asyncio.create_task(a.run()))
        connected = False
        try:
            if isinstance(self.broker, ExnessMT5Bridge):
                connected = await self._connect_broker()
                if not connected:
                    self.state.update(running=False, connected=False)
                    return
            else:
                connected = True
            if connected:
                self.state.update(running=True, last_error=None if isinstance(self.broker, ExnessMT5Bridge) else self.state.snapshot().get("last_error"))
            while not self._stop:
                await self.refresh_state()
                try:
                    await self.broker.ping()
                except Exception:
                    pass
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
        except asyncio.CancelledError:
            raise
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
