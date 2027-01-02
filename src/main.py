import asyncio
import logging
import math
import os
import time

from src.agents.agents import HealthWatchdogAgent, LogRetentionAgent, RiskGuardAgent
from src.brokers.mt5_exness.bridge import BrokerOutcomeUnknownError, ExnessMT5Bridge
from src.brokers.mt5_exness.fake import FakeBroker
from src.brokers.paper import ReproduciblePaperBroker
from src.core.cent import CentConverter
from src.core.models import OrderRequest, OrderResult, OrderStatus
from src.core.scanner import ScanRecorder, classify_risk_reason, classify_strategy_reason, infer_signal_side
from src.core.sl_tp import resolve_sl_tp_points
from src.ml.model import MLModel
from src.risk.manager import RiskManager
from src.strategy.signals import StrategyEngine

log = logging.getLogger(__name__)


# Intervalle minimal (secondes) entre deux rafraîchissements complets de barres
# par symbole dans le cycle de l'orchestrateur. Reduit la contention IPC vers
# MetaTrader 5 (copy_rates_from_pos count=300 x symboles x cycle de 5s) tout en
# conservant la fraicheur des ticks/cours et des garde-fous risque/marge/deals.
RATES_REFRESH_INTERVAL = 60.0
# Le filtre de tendance H1 (optionnel) n'a pas besoin d'un rafraichissement rapide :
# l'EMA50 H1 ne bouge quasiment pas d'une minute a l'autre.
H1_REFRESH_INTERVAL = 300.0
H1_BARS = 200
# Intervalle de rafraichissement de l'historique des deals pour le P&L du jour du bot
# (garde-fou bot scope magic_number). Le flottant des positions du bot est lu a chaque cycle.
BOT_PNL_REFRESH_INTERVAL = 15.0


def _use_fake(settings) -> bool:
    env = os.environ.get("USE_FAKE_BROKER", "").strip().lower()
    if env in {"1", "true", "yes"}:
        return True
    if env in {"0", "false", "no"}:
        return False
    return bool(getattr(settings, "use_fake_broker", False))


