import asyncio
import logging
from typing import Any

from src.brokers.mt5_exness.normalize import filling_mode, normalize_price, normalize_volume, sl_tp_prices
from src.core.cent import CentConverter
from src.core.models import AccountState, OrderRequest, OrderResult, Position, Side, SymbolSpec, Tick, TradeMode

log = logging.getLogger(__name__)
TIMEFRAMES = {"M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15", "H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4", "D1": "TIMEFRAME_D1"}


class ExnessMT5Bridge:
    def __init__(self, settings, dry_run: bool | None = None):
        self.s = settings
        self.dry_run = settings.dry_run if dry_run is None else dry_run
        self.mt5 = None
        self._specs: dict[str, SymbolSpec] = {}
        self._resolved: dict[str, str] = {}
        self.converter = CentConverter()

    def _load_sync(self):
        import MetaTrader5 as mt5
        self.mt5 = mt5
        return mt5

    def resolve_symbol_sync(self, base: str) -> str:
        mt5 = self.mt5 or self._load_sync()
        base = base.upper().replace(self.s.exness_symbol_suffix.upper(), "") if self.s.exness_symbol_suffix else base.upper()
        candidates = []
        suffix = self.s.exness_symbol_suffix
        if suffix:
            candidates += [f"{base}{suffix}", f"{base}{suffix.upper()}"]
        candidates += [base, f"{base}m", f"{base}."]
        seen = []
        for c in candidates:
            if c not in seen:
                seen.append(c)
        prefixed = [c for c in seen if "_" not in c]
        for cand in prefixed:
            info = mt5.symbol_info(cand)
            if info is not None:
                mt5.symbol_select(cand, True)
                self._resolved[base] = cand
                return cand
        symbols = mt5.symbols_get()
        if symbols:
            for sym in symbols:
                name = sym.name.upper()
                if name.startswith(base) and len(name) - len(base) <= 3:
                    mt5.symbol_select(sym.name, True)
                    self._resolved[base] = sym.name
                    return sym.name
        raise RuntimeError(f"Symbol unavailable for base {base}: tried {seen}, last_error={mt5.last_error()}")

    async def resolve_symbol(self, base: str) -> str:
        if base.upper() in self._resolved:
            return self._resolved[base.upper()]
        return await asyncio.to_thread(self.resolve_symbol_sync, base)

    def _connect_sync(self) -> bool:
        mt5 = self._load_sync()
        kwargs: dict[str, Any] = {"path": self.s.mt5_path, "timeout": self.s.mt5_timeout_ms}
        if self.s.mt5_login:
            kwargs.update({"login": self.s.mt5_login, "password": self.s.mt5_password or "", "server": self.s.mt5_server or ""})
        ok = mt5.initialize(**kwargs)
        if not ok:
            raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
        if self.s.mt5_login:
            ai = mt5.account_info()
            if ai is None or ai.login != self.s.mt5_login:
                raise RuntimeError(f"MT5 account identity mismatch expected={self.s.mt5_login} got={ai.login if ai else None}")
        log.info("MT5 connected path=%s login=%s", self.s.mt5_path, self.s.mt5_login)
        return True

    async def connect(self) -> bool:
        return await asyncio.to_thread(self._connect_sync)

    async def shutdown(self) -> None:
        if self.mt5:
            await asyncio.to_thread(self.mt5.shutdown)

    def _account_sync(self) -> AccountState:
        mt5 = self.mt5 or self._load_sync()
        ai = mt5.account_info()
        if ai is None:
            raise RuntimeError(f"account_info failed {mt5.last_error()}")
        mode = TradeMode.DEMO if ai.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO else TradeMode.REAL if ai.trade_mode == mt5.ACCOUNT_TRADE_MODE_REAL else TradeMode.UNKNOWN
        self.converter = CentConverter(ai.currency, cent_mode=False, suffix=self.s.exness_symbol_suffix if mode == TradeMode.REAL else "")
        acct = AccountState(login=ai.login, server=ai.server, currency=ai.currency, trade_mode=mode, balance=float(ai.balance), equity=float(ai.equity), margin=float(ai.margin), margin_free=float(ai.margin_free), profit=float(ai.profit), is_cent=self.converter.cent_mode, connected=True)
        return acct

    async def account(self) -> AccountState:
        return await asyncio.to_thread(self._account_sync)

    def _spec_sync(self, symbol: str) -> SymbolSpec:
        mt5 = self.mt5 or self._load_sync()
        info = mt5.symbol_info(symbol)
        if info is None:
            mt5.symbol_select(symbol, True)
            info = mt5.symbol_info(symbol)
        if info is None:
            raise RuntimeError(f"symbol_info failed {symbol} {mt5.last_error()}")
        tick = mt5.symbol_info_tick(symbol)
        spread_pts = 0
        if tick and info.point:
            spread_pts = int(round((tick.ask - tick.bid) / info.point))
        spec = SymbolSpec(symbol=symbol, base_symbol=symbol, digits=int(info.digits), point=float(info.point), volume_min=float(info.volume_min), volume_max=float(info.volume_max), volume_step=float(info.volume_step), trade_contract_size=float(info.trade_contract_size), stops_level=int(info.trade_stops_level), spread_points=spread_pts, trade_tick_value=float(info.trade_tick_value), trade_tick_size=float(info.trade_tick_size) if info.trade_tick_size else float(info.point), filling_mode_mask=int(info.filling_mode), margin_initial=float(getattr(info, "margin_initial", 0) or 0))
        self._specs[symbol] = spec
        return spec

    async def spec(self, base_symbol: str) -> SymbolSpec:
        resolved = await self.resolve_symbol(base_symbol)
        if resolved in self._specs:
            return await asyncio.to_thread(self._spec_sync, resolved)
        return await asyncio.to_thread(self._spec_sync, resolved)

    def _tick_sync(self, symbol: str) -> Tick:
        mt5 = self.mt5 or self._load_sync()
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            raise RuntimeError(f"tick failed {symbol} {mt5.last_error()}")
        return Tick(symbol=symbol, bid=float(tick.bid), ask=float(tick.ask), time=int(tick.time))

    async def tick(self, base_symbol: str) -> Tick:
        resolved = await self.resolve_symbol(base_symbol)
        return await asyncio.to_thread(self._tick_sync, resolved)

    def _rates_sync(self, symbol: str, tf: str, count: int):
        mt5 = self.mt5 or self._load_sync()
        tf_const = getattr(mt5, TIMEFRAMES.get(tf, "TIMEFRAME_M5"))
        rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, count)
        if rates is None:
            raise RuntimeError(f"copy_rates failed {symbol} {mt5.last_error()}")
        return rates

    async def rates(self, base_symbol: str, timeframe: str | None = None, count: int = 300):
        import pandas as pd
        resolved = await self.resolve_symbol(base_symbol)
        rates = await asyncio.to_thread(self._rates_sync, resolved, timeframe or self.s.timeframe, count)
        df = pd.DataFrame(rates)
        if df.empty:
            return df
        df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
        return df

    async def positions(self) -> list[Position]:
        def _pos():
            mt5 = self.mt5 or self._load_sync()
            raw = mt5.positions_get()
            out = []
            if raw:
                for p in raw:
                    if p.magic != self.s.magic_number and self.s.magic_number:
                        pass
                    out.append(Position(ticket=int(p.ticket), symbol=p.symbol, side="BUY" if p.type == mt5.POSITION_TYPE_BUY else "SELL", volume=float(p.volume), price_open=float(p.price_open), sl=float(p.sl), tp=float(p.tp), profit=float(p.profit), magic=int(p.magic), comment=p.comment or ""))
            return out
        return await asyncio.to_thread(_pos)

    def _build_request_sync(self, req: OrderRequest, resolved: str):
        mt5 = self.mt5 or self._load_sync()
        spec = self._specs.get(resolved) or self._spec_sync(resolved)
        tick = self._tick_sync(resolved)
        entry = tick.ask if req.side == Side.BUY else tick.bid
        sl, tp = sl_tp_prices(req.side.value, entry, req.stop_loss_points, req.take_profit_points, spec)
        vol, status = normalize_volume(req.volume, spec.volume_min, spec.volume_max, spec.volume_step)
        if status == "below_min":
            raise ValueError(f"volume {req.volume} below_min {spec.volume_min}")
        request = {"action": mt5.TRADE_ACTION_DEAL, "symbol": resolved, "volume": vol, "type": mt5.ORDER_TYPE_BUY if req.side == Side.BUY else mt5.ORDER_TYPE_SELL, "price": normalize_price(entry, spec.digits), "sl": sl, "tp": tp, "deviation": 20, "magic": int(req.magic), "comment": req.comment[:31], "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling_mode(mt5, spec.filling_mode_mask)}
        check = mt5.order_check(request)
        if check is None:
            raise RuntimeError(f"order_check failed {mt5.last_error()}")
        if check.retcode != 0:
            raise RuntimeError(f"order_check rejected retcode={check.retcode} comment={check.comment}")
        margin = mt5.order_calc_margin(request)
        return request, margin, spec

    async def open_position(self, req: OrderRequest) -> OrderResult:
        resolved = await self.resolve_symbol(req.symbol)
        await self.spec(req.symbol)
        if self.dry_run:
            tick = await self.tick(req.symbol)
            price = tick.ask if req.side == Side.BUY else tick.bid
            return OrderResult(ok=True, retcode=10009, ticket=999001, volume=req.volume, price=price, message="DRY_RUN simulated fill", dry_run=True)
        def _send():
            mt5 = self.mt5 or self._load_sync()
            request, margin, spec = self._build_request_sync(req, resolved)
            result = mt5.order_send(request)
            if result is None:
                raise RuntimeError(f"order_send None (outcome unknown, reconcile) {mt5.last_error()}")
            ok = result.retcode in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_DONE_PARTIAL, mt5.TRADE_RETCODE_PLACED)
            return OrderResult(ok=ok, retcode=int(result.retcode), ticket=int(result.order or 0), deal=int(result.deal or 0), volume=float(result.volume or req.volume), price=float(result.price or 0), message=str(result.comment or ""), raw=result)
        return await asyncio.to_thread(_send)

    async def modify_position(self, ticket: int, sl: float, tp: float, symbol: str) -> OrderResult:
        if self.dry_run:
            return OrderResult(ok=True, retcode=10009, ticket=ticket, message="DRY_RUN modify", dry_run=True)
        resolved = await self.resolve_symbol(symbol)
        def _mod():
            mt5 = self.mt5 or self._load_sync()
            request = {"action": mt5.TRADE_ACTION_SLTP, "position": int(ticket), "symbol": resolved, "sl": float(sl), "tp": float(tp), "magic": int(self.s.magic_number)}
            result = mt5.order_send(request)
            if result is None:
                raise RuntimeError(f"modify order_send None {mt5.last_error()}")
            return OrderResult(ok=result.retcode == mt5.TRADE_RETCODE_DONE, retcode=int(result.retcode), ticket=int(ticket), message=str(result.comment or ""))
        return await asyncio.to_thread(_mod)

    async def close_position(self, pos: Position) -> OrderResult:
        if self.dry_run:
            return OrderResult(ok=True, retcode=10009, ticket=pos.ticket, volume=pos.volume, message="DRY_RUN close", dry_run=True)
        resolved = pos.symbol
        spec = await asyncio.to_thread(self._spec_sync, resolved)
        tick = await self.tick(pos.symbol.split("c")[0] if False else pos.symbol)
        def _close():
            mt5 = self.mt5 or self._load_sync()
            is_buy = pos.side.upper() == "BUY"
            request = {"action": mt5.TRADE_ACTION_DEAL, "position": int(pos.ticket), "symbol": resolved, "volume": float(pos.volume), "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY, "price": normalize_price(tick.bid if is_buy else tick.ask, spec.digits), "deviation": 20, "magic": int(self.s.magic_number), "comment": "close MARKETSUPERBOT", "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling_mode(mt5, spec.filling_mode_mask)}
            result = mt5.order_send(request)
            if result is None:
                raise RuntimeError(f"close order_send None {mt5.last_error()}")
            return OrderResult(ok=result.retcode in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_DONE_PARTIAL), retcode=int(result.retcode), ticket=int(result.order or 0), deal=int(result.deal or 0), volume=float(result.volume or pos.volume), price=float(result.price or 0), message=str(result.comment or ""))
        return await asyncio.to_thread(_close)

    async def history_deals(self, days: int = 1):
        def _hist():
            mt5 = self.mt5 or self._load_sync()
            import datetime as dt
            now = dt.datetime.now(dt.UTC)
            start = now - dt.timedelta(days=days)
            deals = mt5.history_deals_get(start, now)
            return deals
        return await asyncio.to_thread(_hist)

    async def calc_margin(self, req: OrderRequest) -> float | None:
        resolved = await self.resolve_symbol(req.symbol)
        await self.spec(req.symbol)
        def _calc():
            mt5 = self.mt5 or self._load_sync()
            request, margin, _ = self._build_request_sync(req, resolved)
            return float(margin) if margin is not None else None
        try:
            return await asyncio.to_thread(_calc)
        except Exception:
            return None
