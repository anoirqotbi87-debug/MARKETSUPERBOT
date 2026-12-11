import asyncio
import logging
from src.brokers.mt5_exness.normalize import normalize_volume
from src.core.cent import CentConverter
from src.core.models import AccountState, OrderRequest, RiskDecision, TradeMode

log = logging.getLogger(__name__)


class RiskManager:
    def __init__(self, settings):
        self.s = settings
        self.kill_switch = False
        self.day_start_equity: float | None = None
        self.peak_equity: float | None = None

    def activate_kill(self) -> None:
        self.kill_switch = True
        log.warning("KILL SWITCH activated")

    def deactivate_kill(self) -> None:
        self.kill_switch = False

    def update_day(self, account: AccountState) -> None:
        if self.day_start_equity is None:
            self.day_start_equity = account.equity
        if self.peak_equity is None or account.equity > self.peak_equity:
            self.peak_equity = account.equity

    def loss_per_lot(self, spec, sl_points: float) -> float:
        if spec is None:
            return 0.0
        if spec.trade_tick_value and spec.trade_tick_size:
            return (sl_points * spec.point / spec.trade_tick_size) * spec.trade_tick_value
        if spec.trade_contract_size and spec.point:
            return sl_points * spec.point * spec.trade_contract_size
        return 0.0

    async def evaluate_order(self, req: OrderRequest, spec, account: AccountState, positions, margin_estimate: float | None = None, spread_points: int | None = None) -> RiskDecision:
        reasons: list[str] = []
        dec = RiskDecision(allowed=False)
        if self.kill_switch:
            return RiskDecision(allowed=False, reasons=["kill_switch_active"])
        if account.trade_mode == TradeMode.REAL:
            if not self.s.allow_live_trading:
                return RiskDecision(allowed=False, reasons=["live_trading_not_allowed"])
            if account.is_cent and not self.s.allow_real_cent_trading:
                return RiskDecision(allowed=False, reasons=["real_cent_not_allowed"])
        self.update_day(account)
        if self.day_start_equity and self.day_start_equity > 0:
            daily_loss_pct = max(0.0, (self.day_start_equity - account.equity) / self.day_start_equity * 100)
            if daily_loss_pct >= self.s.max_daily_loss_pct:
                return RiskDecision(allowed=False, reasons=[f"max_daily_loss {daily_loss_pct:.2f}% >= {self.s.max_daily_loss_pct}%"])
        if self.peak_equity and self.peak_equity > 0:
            dd = max(0.0, (self.peak_equity - account.equity) / self.peak_equity * 100)
            if dd >= self.s.max_drawdown_pct:
                return RiskDecision(allowed=False, reasons=[f"max_drawdown {dd:.2f}% >= {self.s.max_drawdown_pct}%"])
        if len(positions) >= self.s.max_open_positions:
            return RiskDecision(allowed=False, reasons=["max_open_positions"])
        same_symbol = [p for p in positions if p.symbol.upper().startswith(req.symbol.upper()[:6])]
        if len(same_symbol) >= self.s.max_positions_per_symbol:
            return RiskDecision(allowed=False, reasons=["max_positions_per_symbol"])
        total_lots = sum(p.volume for p in positions)
        if spread_points is not None and spread_points > self.s.max_spread_points:
            return RiskDecision(allowed=False, reasons=[f"max_spread {spread_points} > {self.s.max_spread_points}"])
        converter = CentConverter(account.currency, cent_mode=account.is_cent)
        risk_amount = converter.risk_amount(account.equity, self.s.risk_per_trade_pct, self.s.risk_fixed_amount)
        dec.risk_amount = risk_amount
        lpl = self.loss_per_lot(spec, req.stop_loss_points)
        dec.loss_per_lot = lpl
        if lpl <= 0:
            raw_lots = spec.volume_min if self.s.allow_min_lot_override else 0.0
            if raw_lots == 0:
                return RiskDecision(allowed=False, reasons=["loss_per_lot_zero"], risk_amount=risk_amount)
        else:
            raw_lots = risk_amount / lpl
        vol, status = normalize_volume(raw_lots, spec.volume_min, spec.volume_max, spec.volume_step, max_allowed=min(spec.volume_max, self.s.max_strategy_lots))
        if status == "below_min":
            if self.s.allow_min_lot_override:
                vol = spec.volume_min
                est_loss = lpl * vol
                if est_loss > risk_amount * 1.5 and risk_amount > 0:
                    return RiskDecision(allowed=False, reasons=["min_lot_risk_exceeds_budget"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
            else:
                return RiskDecision(allowed=False, reasons=[f"volume_below_min raw={raw_lots:.4f} min={spec.volume_min}"], risk_amount=risk_amount, loss_per_lot=lpl)
        if account.trade_mode == TradeMode.REAL and account.is_cent:
            if vol > self.s.real_cent_max_lot + 1e-12:
                vol = self.s.real_cent_max_lot
                vol, st2 = normalize_volume(vol, spec.volume_min, spec.volume_max, spec.volume_step)
                if st2 == "below_min":
                    return RiskDecision(allowed=False, reasons=["real_cent_max_lot_below_min"], risk_amount=risk_amount, loss_per_lot=lpl)
        if total_lots + vol > self.s.max_total_lots + 1e-12:
            return RiskDecision(allowed=False, reasons=[f"max_total_lots {total_lots + vol:.2f} > {self.s.max_total_lots}"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl)
        if margin_estimate is not None and account.margin_free > 0:
            usage = margin_estimate / account.margin_free * 100
            if usage > self.s.max_margin_usage_pct:
                return RiskDecision(allowed=False, reasons=[f"margin_usage {usage:.1f}% > {self.s.max_margin_usage_pct}%"], volume=vol, risk_amount=risk_amount, loss_per_lot=lpl, estimated_margin=margin_estimate)
        dec.allowed = True
        dec.volume = vol
        dec.estimated_margin = margin_estimate
        dec.reasons = ["ok", f"risk={risk_amount:.2f} {account.currency} loss_per_lot={lpl:.2f} raw={raw_lots:.4f}"]
        return dec