def enforce_real_mode_license(settings) -> None:
    """Le mode reel MT5 exige une licence valide (essai 14 jours ou licence achetee).

    La simulation (DRY_RUN=true ou broker factice) reste toujours libre.
    """
    if getattr(settings, "dry_run", True):
        return
    if getattr(settings, "use_paper_broker", False) or _use_fake(settings):
        return
    from src.core.licensing import license_status

    status = license_status()
    if not status.get("valid"):
        raise RuntimeError(
            "Licence MarketSuperBot requise pour le mode reel "
            f"(etat: {status.get('state')}, raison: {status.get('reason')}). "
            "Ouvrez le lanceur MarketSuperBot pour activer votre cle d'essai ou votre licence."
        )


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
        self.strategy = StrategyEngine(settings, self.ml, self.risk)
        log_dir = settings.log_file.rsplit("/", 1)[0] if "/" in settings.log_file else "logs"
        if "\\" in log_dir:
            log_dir = log_dir.rsplit("\\", 1)[0]
        self.agents = [HealthWatchdogAgent(state, bus), RiskGuardAgent(self.risk, state, bus), LogRetentionAgent(log_dir, settings.log_retention_days)]
        self._tasks: list[asyncio.Task] = []
        self._stop = False
        self._rates_cache: dict[str, tuple[float, object | None]] = {}
        self._h1_cache: dict[str, tuple[float, object | None]] = {}
        self._last_entry_bar: dict[str, str] = {}
        self._entry_block_until: dict[str, float] = {}
        self._cooldown_until: dict[str, float] = {}
        self._cooldown_logged: dict[str, float] = {}
        self._cooldown_last_sync: float = 0.0
        # Deals perdants deja consommes (identite stable) : un meme deal ne re-arme jamais son cooldown.
        self._cooldown_deals_seen: set = set()
        # Horloge serveur la plus recente observee : (heure_serveur, heure_locale_correspondante).
        self._server_clock_anchor: tuple[float, float] | None = None
        # Cache du realise bot : (epoch_debut_journee, ts_rafraichissement, pnl_realise, pertes_consecutives, cutoff_compteur)
        self._bot_pnl_cache: tuple[float, float, float, int, float] | None = None
        self.scanner = ScanRecorder()

    def _consume_kill_auto_clear(self) -> str | None:
        """Consomme l'expiration auto du kill-switch (rollover UTC) et resynchronise l'etat.

        Retourne la raison liberee (max_daily_loss / max_drawdown) ou None si rien a faire.
        """
        if not getattr(self.risk, "kill_auto_cleared", False):
            return None
        cleared_reason = getattr(self.risk, "kill_auto_cleared_reason", None) or "auto"
        self.risk.kill_auto_cleared = False
        self.risk.kill_auto_cleared_reason = None
        # Kill-switch auto (perte journaliere / drawdown) expire avec la journee UTC :
        # les ancres viennent d'etre reinitialisees, on relance les entrees.
        self.state.update(kill_switch=False, paused=False, running=True)
        log.warning(
            "Kill-switch auto-cleared au changement de jour UTC (raison=%s): reprise des entrees (ancres reinitialisees a l'equity courante)",
            cleared_reason,
        )
        return cleared_reason

    def sync_kill_from_state(self) -> None:
        if self._consume_kill_auto_clear() is not None:
            return
        snap = self.state.snapshot()
        if snap.get("kill_switch") and not self.risk.kill_switch:
            self.risk.activate_kill()
        # Ne jamais desactiver automatiquement le kill-switch depuis l'etat :
        # seule une action explicite (dialogue de reinitialisation / API) ou
        # l'expiration auto au changement de jour UTC peut le lever.

    def _scan_recorder(self) -> ScanRecorder:
        """Recorder attache paresseusement (tests/orchestrateurs construits via __new__)."""
        scanner = getattr(self, "scanner", None)
        if scanner is None:
            scanner = ScanRecorder()
            self.scanner = scanner
        return scanner

    def _record_scan(
        self,
        symbol: str,
        signal,
        *,
        status: str,
        reason_code: str,
        detail: str = "",
        side: str | None = None,
        ticket: int | None = None,
        volume: float | None = None,
        price: float | None = None,
        ts: float | None = None,
    ) -> None:
        """Journalise une decision de scan sans jamais perturber le cycle de trading."""
        try:
            scanner = self._scan_recorder()
            reason = getattr(signal, "reason", "") or ""
            raw_side = getattr(getattr(signal, "side", None), "value", None)
            evaluated_side = infer_signal_side(side or raw_side, reason)
            proba = float(getattr(signal, "proba", 0.5) if getattr(signal, "proba", None) is not None else 0.5)
            overlay = bool(getattr(self.s, "signal_ml_overlay", False)) and getattr(self, "ml", None) is not None
            direction_proba = None
            if overlay and evaluated_side == "BUY":
                direction_proba = proba
            elif overlay and evaluated_side == "SELL":
                direction_proba = 1.0 - proba
            threshold = float(getattr(self.s, "ml_threshold", 0.62) or 0.62)
            spread_points = int(getattr(signal, "spread_points", 0) or 0)
            confidence = float(getattr(signal, "confidence", 0.0) or 0.0)
            scan_detail = detail or reason
            scanner.record(
                symbol=symbol,
                status=status,
                reason_code=reason_code,
                side=evaluated_side,
                detail=scan_detail,
                confidence=confidence,
                proba=proba,
                direction_proba=direction_proba,
                threshold=threshold,
                spread_points=spread_points,
                ticket=ticket,
                volume=volume,
                price=price,
                ts=ts,
            )
            self._log_decision(
                symbol,
                status=status,
                reason_code=reason_code,
                side=evaluated_side,
                detail=scan_detail,
                spread_points=spread_points,
                confidence=confidence,
                ts=ts,
            )
        except Exception as e:  # pragma: no cover - le scanner ne doit jamais casser le trading
            log.debug("scan record failed %s: %s", symbol, e)

    def _decision_bar_bucket(self, now_ts: float) -> int:
        """Numero de bougie (timeframe courante) a laquelle appartient cet instant."""
        step = self._timeframe_seconds(getattr(self.s, "timeframe", "M5"))
        return int(float(now_ts) // max(1, step))

    def _log_decision(
        self,
        symbol: str,
        *,
        status: str,
        reason_code: str,
        side: str | None,
        detail: str,
        spread_points: int,
        confidence: float,
        ts: float | None = None,
    ) -> None:
        """Ecrit dans bot.log une ligne de decision par symbole et par bougie.

        Le cycle reevalue la meme bougie M5 toutes les ~5 s : sans deduplication le
        journal serait noye. Une nouvelle ligne n'est emise que si la bougie (bucket
        de la timeframe) ou le verdict (status/reason_code/side) change pour le symbole.
        Le journal ne doit jamais perturber le cycle de trading.
        """
        try:
            now_ts = float(ts) if ts is not None else time.time()
            key = (self._decision_bar_bucket(now_ts), str(status), str(reason_code), side or None)
            state = getattr(self, "_decision_log_state", None)
            if state is None:
                state = {}
                self._decision_log_state = state
            if state.get(symbol) == key:
                return
            state[symbol] = key
            clean_detail = " ".join(str(detail or "").split())[:400]
            log.info(
                "decision %s status=%s reason=%s side=%s spread=%dpts conf=%.2f detail=%s",
                symbol,
                status,
                reason_code,
                side or "-",
                int(spread_points or 0),
                float(confidence or 0.0),
                clean_detail,
            )
        except Exception as e:  # pragma: no cover - le journal ne doit jamais casser le trading
            log.debug("decision log failed %s: %s", symbol, e)

    @staticmethod
    def _timeframe_seconds(timeframe: str) -> int:
        tf = str(timeframe or "M5").strip().upper()
        if tf.startswith("M") and tf[1:].isdigit():
            return max(60, int(tf[1:]) * 60)
        if tf.startswith("H") and tf[1:].isdigit():
            return max(60, int(tf[1:]) * 3600)
        if tf.startswith("D") and tf[1:].isdigit():
            return max(60, int(tf[1:]) * 86400)
        return 300

    @staticmethod
    def _epoch_of(value) -> int | None:
        try:
            return int(float(value))
        except (TypeError, ValueError):
            pass
        try:
            return int(value.timestamp())
        except Exception:
            return None

    def _bar_key(self, symbol: str, df, now_ts: float) -> str:
        """Identifie la bougie evaluee (derniere bougie cloturee si evaluation en cloture)."""
        try:
            if df is not None and not df.empty and "time" in df.columns:
                times = df["time"]
                closed_only = bool(getattr(self.s, "signal_closed_bar_only", True))
                index = -2 if (closed_only and len(df) > 1) else -1
                epoch = self._epoch_of(times.iloc[index])
                if epoch is not None:
                    return f"{symbol}:{epoch}"
        except Exception:
            pass
        step = self._timeframe_seconds(getattr(self.s, "timeframe", "M5"))
        return f"{symbol}:{int(now_ts // step)}"

    @staticmethod
    def _deal_attr(deal, name: str, default=None):
        if isinstance(deal, dict):
            return deal.get(name, default)
        return getattr(deal, name, default)

    @staticmethod
    def _cooldown_deal_key(deal) -> tuple:
        """Identite stable d'un deal (ticket MT5, sinon combinaison symbol/time/order/profit)."""
        ticket = BotOrchestrator._deal_attr(deal, "ticket", None)
        if ticket is not None:
            try:
                tid = int(ticket)
                if tid > 0:
                    return ("ticket", tid)
            except (TypeError, ValueError):
                pass
        raw = tuple(
            str(BotOrchestrator._deal_attr(deal, name, "") or "")
            for name in ("symbol", "time", "order", "profit", "volume")
        )
        return ("deal",) + raw

    def _server_reference(self, now_ts: float, server_now: float | None = None) -> float:
        """Heure serveur de reference pour les cooldowns, jamais un tick fige.

        Le tick d'un symbole dont le marche est ferme (Forex, metaux le week-end / jour ferie)
        reste fige a sa derniere cotation. L'utiliser comme reference pour TOUS les deals
        decalait un deal plus recent (crypto 24/7) loin dans le futur (plusieurs heures de
        cooldown) et, re-evalue a chaque rafraichissement, re-armait le blocage sans fin.
        On retient l'horloge serveur la plus recente observee (ancre monotone) avancee du
        temps local ecoule, sans jamais redescendre sous elle.
        """
        reference = float(server_now) if server_now and server_now > 0 else 0.0
        anchor = getattr(self, "_server_clock_anchor", None)
        if anchor is not None:
            anchor_server = float(anchor[0] or 0.0)
            anchor_local = float(anchor[1] or 0.0)
            if anchor_server > 0 and anchor_local > 0:
                estimated = anchor_server + max(0.0, now_ts - anchor_local)
                if estimated > reference:
                    reference = estimated
        return reference if reference > 0 else now_ts

    @staticmethod
    def _is_closing_deal(entry) -> bool:
        """Deal de cloture (OUT/INOUT/OUT_BY ou code MT5 1/2/3)."""
        if isinstance(entry, str):
            return entry.strip().upper() in {"OUT", "INOUT", "OUT_BY", "1", "2", "3"}
        try:
            return int(entry) in {1, 2, 3}
        except (TypeError, ValueError):
            return False

    def _bot_realized_since(self, deals, epoch_start: float, magic: int, consec_since: float | None = None) -> tuple[float, int]:
        """P&L realise des clotures du bot depuis epoch_start et compteur de SL consecutifs.

        Scope strict magic_number : les deals manuels (magic 0) ou d'un autre EA sont ignores.
        Le P&L net d'une cloture = profit + commission + swap.
        Compteur "deductible" : chaque cloture perdante (net < 0) ajoute 1, chaque cloture
        gagnante (net > 0) en deduit 1 (plancher 0) ; une cloture nulle (net = 0) ne change rien.
        Le trading reste permis tant que le compteur est sous le seuil
        (risk_bot_max_consecutive_losses) ; au seuil, les nouvelles entrees sont gelees.
        `consec_since` (optionnel) : horodatage de reset explicite du compteur (reset du
        kill-switch / des ancres) ; seules les clotures posterieures y sont comptees.
        """
        realized = 0.0
        closing: list[tuple[float, float]] = []
        for deal in deals or []:
            try:
                deal_magic = int(self._deal_attr(deal, "magic", 0) or 0)
            except (TypeError, ValueError):
                continue
            if magic and deal_magic != magic:
                continue
            if not self._is_closing_deal(self._deal_attr(deal, "entry", 0)):
                continue
            try:
                deal_time = float(self._deal_attr(deal, "time", 0.0) or 0.0)
                profit = float(self._deal_attr(deal, "profit", 0.0) or 0.0)
                commission = float(self._deal_attr(deal, "commission", 0.0) or 0.0)
                swap = float(self._deal_attr(deal, "swap", 0.0) or 0.0)
            except (TypeError, ValueError):
                continue
            if deal_time <= 0 or deal_time < epoch_start:
                continue
            net = profit + commission + swap
            if not math.isfinite(net):
                continue
            realized += net
            closing.append((deal_time, net))
        closing.sort(key=lambda item: item[0])
        # Compteur deductible, dans l'ordre chronologique : SL +1, gain -1 (plancher 0),
        # cloture nulle neutre. Le trading est permis tant que le compteur reste sous le seuil.
        try:
            cutoff = max(float(epoch_start or 0.0), float(consec_since or 0.0))
        except (TypeError, ValueError):
            cutoff = float(epoch_start or 0.0)
        consecutive = 0
        for ts, net in closing:
            if ts < cutoff:
                continue
            if net < 0:
                consecutive += 1
            elif net > 0 and consecutive > 0:
                consecutive -= 1
        return realized, consecutive

    async def _refresh_bot_pnl(self, positions, now_ts: float | None = None) -> tuple[float, int] | None:
        """P&L du jour du bot : realise depuis 00:00 UTC (historique) + flottant de ses positions.

        Retourne (pnl, pertes_consecutives) ou None si l'historique n'est pas exploitable
        (broker sans history_deals). Ne leve jamais : le cycle de trading n'est pas impacte.
        """
        risk = getattr(self, "risk", None)
        if risk is None:
            return None
        history = getattr(self.broker, "history_deals", None)
        if history is None:
            return None
        day_epoch = risk.day_epoch_start() if hasattr(risk, "day_epoch_start") else 0.0
        if not day_epoch:
            return None
        # Reset explicite du compteur de SL consecutifs (reset du kill-switch / des ancres) :
        # seules les clotures posterieures a cet horodatage sont comptees.
        try:
            reset_ts = float(getattr(risk, "bot_consec_reset_ts", 0.0) or 0.0)
        except (TypeError, ValueError):
            reset_ts = 0.0
        cutoff = max(day_epoch, reset_ts) if math.isfinite(reset_ts) else day_epoch
        now = float(now_ts) if now_ts is not None else time.time()
        magic = int(getattr(getattr(self, "s", None), "magic_number", 0) or 0)
        cache = getattr(self, "_bot_pnl_cache", None)
        stale = (
            cache is None
            or cache[0] != day_epoch
            or len(cache) < 5
            or cache[4] != cutoff
            or (now - cache[1]) >= BOT_PNL_REFRESH_INTERVAL
        )
        if stale:
            try:
                deals = await history(days=1)
            except Exception as e:
                log.debug("bot pnl history unavailable: %s", e)
                if cache is not None and cache[0] == day_epoch:
                    # Conserve le dernier realise connu ; nouvel essai au prochain intervalle.
                    cache = (day_epoch, now, cache[2], cache[3], cutoff)
                    self._bot_pnl_cache = cache
                else:
                    return None
            else:
                realized, consecutive = self._bot_realized_since(deals, day_epoch, magic, consec_since=cutoff)
                cache = (day_epoch, now, realized, consecutive, cutoff)
                self._bot_pnl_cache = cache
        floating = 0.0
        for p in positions or []:
            try:
                if int(getattr(p, "magic", 0) or 0) == magic:
                    value = float(getattr(p, "profit", 0) or 0)
                    if math.isfinite(value):
                        floating += value
            except (TypeError, ValueError):
                continue
        return cache[2] + floating, cache[3]

    async def _refresh_loss_cooldowns(self, now_ts: float, server_now: float | None = None) -> None:
        """Place un symbole en cooldown apres une cloture perdante du bot (inspire StoplossGuard)."""
        minutes = int(getattr(self.s, "loss_cooldown_minutes", 0) or 0)
        if minutes <= 0:
            return
        last_sync = float(getattr(self, "_cooldown_last_sync", 0.0) or 0.0)
        if last_sync and (now_ts - last_sync) < 60.0:
            return
        self._cooldown_last_sync = now_ts
        history = getattr(self.broker, "history_deals", None)
        if history is None:
            return
        try:
            deals = await history(days=1)
        except Exception as e:
            log.debug("loss cooldown history unavailable: %s", e)
            return
        if not deals:
            return
        cooldown = getattr(self, "_cooldown_until", None)
        if cooldown is None:
            cooldown = {}
            self._cooldown_until = cooldown
        magic = int(getattr(self.s, "magic_number", 0) or 0)
        window = minutes * 60.0
        reference = self._server_reference(now_ts, server_now)
        seen = getattr(self, "_cooldown_deals_seen", None)
        if seen is None:
            seen = set()
            self._cooldown_deals_seen = seen
        for deal in deals:
            if not self._is_closing_deal(self._deal_attr(deal, "entry", 0)):
                continue
            try:
                deal_magic = int(self._deal_attr(deal, "magic", 0) or 0)
                profit = float(self._deal_attr(deal, "profit", 0.0) or 0.0)
                deal_time = float(self._deal_attr(deal, "time", 0.0) or 0.0)
            except (TypeError, ValueError):
                continue
            if magic and deal_magic != magic:
                continue
            if profit >= 0 or deal_time <= 0:
                continue
            until_ref = deal_time + window
            if until_ref <= reference:
                continue
            deal_symbol = str(self._deal_attr(deal, "symbol", "") or "")
            key = RiskManager._symbol_key(deal_symbol)
            if not key:
                continue
            deal_key = self._cooldown_deal_key(deal)
            if deal_key in seen:
                continue
            # Delai borne a la fenetre : un deal ne peut jamais bloquer plus longtemps que
            # LOSS_COOLDOWN_MINUTES, meme si la reference serveur est en retard sur le deal.
            remaining = min(window, max(0.0, until_ref - reference))
            seen.add(deal_key)
            until_local = now_ts + remaining
            if until_local > cooldown.get(key, 0.0):
                cooldown[key] = until_local
                log.info("loss cooldown %s: entree bloquee encore %.1f min (deal perdant %.2f)", key, remaining / 60.0, profit)
        expired = [k for k, v in cooldown.items() if v <= now_ts]
        for k in expired:
            cooldown.pop(k, None)

    def _block_entries(self, symbol: str, now_ts: float, reason: str) -> None:
        minutes = int(getattr(self.s, "reconcile_block_minutes", 0) or 0)
        if minutes <= 0:
            return
        blocks = getattr(self, "_entry_block_until", None)
        if blocks is None:
            blocks = {}
            self._entry_block_until = blocks
        blocks[RiskManager._symbol_key(symbol)] = now_ts + minutes * 60.0
        log.warning("entree %s suspendue %d min (%s)", symbol, minutes, reason)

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

    async def _h1_rates(self, symbol: str):
        """Bougies H1 pour le filtre de tendance optionnel (cache 5 min, fail-closed)."""
        now = time.time()
        cached = self._h1_cache.get(symbol)
        if cached is not None and (now - cached[0]) <= H1_REFRESH_INTERVAL:
            return cached[1]
        try:
            h1 = await self.broker.rates(symbol, timeframe="H1", count=H1_BARS)
        except Exception as e:
            # Flux H1 indisponible : on garde le dernier echantillon connu ; sans
            # echantillon, le moteur rejette explicitement (h1_unavailable) plutot
            # que de trader sans le filtre demande par la configuration.
            log.warning("rates H1 %s: %s", symbol, e)
            return cached[1] if cached is not None else None
        self._h1_cache[symbol] = (now, h1)
        return h1

    async def cycle_symbol(self, symbol: str):
        spec = await self.broker.spec(symbol)
        tick = await self.broker.tick(symbol)
        now_ts = time.time()
        tick_clock = float(getattr(tick, "time", 0) or 0)
        if tick_clock > 0:
            anchor = getattr(self, "_server_clock_anchor", None)
            if anchor is None or tick_clock > float(anchor[0] or 0.0):
                self._server_clock_anchor = (tick_clock, now_ts)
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
        if getattr(self.s, "signal_h1_trend_filter", False):
            # Le filtre H1 est optionnel : on ne charge les bougies H1 que s'il est actif,
            # et l'appel garde sa signature d'origine dans le cas par defaut.
            signal = self.strategy.evaluate(symbol, df, tick, spec, h1_df=await self._h1_rates(symbol))
        else:
            signal = self.strategy.evaluate(symbol, df, tick, spec)
        self.state.update(last_signal={"symbol": signal.symbol, "side": signal.side.value if signal.side else None, "proba": signal.proba, "confidence": signal.confidence, "reason": signal.reason, "spread_points": signal.spread_points, "sl_points": signal.stop_loss_points, "tp_points": signal.take_profit_points})
        await self.bus.publish("signal", {"symbol": signal.symbol, "side": signal.side.value if signal.side else None, "proba": signal.proba, "reason": signal.reason})
        snap = self.state.snapshot()
        if not signal.side:
            self._record_scan(
                symbol,
                signal,
                status="rejected",
                reason_code=classify_strategy_reason(signal.reason),
                detail=signal.reason,
                ts=now_ts,
            )
            return
        if snap.get("kill_switch") or self.risk.kill_switch:
            self._record_scan(
                symbol,
                signal,
                status="blocked",
                reason_code="kill_switch_active",
                detail=f"signal {signal.side.value} retenu : kill-switch actif",
                ts=now_ts,
            )
            return
        if not snap.get("running"):
            self._record_scan(
                symbol,
                signal,
                status="blocked",
                reason_code="bot_not_running",
                detail=f"signal {signal.side.value} retenu : bot arrete",
                ts=now_ts,
            )
            return
        if snap.get("paused"):
            self._record_scan(
                symbol,
                signal,
                status="blocked",
                reason_code="bot_paused",
                detail=f"signal {signal.side.value} retenu : bot en pause",
                ts=now_ts,
            )
            return
        if signal.side:
            tick_server_time = float(getattr(tick, "time", 0) or 0)
            await self._refresh_loss_cooldowns(now_ts, tick_server_time if tick_server_time > 0 else None)
            sym_key = RiskManager._symbol_key(symbol)
            cooldown_until = float((getattr(self, "_cooldown_until", None) or {}).get(sym_key, 0.0) or 0.0)
            logged_cooldowns = getattr(self, "_cooldown_logged", None)
            if cooldown_until > now_ts:
                if logged_cooldowns is None:
                    logged_cooldowns = {}
                    self._cooldown_logged = logged_cooldowns
                if logged_cooldowns.get(sym_key) != cooldown_until:
                    log.info("entree %s bloquee: cooldown apres perte (%.0fs restants)", symbol, cooldown_until - now_ts)
                    logged_cooldowns[sym_key] = cooldown_until
                self._record_scan(
                    symbol,
                    signal,
                    status="blocked",
                    reason_code="loss_cooldown",
                    detail=f"cooldown apres perte : {cooldown_until - now_ts:.0f}s restants",
                    ts=now_ts,
                )
                return
            if logged_cooldowns and sym_key in logged_cooldowns:
                logged_cooldowns.pop(sym_key, None)
            block_until = float((getattr(self, "_entry_block_until", None) or {}).get(sym_key, 0.0) or 0.0)
            if block_until > now_ts:
                log.info("entree %s bloquee: reconciliation en attente (%.0fs restants)", symbol, block_until - now_ts)
                self._record_scan(
                    symbol,
                    signal,
                    status="blocked",
                    reason_code="reconciliation_pending",
                    detail=f"reconciliation en attente : {block_until - now_ts:.0f}s restants",
                    ts=now_ts,
                )
                return
            bar_key = self._bar_key(symbol, df, now_ts)
            last_entry = getattr(self, "_last_entry_bar", None) or {}
            if bool(getattr(self.s, "one_entry_per_symbol_per_bar", True)) and last_entry.get(symbol) == bar_key:
                self._record_scan(
                    symbol,
                    signal,
                    status="blocked",
                    reason_code="one_entry_per_bar",
                    detail=f"une entree deja prise sur cette bougie ({bar_key})",
                    ts=now_ts,
                )
                return
            sl_pts, tp_pts = resolve_sl_tp_points(
                symbol,
                signal.stop_loss_points,
                signal.take_profit_points,
                getattr(self.s, "sl_tp_profile", None),
                settings=self.s,
            )
            req = OrderRequest(symbol=symbol, side=signal.side, volume=spec.volume_min, stop_loss_points=sl_pts, take_profit_points=tp_pts, comment=f"ML{signal.proba:.2f} MSB", magic=self.s.magic_number, entry_price=tick.ask if signal.side.value == "BUY" else tick.bid)
            try:
                result = await self.execute(req)
            except BrokerOutcomeUnknownError as e:
                self._record_scan(
                    symbol,
                    signal,
                    status="failed",
                    reason_code="broker_outcome_unknown",
                    detail=str(e) or "issue broker inconnue",
                    ts=now_ts,
                )
                self._block_entries(symbol, now_ts, "issue broker inconnue")
                await self.bus.publish("error", {"symbol": symbol, "error": str(e)})
                return
            except Exception as e:
                self._record_scan(
                    symbol,
                    signal,
                    status="failed",
                    reason_code="execution_error",
                    detail=f"{type(e).__name__}: {e}",
                    ts=now_ts,
                )
                raise
            if result is None:
                self._record_scan(
                    symbol,
                    signal,
                    status="failed",
                    reason_code="no_result",
                    detail="aucun resultat d'execution retourne",
                    ts=now_ts,
                )
                return
            filled = float(getattr(result, "filled_volume", 0) or 0)
            ticket = getattr(result, "ticket", None)
            if filled > 0 or (getattr(result, "ok", False) and ticket):
                vol = filled or float(getattr(result, "volume", 0) or getattr(req, "volume", 0) or 0) or None
                price = float(getattr(result, "price", 0) or 0) or None
                self._record_scan(
                    symbol,
                    signal,
                    status="executed",
                    reason_code="order_filled",
                    detail=f"ordre execute ticket={ticket} volume={vol} prix={price} | signal: {signal.reason}",
                    ticket=int(ticket) if ticket else None,
                    volume=vol,
                    price=price,
                    ts=now_ts,
                )
            elif getattr(result, "reconciliation_required", False):
                self._record_scan(
                    symbol,
                    signal,
                    status="failed",
                    reason_code="reconciliation_required",
                    detail=str(getattr(result, "message", "") or "reconciliation requise"),
                    ts=now_ts,
                )
            else:
                message = str(getattr(result, "message", "") or "rejet broker")
                self._record_scan(
                    symbol,
                    signal,
                    status="rejected",
                    reason_code=classify_risk_reason(message),
                    detail=message,
                    ts=now_ts,
                )
            if getattr(result, "reconciliation_required", False):
                self._block_entries(symbol, now_ts, "reconciliation requise")
            if getattr(result, "filled_volume", 0) > 0 or getattr(result, "ticket", None):
                entries = getattr(self, "_last_entry_bar", None)
                if entries is None:
                    entries = {}
                    self._last_entry_bar = entries
                entries[symbol] = bar_key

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
            cleared_reason = self._consume_kill_auto_clear()
            if cleared_reason is not None:
                try:
                    await self.bus.publish("risk.kill_cleared", {"reason": cleared_reason, "auto": True})
                except Exception:
                    pass
            await self._sync_external_trades()
            # Garde-fou bot : P&L du jour scope magic_number (realise + flottant, hors manuel).
            try:
                bot_pnl = await self._refresh_bot_pnl(positions)
            except Exception as e:  # pragma: no cover - ne doit jamais casser refresh_state
                bot_pnl = None
                log.debug("bot pnl refresh failed: %s", e)
            if bot_pnl is not None:
                try:
                    self.risk.update_bot_day(bot_pnl[0], bot_pnl[1])
                except Exception as e:  # pragma: no cover
                    log.debug("bot pnl update failed: %s", e)
            self.state.update(account=d, connected=True, last_error=None, day_start_equity=self.risk.day_start_equity, peak_equity=self.risk.peak_equity, positions=[{"ticket": p.ticket, "symbol": p.symbol, "side": p.side, "volume": p.volume, "price_open": p.price_open, "sl": p.sl, "tp": p.tp, "profit": p.profit, "magic": p.magic, "time": p.time} for p in positions])
        except Exception as e:
            # On conserve le dernier compte/portefeuille connus et on marque seulement la
            # connexion comme perdue : ecraser par des zeros affichait un solde a 0 et un
            # portefeuille vide lors d'une erreur broker transitoire.
            self.state.update(last_error=str(e), connected=False)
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
                if getattr(self.risk, "kill_switch", False):
                    # Kill-switch restaure depuis l'etat persiste : le bot reste en pause
                    # jusqu'a un Start explicite (positions ouvertes intactes).
                    self.state.update(kill_switch=True, running=False, paused=True, last_error=None)
                    log.warning("Kill-switch actif au demarrage: bot maintenu en pause (aucune entree, positions intactes)")
                else:
                    self.state.update(running=True, last_error=None if isinstance(self.broker, ExnessMT5Bridge) else self.state.snapshot().get("last_error"))
            while not self._stop:
                await self.refresh_state()
                if getattr(self.risk, "kill_switch", False) and not self.state.snapshot().get("kill_switch"):
                    self.state.update(kill_switch=True, running=False, paused=True)
                try:
                    await self.broker.ping()
                except Exception:
                    pass
                snap = self.state.snapshot()
                if snap.get("running") and not snap.get("paused") and not getattr(self.risk, "kill_switch", False):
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
    enforce_real_mode_license(s)
    orch = BotOrchestrator(s, AppState(dry_run=s.dry_run), EventBus())
    await orch.run_forever()


if __name__ == "__main__":
    asyncio.run(amain())
