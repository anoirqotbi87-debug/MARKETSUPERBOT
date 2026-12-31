import hashlib
import json
import logging
import math
import time
from datetime import date, datetime, timezone
from pathlib import Path

from src.brokers.mt5_exness.normalize import estimate_pnl_at_price, normalize_volume, validate_levels
from src.core.asset_class import classify_symbol
from src.core.cent import CentConverter
from src.core.models import AccountState, OrderRequest, RiskDecision, TradeMode
from src.core.sl_tp import resolve_sl_tp_points, validate_sl_tp_points

log = logging.getLogger(__name__)


class RiskManager:
    KILL_REASON_MANUAL = "manual"
    KILL_REASON_DAILY_LOSS = "max_daily_loss"
    KILL_REASON_DRAWDOWN = "max_drawdown"
    # Garde-fou bot (magic_number) : perte journaliere / drawdown / pertes consecutives.
    KILL_REASON_BOT_DAILY_LOSS = "bot_daily_loss"
    KILL_REASON_BOT_DRAWDOWN = "bot_drawdown"
    KILL_REASON_BOT_CONSECUTIVE_LOSSES = "bot_consecutive_losses"
    # Garde-fou catastrophique compte : permanent (jamais de rearmement auto).
    KILL_REASON_ACCOUNT_MARGIN_LEVEL = "account_margin_level"
    KILL_REASON_ACCOUNT_EQUITY_LOW = "account_equity_low"
    KILL_REASONS = {
        KILL_REASON_MANUAL,
        KILL_REASON_DAILY_LOSS,
        KILL_REASON_DRAWDOWN,
        KILL_REASON_BOT_DAILY_LOSS,
        KILL_REASON_BOT_DRAWDOWN,
        KILL_REASON_BOT_CONSECUTIVE_LOSSES,
        KILL_REASON_ACCOUNT_MARGIN_LEVEL,
        KILL_REASON_ACCOUNT_EQUITY_LOW,
    }
    # Raisons "auto" (RiskGuard) : le kill-switch est un arret de la journee UTC et
    # expire au changement de jour (ancres reinitialisees). Un kill manuel ou un
    # garde-fou catastrophique compte reste permanent jusqu'a action explicite.
    AUTO_KILL_REASONS = {
        KILL_REASON_DAILY_LOSS,
        KILL_REASON_DRAWDOWN,
        KILL_REASON_BOT_DAILY_LOSS,
        KILL_REASON_BOT_DRAWDOWN,
        KILL_REASON_BOT_CONSECUTIVE_LOSSES,
    }

    def __init__(self, settings, state_path: str | None = None):
        self.s = settings
        self.kill_switch = False
        self.kill_reason: str | None = None
        self.kill_auto_cleared = False
        self.kill_auto_cleared_reason: str | None = None
        self.day_start_equity: float | None = None
        self.peak_equity: float | None = None
        # Metriques du garde-fou bot (remplies par l'orchestrateur via update_bot_day).
        self.bot_pnl_today: float | None = None
        self.bot_peak_pnl: float = 0.0
        self.bot_consecutive_losses: int = 0
        # Gel des nouvelles entrees quand le compteur de SL consecutifs atteint son seuil
        # (sans kill-switch) : etat ephemere pilote par RiskGuardAgent.
        self.bot_loss_gate: bool = False
        # Horodatage UTC (epoch) de la derniere reinitialisation explicite du compteur de
        # SL consecutifs (reset du kill-switch / des ancres) : seules les clotures du bot
        # posterieures sont comptees, pour que le compteur ne soit pas recalcule depuis
        # l'historique de la journee. Persiste (cle additive bot_consec_reset_ts).
        self.bot_consec_reset_ts: float = 0.0
        self._anchor_date = None
        self.external_trades_today = 0
        self._state_path = Path(state_path) if state_path else None
        self._state_error = False
        self._restore_attempted = False
        self._last_account: AccountState | None = None
        self._last_saved_payload: dict | None = None
        self._saved_state = self._load_state() if self._state_path else None
        if self._saved_state and self._saved_state.get("kill_switch"):
            # Restauration immediate (fail-closed) : le kill-switch persiste ne doit jamais
            # etre oublie entre deux demarrages, meme avant le premier update_day.
            self.kill_switch = True
            self.kill_reason = self._saved_state.get("kill_reason") or self.KILL_REASON_MANUAL
            log.warning("KILL SWITCH restored from persisted risk state")

    @staticmethod
    def _symbol_key(symbol: str) -> str:
        """Normalise un symbole (suffixe broker c/m retire) pour comparer les positions."""
        cleaned = "".join(ch for ch in str(symbol or "").upper() if ch.isalnum())
        if len(cleaned) >= 4 and cleaned[-1] in {"C", "M"}:
            cleaned = cleaned[:-1]
        return cleaned

    @staticmethod
    def _account_key(account: AccountState) -> str:
        currency = str(getattr(account, "currency", "") or "").strip().upper() or "USD"
        mode = getattr(account.trade_mode, "value", account.trade_mode)
        if account.login is not None:
            identity = f"login:{account.login}|currency:{currency}|mode:{mode}|cent:{account.is_cent}"
        else:
            identity = f"server:{account.server}|currency:{currency}|mode:{mode}|cent:{account.is_cent}"
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    def _load_state(self):
        try:
            if not self._state_path.exists():
                return None
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError("invalid risk state envelope")
            anchor_date = date.fromisoformat(data["date"])
            day_start = float(data["day_start_equity"])
            peak = float(data["peak_equity"])
            account_key = data["account"]
            if not isinstance(account_key, str) or len(account_key) != 64 or any(c not in "0123456789abcdef" for c in account_key):
                raise ValueError("invalid risk state account")
            if not all(math.isfinite(value) and value > 0 for value in (day_start, peak)) or peak < day_start:
                raise ValueError("invalid risk state equity")
            kill_switch = data.get("kill_switch", False)
            if not isinstance(kill_switch, bool):
                raise ValueError("invalid risk state kill_switch")
            kill_reason = data.get("kill_reason")
            if kill_switch:
                if kill_reason is None:
                    # Etats herites (sans raison) : kill manuel = permanent (fail-closed).
                    kill_reason = self.KILL_REASON_MANUAL
                elif not isinstance(kill_reason, str) or kill_reason not in self.KILL_REASONS:
                    raise ValueError("invalid risk state kill_reason")
            else:
                kill_reason = None
            # Cle additive optionnelle (le format reste version 1 : compatibilite ascendante).
            bot_peak_pnl = data.get("bot_peak_pnl", 0.0)
            if isinstance(bot_peak_pnl, bool):
                raise ValueError("invalid risk state bot_peak_pnl")
            try:
                bot_peak_pnl = float(bot_peak_pnl)
            except (TypeError, ValueError) as exc:
                raise ValueError("invalid risk state bot_peak_pnl") from exc
            if not math.isfinite(bot_peak_pnl):
                raise ValueError("invalid risk state bot_peak_pnl")
            bot_consec_reset_ts = data.get("bot_consec_reset_ts", 0.0)
            if isinstance(bot_consec_reset_ts, bool):
                raise ValueError("invalid risk state bot_consec_reset_ts")
            try:
                bot_consec_reset_ts = float(bot_consec_reset_ts)
            except (TypeError, ValueError) as exc:
                raise ValueError("invalid risk state bot_consec_reset_ts") from exc
            if not math.isfinite(bot_consec_reset_ts) or bot_consec_reset_ts < 0:
                raise ValueError("invalid risk state bot_consec_reset_ts")
            return {"account": account_key, "date": anchor_date, "day_start_equity": day_start, "peak_equity": peak, "kill_switch": kill_switch, "kill_reason": kill_reason, "bot_peak_pnl": bot_peak_pnl, "bot_consec_reset_ts": bot_consec_reset_ts}
        except (OSError, KeyError, TypeError, ValueError) as exc:
            self._state_error = True
            log.warning("Risk state invalid: %s", exc)
            return None

    def _restore_state(self, account: AccountState) -> None:
        if not self._saved_state or self._saved_state["account"] != self._account_key(account):
            return
        if self._saved_state["date"] > datetime.now(timezone.utc).date():
            self._state_error = True
            log.warning("Risk state date is in the future")
            return
        self._anchor_date = self._saved_state["date"]
        self.day_start_equity = self._saved_state["day_start_equity"]
        self.peak_equity = self._saved_state["peak_equity"]
        try:
            restored_peak_pnl = float(self._saved_state.get("bot_peak_pnl", 0.0) or 0.0)
        except (TypeError, ValueError):
            restored_peak_pnl = 0.0
        if math.isfinite(restored_peak_pnl) and restored_peak_pnl > 0:
            self.bot_peak_pnl = restored_peak_pnl
        try:
            restored_reset_ts = float(self._saved_state.get("bot_consec_reset_ts", 0.0) or 0.0)
        except (TypeError, ValueError):
            restored_reset_ts = 0.0
        if math.isfinite(restored_reset_ts) and restored_reset_ts > 0:
            self.bot_consec_reset_ts = restored_reset_ts
        if self._saved_state.get("kill_switch"):
            self.kill_switch = True
            self.kill_reason = self._saved_state.get("kill_reason") or self.KILL_REASON_MANUAL

    def _save_state(self, account: AccountState) -> None:
        if self._state_path is None or self._state_error or self._anchor_date is None:
            return
        if self.day_start_equity is None or self.peak_equity is None:
            return
        if not all(math.isfinite(value) and value > 0 for value in (self.day_start_equity, self.peak_equity)):
            return
        try:
            bot_peak_pnl = float(self.bot_peak_pnl or 0.0)
        except (TypeError, ValueError):
            bot_peak_pnl = 0.0
        if not math.isfinite(bot_peak_pnl) or bot_peak_pnl < 0:
            bot_peak_pnl = 0.0
        try:
            bot_consec_reset_ts = float(self.bot_consec_reset_ts or 0.0)
        except (TypeError, ValueError):
            bot_consec_reset_ts = 0.0
        if not math.isfinite(bot_consec_reset_ts) or bot_consec_reset_ts < 0:
            bot_consec_reset_ts = 0.0
        payload = {
            "version": 1,
            "account": self._account_key(account),
            "date": self._anchor_date.isoformat(),
            "day_start_equity": self.day_start_equity,
            "peak_equity": self.peak_equity,
            "kill_switch": bool(self.kill_switch),
            "kill_reason": self.kill_reason if self.kill_switch else None,
            "bot_peak_pnl": bot_peak_pnl,
            "bot_consec_reset_ts": bot_consec_reset_ts,
        }
        if payload == self._last_saved_payload:
            return
        temporary = self._state_path.with_name(self._state_path.name + ".tmp")
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
            temporary.replace(self._state_path)
            self._last_saved_payload = payload
        except OSError as exc:
            # Erreur transitoire (fichier verrouille, disque plein, antivirus...) : on ne
            # verrouille pas le moteur de risque, la prochaine ecriture retentera.
            log.warning("Risk state save failed (transient, will retry): %s", exc)
        except (TypeError, ValueError) as exc:
            # Payload non serialisable : anomalie logique, on bloque (fail-closed).
            self._state_error = True
            log.warning("Risk state save failed (invalid payload): %s", exc)

    def _persist_now(self) -> None:
        if self._last_account is None or self._state_path is None or self._state_error or self._anchor_date is None:
            return
        self._save_state(self._last_account)

    def activate_kill(self, reason: str = "manual") -> None:
        if reason not in self.KILL_REASONS:
            reason = self.KILL_REASON_MANUAL
        self.kill_switch = True
        self.kill_reason = reason
        log.warning("KILL SWITCH activated")
        self._persist_now()

    def deactivate_kill(self) -> None:
        self.kill_switch = False
        self.kill_reason = None
        # Reinitialiser le kill-switch remet aussi a zero le compteur de SL consecutifs
        # du bot (max SL) et leve le gel des entrees : seules les clotures posterieures
        # a cet instant sont comptees.
        self.bot_consecutive_losses = 0
        self.bot_loss_gate = False
        self.bot_consec_reset_ts = time.time()
        self._persist_now()

    def reset_consecutive_losses(self) -> dict:
        """Remet a zero le compteur de SL consecutifs et leve le gel des entrees.

        Cible uniquement ce garde-fou : les ancres, le P&L du jour et le kill-switch
        restent inchanges. Le bot n'est pas relance automatiquement (Start explicite).
        """
        self.bot_consecutive_losses = 0
        self.bot_loss_gate = False
        self.bot_consec_reset_ts = time.time()
        self._persist_now()
        log.warning(
            "Consecutive losses reset: counter=0 gate=False kill_switch=%s",
            self.kill_switch,
        )
        return {
            "bot_consecutive_losses": 0,
            "bot_loss_gate": False,
            "bot_consec_reset_ts": self.bot_consec_reset_ts,
            "kill_switch": bool(self.kill_switch),
        }

    def reset_anchors(self, account: AccountState | None = None, *, clear_kill: bool = False) -> dict:
        """Remet les ancres de risque (day_start/peak) a l'equity courante.

        Operation administrative explicite : sans cela, un drawdown peak-to-valley
        deja au-dessus du seuil re-declenche immediatement le kill-switch apres reset.
        Retourne le dict des ancres appliquees. Ne touche a aucune position.
        """
        target = account or self._last_account
        if target is None:
            raise ValueError("no account available to reset risk anchors")
        equity = float(getattr(target, "equity", 0) or 0)
        if not math.isfinite(equity) or equity <= 0:
            raise ValueError("invalid equity for risk anchors reset")
        today = datetime.now(timezone.utc).date()
        self.day_start_equity = equity
        self.peak_equity = equity
        self._anchor_date = today
        self.external_trades_today = 0
        self.bot_pnl_today = None
        self.bot_peak_pnl = 0.0
        self.bot_consecutive_losses = 0
        self.bot_loss_gate = False
        self.bot_consec_reset_ts = time.time()
        self._last_account = target
        self._restore_attempted = True
        self._saved_state = None
        self._last_saved_payload = None
        self.kill_auto_cleared = False
        self.kill_auto_cleared_reason = None
        if clear_kill:
            self.kill_switch = False
            self.kill_reason = None
        if self._state_path is not None:
            # Un reset explicite doit pouvoir reecrire un etat corrompu ou illisible.
            self._state_error = False
            self._save_state(target)
        log.warning(
            "Risk anchors reset: day_start=%.2f peak=%.2f kill_switch=%s",
            self.day_start_equity,
            self.peak_equity,
            self.kill_switch,
        )
        return {
            "date": today.isoformat(),
            "day_start_equity": self.day_start_equity,
            "peak_equity": self.peak_equity,
            "kill_switch": bool(self.kill_switch),
        }

    def update_day(self, account: AccountState) -> bool:
        if self._state_error:
            return False
        if not self._restore_attempted:
            self._restore_attempted = True
            self._restore_state(account)
            if self._state_error:
                return False
        today = datetime.now(timezone.utc).date()
        self._last_account = account
        rolled = self._anchor_date is not None and today != self._anchor_date
        if rolled or self.day_start_equity is None:
            self.day_start_equity = account.equity
        if rolled:
            self.peak_equity = account.equity
            self.external_trades_today = 0
            # Nouvelle journee UTC : les metriques du garde-fou bot repartent de zero
            # (elles seront recalculees par l'orchestrateur juste apres).
            self.bot_pnl_today = None
            self.bot_peak_pnl = 0.0
            self.bot_consecutive_losses = 0
            # Nouvelle journee : le compteur repart naturellement de zero.
            self.bot_consec_reset_ts = 0.0
            if self.kill_switch and self.kill_reason in self.AUTO_KILL_REASONS:
                # Kill-switch declenche par RiskGuard (perte journaliere / drawdown) :
                # il expire avec la journee UTC puisque les ancres sont reinitialisees.
                # Un kill manuel (ou herite sans raison) reste actif jusqu'a action explicite.
                cleared_reason = self.kill_reason
                self.kill_switch = False
                self.kill_reason = None
                self.kill_auto_cleared = True
                self.kill_auto_cleared_reason = cleared_reason
                log.warning("Kill switch auto-cleared at UTC day rollover (reason=%s)", cleared_reason)
        if self.peak_equity is None or account.equity > self.peak_equity:
            self.peak_equity = account.equity
        self._anchor_date = today
        if self._state_path:
            self._save_state(account)
        return rolled

    def day_epoch_start(self) -> float:
        if self._anchor_date is None:
            return 0.0
        return datetime(self._anchor_date.year, self._anchor_date.month, self._anchor_date.day, tzinfo=timezone.utc).timestamp()

    def sync_external_trades(self, total_entry_today: int) -> None:
        self.external_trades_today = max(0, int(total_entry_today))

    # ------------------------------------------------------------------
    # Garde-fou bot (scope magic_number) + garde-fou catastrophique compte
    # ------------------------------------------------------------------

    def update_bot_day(self, pnl_today: float, consecutive_losses: int = 0) -> None:
        """Met a jour le P&L du jour du bot (realise + flottant, hors trades manuels).

        Le pic de P&L intraday est persiste (cle additive ``bot_peak_pnl``) pour que le
        drawdown bot survive a un redemarrage. Ne leve jamais : une valeur non finie est ignoree.
        """
        if self._state_error:
            return
        try:
            pnl = float(pnl_today)
            consec = max(0, int(consecutive_losses or 0))
        except (TypeError, ValueError):
            return
        if not math.isfinite(pnl):
            return
        self.bot_pnl_today = pnl
        self.bot_consecutive_losses = consec
        if pnl > self.bot_peak_pnl:
            self.bot_peak_pnl = pnl
        if self.bot_peak_pnl < 0:
            self.bot_peak_pnl = 0.0
        self._persist_now()

    def bot_daily_loss_pct(self) -> float:
        """Perte du jour du bot en % du capital de reference (day_start_equity)."""
        if self.bot_pnl_today is None or not self.day_start_equity or self.day_start_equity <= 0:
            return 0.0
        return max(0.0, -float(self.bot_pnl_today) / float(self.day_start_equity) * 100.0)

    def bot_peak_equity(self) -> float | None:
        if not self.day_start_equity or self.day_start_equity <= 0:
            return None
        peak_pnl = max(float(self.bot_peak_pnl or 0.0), float(self.bot_pnl_today or 0.0), 0.0)
        return float(self.day_start_equity) + peak_pnl

    def bot_drawdown_pct(self) -> float:
        """Drawdown du bot depuis son pic intraday (P&L cumule) en % du pic."""
        if self.bot_pnl_today is None:
            return 0.0
        peak_eq = self.bot_peak_equity()
        if not peak_eq or peak_eq <= 0:
            return 0.0
        equity_now = float(self.day_start_equity) + float(self.bot_pnl_today)
        return max(0.0, (peak_eq - equity_now) / peak_eq * 100.0)

    @staticmethod
    def account_margin_level_pct(account: AccountState) -> float | None:
        """Niveau de marge = equity / marge utilisee * 100 (None si pas de marge engagee)."""
        try:
            equity = float(getattr(account, "equity", 0) or 0)
            margin = float(getattr(account, "margin", 0) or 0)
        except (TypeError, ValueError):
            return None
        if margin <= 0 or equity <= 0 or not (math.isfinite(equity) and math.isfinite(margin)):
            return None
        return equity / margin * 100.0

    def account_guard_verdict(self, account: AccountState) -> tuple[str, float] | None:
        """Garde-fou catastrophique compte (total, positions manuelles incluses).

        Retourne (raison, valeur) ou None. Seuils a 0 = desactives.
        """
        margin_threshold = float(getattr(self.s, "account_kill_margin_level_pct", 0.0) or 0.0)
        if margin_threshold > 0:
            level = self.account_margin_level_pct(account)
            if level is not None and level < margin_threshold:
                return self.KILL_REASON_ACCOUNT_MARGIN_LEVEL, level
        drop_threshold = float(getattr(self.s, "account_kill_equity_drop_pct", 0.0) or 0.0)
        if drop_threshold > 0 and self.day_start_equity and self.day_start_equity > 0:
            drop = self.daily_loss_pct(account)
            if drop >= drop_threshold:
                return self.KILL_REASON_ACCOUNT_EQUITY_LOW, drop
        return None

    def bot_guard_verdict(self) -> tuple[str, float] | None:
        """Garde-fou bot (scope magic_number). Retourne (raison, valeur) ou None."""
        if self.bot_pnl_today is None:
            return None
        daily_threshold = float(getattr(self.s, "risk_bot_max_daily_loss_pct", 0.0) or 0.0)
        if daily_threshold > 0:
            loss = self.bot_daily_loss_pct()
            if loss >= daily_threshold:
                return self.KILL_REASON_BOT_DAILY_LOSS, loss
        dd_threshold = float(getattr(self.s, "risk_bot_max_drawdown_pct", 0.0) or 0.0)
        if dd_threshold > 0:
            dd = self.bot_drawdown_pct()
            if dd >= dd_threshold:
                return self.KILL_REASON_BOT_DRAWDOWN, dd
        max_consec = int(getattr(self.s, "risk_bot_max_consecutive_losses", 0) or 0)
        if max_consec > 0 and int(self.bot_consecutive_losses or 0) >= max_consec:
            return self.KILL_REASON_BOT_CONSECUTIVE_LOSSES, float(self.bot_consecutive_losses)
        return None

    def conservative_execution_stress(
        self,
        risk_amount: float,
        sl_points: float,
        spread_points: float,
        gap_points: float,
        commission_per_lot: float = 0.0,
        volume: float = 1.0,
        point_value_per_lot: float = 1.0,
    ) -> dict:
        """Compare expected loss with conservative spread/gap/commission costs."""
        risk_amount = max(float(risk_amount), 0.0)
        sl_points = max(float(sl_points), 0.0)
        spread_points = max(float(spread_points), 0.0)
        gap_points = max(float(gap_points), 0.0)
        commission_per_lot = max(float(commission_per_lot), 0.0)
        volume = max(float(volume), 0.0)
        point_value_per_lot = max(float(point_value_per_lot), 0.0)
        base_loss = sl_points * point_value_per_lot * volume
        stressed_distance = sl_points + spread_points + gap_points
        extra_cost = (spread_points + gap_points) * point_value_per_lot * volume + commission_per_lot * volume
        stressed_loss = base_loss + extra_cost
        return {
            "planned_risk": round(risk_amount, 8),
            "base_stop_loss_estimate": round(base_loss, 8),
            "stressed_stop_points": round(stressed_distance, 8),
            "estimated_extra_cost": round(extra_cost, 8),
            "stressed_loss_estimate": round(stressed_loss, 8),
            "loss_to_budget_ratio": round(stressed_loss / risk_amount, 8) if risk_amount > 0 else None,
            "budget_exceeded": stressed_loss > risk_amount,
        }

    def daily_loss_pct(self, account: AccountState) -> float:
        if not self.day_start_equity:
            return 0.0
        return max(0.0, (self.day_start_equity - account.equity) / self.day_start_equity * 100)

    def drawdown_pct(self, account: AccountState) -> float:
        if not self.peak_equity:
            return 0.0
        return max(0.0, (self.peak_equity - account.equity) / self.peak_equity * 100)

    def loss_per_lot(self, spec, sl_points: float) -> float:
        if spec is None:
            return 0.0
        if spec.trade_tick_value and spec.trade_tick_size:
            return (sl_points * spec.point / spec.trade_tick_size) * spec.trade_tick_value
        if spec.trade_contract_size and spec.point:
            return sl_points * spec.point * spec.trade_contract_size
        return 0.0

    def _min_lot_risk_cap(self, account: AccountState, converter: CentConverter) -> float:
        """Plafond de perte (devise du compte) tolere pour le lot minimum hors budget.

        ``risk_min_lot_max_pct`` exprime en % de l'equity ; 0 (defaut) = politique desactivee.
        """
        pct = float(getattr(self.s, "risk_min_lot_max_pct", 0.0) or 0.0)
        equity = float(getattr(account, "equity", 0.0) or 0.0)
        if pct <= 0 or not math.isfinite(pct) or equity <= 0:
            return 0.0
        return converter.risk_amount(equity, pct, None)

    def max_open_positions_limit(self) -> int:
        """Plafond total effectif (dynamique 3 x symboles actifs si active, sinon valeur fixe)."""
        effective = getattr(self.s, "effective_max_open_positions", None)
        if effective is None:
            return int(self.s.max_open_positions)
        try:
            return max(1, int(effective))
        except (TypeError, ValueError):
            return int(self.s.max_open_positions)

    async def evaluate_order(self, req: OrderRequest, spec, account: AccountState, positions, margin_estimate: float | None = None, spread_points: int | None = None, trades_today: int = 0, gap_points: float = 0.0, commission_per_lot: float = 0.0) -> RiskDecision:
        dec = RiskDecision(allowed=False)
        if self.kill_switch:
            return RiskDecision(allowed=False, reasons=["kill_switch_active"])
        if not getattr(account, "connected", False):
            return RiskDecision(allowed=False, reasons=["account_disconnected"])
        if account.trade_mode not in (TradeMode.DEMO, TradeMode.REAL):
            return RiskDecision(allowed=False, reasons=["account_trade_mode_unknown"])
        if account.trade_mode == TradeMode.REAL:
            if account.is_cent:
                if not self.s.allow_real_cent_trading:
                    return RiskDecision(allowed=False, reasons=["real_cent_not_allowed"])
            elif not self.s.allow_live_trading:
                return RiskDecision(allowed=False, reasons=["live_trading_not_allowed"])
            effective_trades_today = max(int(trades_today or 0), int(self.external_trades_today or 0))
            if account.is_cent and effective_trades_today >= self.s.real_cent_max_trades:
                return RiskDecision(allowed=False, reasons=["real_cent_max_trades"])
        if self._state_error:
            return RiskDecision(allowed=False, reasons=["risk_state_invalid"])
        if spec is None:
            return RiskDecision(allowed=False, reasons=["spec_missing"])
        try:
            sl_pts, tp_pts = resolve_sl_tp_points(req.symbol, req.stop_loss_points, req.take_profit_points, getattr(self.s, "sl_tp_profile", None), settings=self.s)
        except (TypeError, ValueError):
            return RiskDecision(allowed=False, reasons=["invalid_sl_tp_points"])
        if spec is not None:
            sl_tp_errors = validate_sl_tp_points(sl_pts, tp_pts, spec)
            if sl_tp_errors:
                return RiskDecision(allowed=False, reasons=sl_tp_errors)
        try:
            gap = float(gap_points)
            commission = float(commission_per_lot)
            effective_spread = float(spread_points) if spread_points is not None else float(spec.spread_points)
        except (TypeError, ValueError):
            return RiskDecision(allowed=False, reasons=["invalid_risk_stress_input"])
        if not all(math.isfinite(value) and value >= 0 for value in (gap, commission, effective_spread)):
            return RiskDecision(allowed=False, reasons=["invalid_risk_stress_input"])
        self.update_day(account)
        if self._state_error:
            return RiskDecision(allowed=False, reasons=["risk_state_invalid"])
        # Garde-fou catastrophique compte (total, positions manuelles incluses).
        account_verdict = self.account_guard_verdict(account)
        if account_verdict is not None:
            reason, value = account_verdict
            if reason == self.KILL_REASON_ACCOUNT_MARGIN_LEVEL:
                return RiskDecision(allowed=False, reasons=[f"account_margin_level {value:.0f}% < {self.s.account_kill_margin_level_pct}%"])
            return RiskDecision(allowed=False, reasons=[f"account_equity_low {value:.2f}% >= {self.s.account_kill_equity_drop_pct}%"])
        if bool(getattr(self.s, "risk_bot_guard_enabled", False)):
            # Garde-fou bot : uniquement les trades du bot (magic_number), pas le manuel.
            bot_verdict = self.bot_guard_verdict()
            if bot_verdict is not None:
                reason, value = bot_verdict
                if reason == self.KILL_REASON_BOT_DAILY_LOSS:
                    return RiskDecision(allowed=False, reasons=[f"bot_max_daily_loss {value:.2f}% >= {self.s.risk_bot_max_daily_loss_pct}%"])
                if reason == self.KILL_REASON_BOT_DRAWDOWN:
                    return RiskDecision(allowed=False, reasons=[f"bot_max_drawdown {value:.2f}% >= {self.s.risk_bot_max_drawdown_pct}%"])
                return RiskDecision(allowed=False, reasons=[f"bot_max_consecutive_losses {int(value)} >= {int(self.s.risk_bot_max_consecutive_losses)}"])
        else:
            daily = self.daily_loss_pct(account)
            if self.day_start_equity and self.day_start_equity > 0 and daily >= self.s.max_daily_loss_pct:
                return RiskDecision(allowed=False, reasons=[f"max_daily_loss {daily:.2f}% >= {self.s.max_daily_loss_pct}%"])
            dd = self.drawdown_pct(account)
            if self.peak_equity and self.peak_equity > 0 and dd >= self.s.max_drawdown_pct:
                return RiskDecision(allowed=False, reasons=[f"max_drawdown {dd:.2f}% >= {self.s.max_drawdown_pct}%"])
        if len(positions) >= self.max_open_positions_limit():
            return RiskDecision(allowed=False, reasons=["max_open_positions"])
        req_key = self._symbol_key(req.symbol)
        same_symbol = [p for p in positions if self._symbol_key(p.symbol) == req_key]
        if len(same_symbol) >= self.s.max_positions_per_symbol:
            return RiskDecision(allowed=False, reasons=["max_positions_per_symbol"])
        max_spread = int(self.s.max_spread_for_symbol(req.symbol)) if hasattr(self.s, "max_spread_for_symbol") else int(self.s.max_spread_points)
        if effective_spread > max_spread:
            return RiskDecision(allowed=False, reasons=[f"max_spread {effective_spread} > {max_spread}"])
        converter = CentConverter(account.currency, cent_mode=account.is_cent)
        risk_amount = converter.risk_amount(account.equity, self.s.risk_per_trade_pct, self.s.risk_fixed_amount)
        dec.risk_amount = risk_amount
        if not math.isfinite(risk_amount) or risk_amount < 0:
            return RiskDecision(allowed=False, reasons=["invalid_risk_budget"])
        lpl = self.loss_per_lot(spec, sl_pts)
        dec.loss_per_lot = lpl
        if lpl <= 0 or not math.isfinite(lpl):
            return RiskDecision(allowed=False, reasons=["loss_per_lot_zero"], risk_amount=risk_amount)
        raw_lots = risk_amount / lpl
        vol, status = normalize_volume(raw_lots, spec.volume_min, spec.volume_max, spec.volume_step, max_allowed=min(spec.volume_max, self.s.max_strategy_lots))
        budget = risk_amount
        min_lot_policy: float | None = None
        if status == "below_min":
            if self.s.allow_min_lot_override:
                vol = spec.volume_min
                if vol > self.s.max_strategy_lots + 1e-12:
                    return RiskDecision(allowed=False, reasons=["min_lot_exceeds_strategy_cap"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
            else:
                # Politique lot minimum plafonnee (risk_min_lot_max_pct, 0 = desactivee) :
                # hors budget nominal, accepter le lot minimum du broker tant que sa perte
                # stressee (SL + spread + gap + commission) reste sous le plafond en % equity.
                min_lot_cap = self._min_lot_risk_cap(account, converter)
                if min_lot_cap <= 0:
                    return RiskDecision(allowed=False, reasons=[f"volume_below_min raw={raw_lots:.4f} min={spec.volume_min}"], risk_amount=risk_amount, loss_per_lot=lpl)
                vol = spec.volume_min
                if vol > self.s.max_strategy_lots + 1e-12:
                    return RiskDecision(allowed=False, reasons=["min_lot_exceeds_strategy_cap"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
                min_lot_stress = self.conservative_execution_stress(
                    risk_amount=min_lot_cap,
                    sl_points=sl_pts,
                    spread_points=effective_spread,
                    gap_points=gap,
                    commission_per_lot=commission,
                    volume=vol,
                    point_value_per_lot=lpl / sl_pts if sl_pts > 0 else 0.0,
                )
                if min_lot_stress["budget_exceeded"]:
                    return RiskDecision(
                        allowed=False,
                        reasons=[f"min_lot_risk_exceeds_cap stressed={min_lot_stress['stressed_loss_estimate']:.2f} cap={min_lot_cap:.2f}"],
                        volume=vol,
                        risk_amount=risk_amount,
                        loss_per_lot=lpl,
                    )
                budget = min_lot_cap
                min_lot_policy = min_lot_stress["stressed_loss_estimate"]
        if account.trade_mode == TradeMode.REAL and account.is_cent:
            if vol > self.s.real_cent_max_lot + 1e-12:
                vol = self.s.real_cent_max_lot
                vol, st2 = normalize_volume(vol, spec.volume_min, spec.volume_max, spec.volume_step)
                if st2 == "below_min":
                    return RiskDecision(allowed=False, reasons=["real_cent_max_lot_below_min"], risk_amount=risk_amount, loss_per_lot=lpl)
        if vol <= 0 or vol < spec.volume_min - 1e-12:
            return RiskDecision(allowed=False, reasons=["volume_below_min"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
        nominal_loss = lpl * vol
        if nominal_loss > budget + 1e-9:
            reason = "min_lot_risk_exceeds_budget" if status == "below_min" and (self.s.allow_min_lot_override or min_lot_policy is not None) else "risk_budget_exceeded"
            return RiskDecision(allowed=False, reasons=[reason], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
        asset_class = classify_symbol(req.symbol)
        total_lots = sum(float(p.volume) for p in positions if classify_symbol(p.symbol) == asset_class)
        if total_lots + vol > self.s.max_total_lots + 1e-12:
            return RiskDecision(allowed=False, reasons=[f"max_total_lots {total_lots + vol:.2f} > {self.s.max_total_lots}"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
        point_value_per_lot = lpl / sl_pts if sl_pts > 0 else 0.0
        stress = self.conservative_execution_stress(
            risk_amount=budget,
            sl_points=sl_pts,
            spread_points=effective_spread,
            gap_points=gap,
            commission_per_lot=commission,
            volume=vol,
            point_value_per_lot=point_value_per_lot,
        )
        if stress["budget_exceeded"]:
            return RiskDecision(allowed=False, reasons=[f"risk_budget_exceeded stressed={stress['stressed_loss_estimate']:.2f} budget={budget:.2f}"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
        try:
            margin_value = float(margin_estimate)
        except (TypeError, ValueError):
            return RiskDecision(allowed=False, reasons=["margin_unavailable"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
        if not math.isfinite(margin_value) or margin_value <= 0:
            return RiskDecision(allowed=False, reasons=["margin_unavailable"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
        scaled_margin = margin_value * (vol / req.volume) if req.volume and req.volume > 0 else margin_value
        if account.margin_free <= 0:
            return RiskDecision(allowed=False, reasons=["insufficient_margin"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl, estimated_margin=scaled_margin)
        used_margin = max(float(getattr(account, "margin", 0.0) or 0.0), 0.0)
        total_margin = used_margin + float(account.margin_free)
        usage_after = (used_margin + scaled_margin) / total_margin * 100 if total_margin > 0 else 100.0
        if usage_after > self.s.max_margin_usage_pct:
            return RiskDecision(allowed=False, reasons=[f"margin_usage_after {usage_after:.1f}% > {self.s.max_margin_usage_pct}% (used={used_margin:.2f} est={scaled_margin:.2f} free={account.margin_free:.2f})"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl, estimated_margin=scaled_margin)
        dec.allowed = True
        dec.volume = vol
        dec.estimated_margin = scaled_margin
        if req.entry_price:
            from src.brokers.mt5_exness.normalize import sl_tp_prices
            _sl, tp_price = sl_tp_prices(req.side.value, req.entry_price, sl_pts, tp_pts, spec)
            dec.estimated_profit_at_tp = estimate_pnl_at_price(req.side.value, req.entry_price, tp_price, vol, spec)
        if min_lot_policy is not None:
            dec.reasons = ["ok", f"risk={risk_amount:.2f} {account.currency} loss_per_lot={lpl:.2f} raw={raw_lots:.4f} min_lot_policy=true cap={budget:.2f} stressed={min_lot_policy:.2f}"]
        else:
            dec.reasons = ["ok", f"risk={risk_amount:.2f} {account.currency} loss_per_lot={lpl:.2f} raw={raw_lots:.4f}"]
        return dec

    def evaluate_levels_modify(self, position, new_sl: float | None, new_tp: float | None, spec, account: AccountState | None = None, current_price: float | None = None) -> RiskDecision:
        if position is None:
            return RiskDecision(allowed=False, reasons=["position_not_found"])
        old_sl = float(position.sl or 0.0)
        old_tp = float(position.tp or 0.0)
        sl = float(new_sl) if new_sl is not None else old_sl
        tp = float(new_tp) if new_tp is not None else old_tp
        if self.kill_switch:
            is_buy = str(position.side).upper() == "BUY"
            sl_tightened = sl > 0 and (old_sl <= 0 or (is_buy and sl > old_sl) or (not is_buy and sl < old_sl))
            tp_tightened = tp > 0 and (old_tp <= 0 or (is_buy and tp < old_tp) or (not is_buy and tp > old_tp))
            sl_loosened = old_sl > 0 and (sl <= 0 or (is_buy and sl < old_sl) or (not is_buy and sl > old_sl))
            tp_loosened = old_tp > 0 and (tp <= 0 or (is_buy and tp > old_tp) or (not is_buy and tp < old_tp))
            if sl_loosened or tp_loosened or not (sl_tightened or tp_tightened):
                return RiskDecision(allowed=False, reasons=["kill_switch_active"])
        if sl <= 0 and tp <= 0:
            return RiskDecision(allowed=False, reasons=["levels_empty"])
        reference = float(current_price) if current_price is not None and math.isfinite(float(current_price)) and float(current_price) > 0 else float(position.price_open)
        errors = validate_levels(position.side, reference, sl if sl > 0 else None, tp if tp > 0 else None, spec)
        if errors:
            return RiskDecision(allowed=False, reasons=errors)
        dec = RiskDecision(allowed=True, reasons=["ok"])
        if spec is not None:
            if sl > 0:
                dec.estimated_margin = estimate_pnl_at_price(position.side, float(position.price_open), sl, float(position.volume), spec)
            if tp > 0:
                dec.estimated_profit_at_tp = estimate_pnl_at_price(position.side, float(position.price_open), tp, float(position.volume), spec)
        return dec

    def impact_estimate(self, position, new_sl: float | None, new_tp: float | None, spec, cent_scale: float = 1.0) -> dict:
        sl = float(new_sl) if new_sl is not None else float(position.sl or 0.0)
        tp = float(new_tp) if new_tp is not None else float(position.tp or 0.0)
        loss_raw = estimate_pnl_at_price(position.side, float(position.price_open), sl, float(position.volume), spec) if sl > 0 else 0.0
        profit_raw = estimate_pnl_at_price(position.side, float(position.price_open), tp, float(position.volume), spec) if tp > 0 else 0.0
        scale = cent_scale if cent_scale and cent_scale > 0 else 1.0
        return {
            "estimated_loss_raw": round(loss_raw, 2),
            "estimated_loss_standard": round(loss_raw / scale, 2),
            "estimated_profit_raw": round(profit_raw, 2),
            "estimated_profit_standard": round(profit_raw / scale, 2),
        }
