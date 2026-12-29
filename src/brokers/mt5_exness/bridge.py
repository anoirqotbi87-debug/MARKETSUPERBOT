import asyncio
import logging
import math
import time
from datetime import datetime, timezone
from typing import Any

from src.brokers.mt5_exness.normalize import filling_mode, normalize_price, normalize_volume, sl_tp_prices, validate_levels
from src.core.cent import CentConverter, is_cent_currency
from src.core.models import AccountState, OrderRequest, OrderResult, OrderStatus, Position, Side, SymbolSpec, Tick, TradeMode
from src.core.sl_tp import resolve_sl_tp_points

log = logging.getLogger(__name__)
TIMEFRAMES = {"M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15", "H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4", "D1": "TIMEFRAME_D1"}


class BrokerDataUnavailableError(RuntimeError):
    """A required account, exposure, or margin observation is unavailable."""


class BrokerOutcomeUnknownError(RuntimeError):
    """The broker did not return an order result; do not retry before reconciliation."""


class ExnessMT5Bridge:
    def __init__(self, settings, dry_run: bool | None = None):
        self.s = settings
        self.dry_run = settings.dry_run if dry_run is None else dry_run
        self.mt5 = None
        self._specs: dict[str, SymbolSpec] = {}
        self._resolved: dict[str, str] = {}
        self.converter = CentConverter()
        self.last_ping_ms: int = 0

    def _load_sync(self):
        import MetaTrader5 as mt5
        self.mt5 = mt5
        return mt5

    def resolve_symbol_sync(self, base: str) -> str:
        mt5 = self.mt5 or self._load_sync()
        base_upper = base.upper()
        suffix = self.s.exness_symbol_suffix
        if suffix and base_upper.endswith(suffix.upper()) and len(base_upper) > len(suffix):
            base_upper = base_upper[:-len(suffix)]
        candidates: list[str] = []
        if suffix:
            candidates += [f"{base_upper}{suffix}", f"{base_upper}{suffix.upper()}"]
        candidates += [base_upper, f"{base_upper}m", f"{base_upper}."]
        seen: list[str] = []
        for c in candidates:
            if c not in seen:
                seen.append(c)
        for cand in seen:
            info = mt5.symbol_info(cand)
            if info is not None:
                mt5.symbol_select(cand, True)
                self._resolved[base_upper] = cand
                return cand
        symbols = mt5.symbols_get()
        if symbols:
            for sym in symbols:
                name = sym.name.upper()
                if name.startswith(base_upper) and len(name) - len(base_upper) <= 3:
                    mt5.symbol_select(sym.name, True)
                    self._resolved[base_upper] = sym.name
                    return sym.name
        raise RuntimeError(f"Symbol unavailable for base {base}: tried {seen}, last_error={mt5.last_error()}")

    async def resolve_symbol(self, base: str) -> str:
        key = base.upper()
        suffix = self.s.exness_symbol_suffix or ""
        if suffix and key.endswith(suffix.upper()) and len(key) > len(suffix):
            key = key[:-len(suffix)]
        if key in self._resolved:
            return self._resolved[key]
        return await asyncio.to_thread(self.resolve_symbol_sync, base)

    def _connect_sync(self) -> bool:
        mt5 = self._load_sync()
        kwargs: dict[str, Any] = {"path": self.s.mt5_path, "timeout": self.s.mt5_timeout_ms}
        if self.s.mt5_login:
            kwargs.update({"login": self.s.mt5_login, "password": self.s.mt5_password_plain, "server": self.s.mt5_server or ""})
        max_retries = 3
        last_error = None
        for attempt in range(max_retries):
            ok = mt5.initialize(**kwargs)
            if ok:
                if self.s.mt5_login:
                    ai = mt5.account_info()
                    if ai is None or ai.login != self.s.mt5_login:
                        raise RuntimeError(f"MT5 account identity mismatch expected={self.s.mt5_login} got={ai.login if ai else None}")
                log.info("MT5 connected path=%s login=%s", self.s.mt5_path, self.s.mt5_login)
                return True
            last_error = mt5.last_error()
            log.warning("MT5 initialize attempt %d/%d failed: %s", attempt + 1, max_retries, last_error)
            if attempt < max_retries - 1:
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"MT5 initialize failed after {max_retries} attempts: {last_error}. Verifiez que le terminal MT5 est lance et connecte.")

    async def connect(self) -> bool:
        return await asyncio.to_thread(self._connect_sync)

    async def shutdown(self) -> None:
        if self.mt5:
            await asyncio.to_thread(self.mt5.shutdown)

    def _ping_sync(self) -> int:
        mt5 = self.mt5 or self._load_sync()
        start = time.perf_counter()
        info = mt5.terminal_info()
        elapsed = max(1, int(round((time.perf_counter() - start) * 1000)))
        ping_last = getattr(info, "ping_last", None) if info is not None else None
        if ping_last:
            elapsed = max(1, int(ping_last) // 1000)
        self.last_ping_ms = elapsed
        return elapsed

    async def ping(self) -> int:
        try:
            return await asyncio.to_thread(self._ping_sync)
        except Exception:
            return self.last_ping_ms

    def _account_sync(self) -> AccountState:
        mt5 = self.mt5 or self._load_sync()
        ai = mt5.account_info()
        if ai is None:
            raise BrokerDataUnavailableError(f"account_info unavailable: {mt5.last_error()}")
        mode = TradeMode.DEMO if ai.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO else TradeMode.REAL if ai.trade_mode == mt5.ACCOUNT_TRADE_MODE_REAL else TradeMode.UNKNOWN
        server_is_cent = "cent" in (ai.server or "").lower()
        is_cent = is_cent_currency(ai.currency) or (server_is_cent and mode == TradeMode.REAL and is_cent_currency(ai.currency))
        self.converter = CentConverter(ai.currency, cent_mode=is_cent)
        acct = AccountState(login=ai.login, server=ai.server, currency=ai.currency, trade_mode=mode, balance=float(ai.balance), equity=float(ai.equity), margin=float(ai.margin), margin_free=float(ai.margin_free), profit=float(ai.profit), is_cent=is_cent, connected=True)
        return acct

    async def account(self) -> AccountState:
        return await asyncio.to_thread(self._account_sync)

    async def _enforce_real_trading_lock(self) -> None:
        if self.dry_run:
            return
        account = await self.account()
        if not account.connected:
            raise BrokerDataUnavailableError("account unavailable before order")
        if account.trade_mode not in (TradeMode.DEMO, TradeMode.REAL):
            raise PermissionError("account trade mode unknown")
        if account.trade_mode == TradeMode.REAL:
            if account.is_cent:
                if not self.s.allow_real_cent_trading:
                    raise PermissionError("real cent trading is disabled")
            elif not self.s.allow_live_trading:
                raise PermissionError("live trading is disabled")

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
        return await asyncio.to_thread(self._spec_sync, resolved)

    def _tick_sync(self, symbol: str) -> Tick:
        mt5 = self.mt5 or self._load_sync()
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            raise RuntimeError(f"tick failed {symbol} {mt5.last_error()}")
        spec = self._specs.get(symbol)
        point = spec.point if spec and spec.point else 0.00001
        return Tick(symbol=symbol, bid=float(tick.bid), ask=float(tick.ask), time=int(tick.time), point=point)

    async def tick(self, base_symbol: str) -> Tick:
        resolved = await self.resolve_symbol(base_symbol)
        if resolved not in self._specs:
            await self.spec(base_symbol)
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
            if raw is None:
                raise BrokerDataUnavailableError(f"positions_get unavailable: {mt5.last_error()}")
            out = []
            for p in raw:
                out.append(Position(ticket=int(p.ticket), symbol=p.symbol, side="BUY" if p.type == mt5.POSITION_TYPE_BUY else "SELL", volume=float(p.volume), price_open=float(p.price_open), sl=float(p.sl), tp=float(p.tp), profit=float(p.profit), magic=int(p.magic), comment=p.comment or "", time=int(getattr(p, "time", 0) or 0)))
            return out
        return await asyncio.to_thread(_pos)

    @staticmethod
    def _order_result(mt5, result, requested_volume: float) -> OrderResult:
        retcode = int(result.retcode)
        volume = float(getattr(result, "volume", 0.0) or 0.0)
        if retcode == mt5.TRADE_RETCODE_DONE and volume > 0:
            status, ok, reconciliation_required = OrderStatus.FILLED, True, False
        elif retcode == mt5.TRADE_RETCODE_DONE:
            status, ok, reconciliation_required = OrderStatus.ACCEPTED, False, True
        elif retcode == mt5.TRADE_RETCODE_DONE_PARTIAL:
            status, ok, reconciliation_required = OrderStatus.PARTIAL, False, True
        elif retcode == mt5.TRADE_RETCODE_PLACED:
            status, ok, reconciliation_required = OrderStatus.PENDING, False, True
            volume = 0.0
        elif retcode in {
            getattr(mt5, "TRADE_RETCODE_TIMEOUT", 10012),
            getattr(mt5, "TRADE_RETCODE_REQUEUE", 10025),
            getattr(mt5, "TRADE_RETCODE_CONNECTION", 10031),
        }:
            status, ok, reconciliation_required = OrderStatus.PENDING, False, True
            volume = 0.0
        else:
            status, ok, reconciliation_required = OrderStatus.FAILED, False, False
            volume = 0.0
        return OrderResult(
            ok=ok,
            retcode=retcode,
            ticket=int(getattr(result, "order", 0) or 0),
            deal=int(getattr(result, "deal", 0) or 0),
            volume=volume,
            price=float(getattr(result, "price", 0.0) or 0.0),
            message=str(getattr(result, "comment", "") or ""),
            raw=result,
            status=status,
            requested_volume=float(requested_volume),
            filled_volume=volume,
            reconciliation_required=reconciliation_required,
        )

    def _build_request_sync(self, req: OrderRequest, resolved: str):
        mt5 = self.mt5 or self._load_sync()
        if mt5.account_info() is None:
            raise BrokerDataUnavailableError(f"account_info unavailable before order: {mt5.last_error()}")
        if mt5.positions_get() is None:
            raise BrokerDataUnavailableError(f"positions_get unavailable before order: {mt5.last_error()}")
        spec = self._specs.get(resolved) or self._spec_sync(resolved)
        tick = self._tick_sync(resolved)
        entry = tick.ask if req.side == Side.BUY else tick.bid
        sl_pts, tp_pts = resolve_sl_tp_points(req.symbol, req.stop_loss_points, req.take_profit_points, settings=self.s)
        sl, tp = sl_tp_prices(req.side.value, entry, sl_pts, tp_pts, spec)
        vol, status = normalize_volume(req.volume, spec.volume_min, spec.volume_max, spec.volume_step)
        if status == "below_min":
            raise ValueError(f"volume {req.volume} below_min {spec.volume_min}")
        request = {"action": mt5.TRADE_ACTION_DEAL, "symbol": resolved, "volume": vol, "type": mt5.ORDER_TYPE_BUY if req.side == Side.BUY else mt5.ORDER_TYPE_SELL, "price": normalize_price(entry, spec.digits), "sl": sl, "tp": tp, "deviation": 20, "magic": int(req.magic), "comment": req.comment[:30], "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling_mode(mt5, spec.filling_mode_mask)}
        check = mt5.order_check(request)
        if check is None:
            raise RuntimeError(f"order_check failed {mt5.last_error()}")
        if check.retcode != 0:
            raise RuntimeError(f"order_check rejected retcode={check.retcode} comment={check.comment}")
        margin = mt5.order_calc_margin(
            request["type"],
            request["symbol"],
            request["volume"],
            request["price"],
        )
        try:
            margin = float(margin)
        except (TypeError, ValueError) as exc:
            raise BrokerDataUnavailableError("order_calc_margin returned no usable margin") from exc
        if not math.isfinite(margin) or margin <= 0:
            raise BrokerDataUnavailableError(f"order_calc_margin returned invalid margin: {margin}")
        return request, margin, spec

    async def open_position(self, req: OrderRequest) -> OrderResult:
        resolved = await self.resolve_symbol(req.symbol)
        await self.spec(req.symbol)
        if self.dry_run:
            tick = await self.tick(req.symbol)
            price = tick.ask if req.side == Side.BUY else tick.bid
            return OrderResult(ok=True, retcode=10009, ticket=999001, volume=req.volume, price=price, message="DRY_RUN simulated fill", dry_run=True, status=OrderStatus.FILLED, requested_volume=req.volume, filled_volume=req.volume)
        await self._enforce_real_trading_lock()
        def _send():
            mt5 = self.mt5 or self._load_sync()
            request, margin, spec = self._build_request_sync(req, resolved)
            result = mt5.order_send(request)
            if result is None:
                raise BrokerOutcomeUnknownError(f"order_send outcome unknown; reconcile broker state before retry: {mt5.last_error()}")
            return self._order_result(mt5, result, float(request["volume"]))
        return await asyncio.to_thread(_send)

    async def modify_position(self, ticket: int, sl: float, tp: float, symbol: str) -> OrderResult:
        resolved = await self.resolve_symbol(symbol)
        spec = await self.spec(symbol)
        if self.dry_run:
            return OrderResult(ok=True, retcode=10009, ticket=ticket, message="DRY_RUN modify", dry_run=True)
        await self._enforce_real_trading_lock()
        def _mod():
            mt5 = self.mt5 or self._load_sync()
            found = mt5.positions_get(ticket=int(ticket))
            if found is None:
                raise BrokerDataUnavailableError(f"positions_get(ticket={ticket}) unavailable: {mt5.last_error()}")
            if not found:
                return OrderResult(ok=False, retcode=1, ticket=int(ticket), message="position_not_found")
            pos = found[0]
            side = "BUY" if pos.type == mt5.POSITION_TYPE_BUY else "SELL"
            tick_now = mt5.symbol_info_tick(resolved)
            if tick_now is not None:
                reference = float(tick_now.bid) if side == "BUY" else float(tick_now.ask)
            else:
                reference = float(pos.price_open)
            errors = validate_levels(side, reference, float(sl) if sl and sl > 0 else None, float(tp) if tp and tp > 0 else None, spec)
            if errors:
                return OrderResult(ok=False, retcode=1, ticket=int(ticket), message=";".join(errors))
            nsl = normalize_price(float(sl), spec.digits) if sl and sl > 0 else 0.0
            ntp = normalize_price(float(tp), spec.digits) if tp and tp > 0 else 0.0
            request = {"action": mt5.TRADE_ACTION_SLTP, "position": int(ticket), "symbol": resolved, "sl": nsl, "tp": ntp, "magic": int(self.s.magic_number)}
            check = mt5.order_check(request)
            if check is None:
                raise RuntimeError(f"order_check failed {mt5.last_error()}")
            if check.retcode != 0:
                return OrderResult(ok=False, retcode=int(check.retcode), ticket=int(ticket), message=f"order_check:{check.comment}")
            result = mt5.order_send(request)
            if result is None:
                raise BrokerOutcomeUnknownError(
                    f"modify order_send outcome unknown; reconcile broker state before retry: {mt5.last_error()}"
                )
            requested_volume = float(getattr(pos, "volume", 0.0) or 0.0)
            result_volume = float(getattr(result, "volume", 0.0) or 0.0)
            if result.retcode == mt5.TRADE_RETCODE_DONE and result_volume <= 0:
                return OrderResult(
                    ok=True,
                    retcode=int(result.retcode),
                    ticket=int(ticket),
                    message=str(getattr(result, "comment", "") or ""),
                    status=OrderStatus.ACCEPTED,
                    requested_volume=requested_volume,
                )
            classified = self._order_result(mt5, result, requested_volume)
            classified.ticket = int(ticket)
            return classified
        return await asyncio.to_thread(_mod)

    async def deals_count_since(self, epoch_from: float) -> dict | None:
        if self.dry_run:
            return {"total_entry": 0, "bot_entry": 0}
        if not epoch_from or float(epoch_from) <= 0:
            epoch_from = time.time() - 86400

        def _count():
            mt5 = self.mt5 or self._load_sync()
            try:
                date_from = datetime.fromtimestamp(max(float(epoch_from) - 172800, 0), tz=timezone.utc)
                date_to = datetime.now(timezone.utc)
                deals = mt5.history_deals_get(date_from, date_to)
                if deals is None:
                    return None
                total = 0
                bot = 0
                for deal in deals:
                    # Ne compter que les deals de marche (BUY/SELL) : les operations de
                    # balance (depot/retrait/credit) ont aussi entry=IN et gonflaient le compteur.
                    if int(deal.type) not in DEAL_TRADE_TYPES:
                        continue
                    if int(deal.entry) != DEAL_ENTRY_IN or int(deal.time) < int(epoch_from):
                        continue
                    total += 1
                    if int(deal.magic) == int(self.s.magic_number):
                        bot += 1
                return {"total_entry": total, "bot_entry": bot}
            except Exception as e:
                log.warning("deals_count_since unavailable: %s", e)
                return None

        DEAL_ENTRY_IN = 0
        DEAL_TRADE_TYPES = (0, 1)  # mt5.DEAL_TYPE_BUY, mt5.DEAL_TYPE_SELL
        return await asyncio.to_thread(_count)

    async def close_position(self, pos: Position) -> OrderResult:
        if self.dry_run:
            return OrderResult(ok=True, retcode=10009, ticket=pos.ticket, volume=pos.volume, message="DRY_RUN close", dry_run=True, status=OrderStatus.FILLED, requested_volume=pos.volume, filled_volume=pos.volume)
        resolved = pos.symbol
        spec = await self.spec(pos.symbol)
        tick = await self.tick(pos.symbol)
        def _close():
            mt5 = self.mt5 or self._load_sync()
            is_buy = pos.side.upper() == "BUY"
            request = {"action": mt5.TRADE_ACTION_DEAL, "position": int(pos.ticket), "symbol": resolved, "volume": float(pos.volume), "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY, "price": normalize_price(tick.bid if is_buy else tick.ask, spec.digits), "deviation": 20, "magic": int(self.s.magic_number), "comment": "close MARKETSUPERBOT", "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling_mode(mt5, spec.filling_mode_mask)}
            result = mt5.order_send(request)
            if result is None:
                raise BrokerOutcomeUnknownError(f"close order_send outcome unknown; reconcile broker state before retry: {mt5.last_error()}")
            return self._order_result(mt5, result, float(pos.volume))
        return await asyncio.to_thread(_close)

    async def history_deals(self, days: int = 1):
        def _hist():
            mt5 = self.mt5 or self._load_sync()
            import datetime as dt
            now = dt.datetime.now(dt.timezone.utc)
            start = now - dt.timedelta(days=days)
            deals = mt5.history_deals_get(start, now)
            return deals
        return await asyncio.to_thread(_hist)

    async def calc_margin(self, req: OrderRequest) -> float:
        resolved = await self.resolve_symbol(req.symbol)
        await self.spec(req.symbol)
        def _calc():
            self.mt5 or self._load_sync()
            request, margin, _ = self._build_request_sync(req, resolved)
            return margin
        return await asyncio.to_thread(_calc)
