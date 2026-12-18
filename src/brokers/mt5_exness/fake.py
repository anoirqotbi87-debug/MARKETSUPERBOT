import random
import time

from src.brokers.mt5_exness.normalize import sl_tp_prices, validate_levels
from src.core.models import AccountState, OrderResult, OrderStatus, Position, Side, SymbolSpec, Tick, TradeMode
from src.core.sl_tp import resolve_sl_tp_points
from src.core.config import get_settings


class FakeBroker:
    """Flow-only synthetic broker: random ticks, no commission/slippage/persistence.

    Use only for unit and API lifecycle tests. Use ReproduciblePaperBroker for
    repeatable paper fills and performance records.
    """
    def __init__(self, balance=10000.0, currency="USC", is_cent=True, mode=TradeMode.DEMO):
        self.balance = balance
        self.currency = currency
        self.is_cent = is_cent
        self.mode = mode
        self.positions_list: list[Position] = []
        self.deals: list[dict] = []
        self.next_ticket = 1001
        self.last_ping_ms = 1
        self.prices = {"EURUSDc": 1.0850, "XAUUSDc": 2650.0, "BTCUSDc": 97000.0, "US30c": 44000.0, "EURUSD": 1.0850, "XAUUSD": 2650.0, "BTCUSD": 97000.0}
        self.specs = {
            "EURUSDc": SymbolSpec(symbol="EURUSDc", base_symbol="EURUSD", digits=5, point=0.00001, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100000, stops_level=20, spread_points=15, trade_tick_value=1.0, trade_tick_size=0.00001),
            "EURUSD": SymbolSpec(symbol="EURUSD", base_symbol="EURUSD", digits=5, point=0.00001, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100000, stops_level=20, spread_points=15, trade_tick_value=1.0, trade_tick_size=0.00001),
            "XAUUSDc": SymbolSpec(symbol="XAUUSDc", base_symbol="XAUUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100, stops_level=30, spread_points=25, trade_tick_value=1.0, trade_tick_size=0.01),
            "XAUUSD": SymbolSpec(symbol="XAUUSD", base_symbol="XAUUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100, stops_level=30, spread_points=25, trade_tick_value=1.0, trade_tick_size=0.01),
            "BTCUSDc": SymbolSpec(symbol="BTCUSDc", base_symbol="BTCUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=1, stops_level=100, spread_points=120, trade_tick_value=1.0, trade_tick_size=0.01),
        }

    async def ping(self) -> int:
        return self.last_ping_ms

    async def resolve_symbol(self, base: str) -> str:
        b = base.upper()
        if b in self.prices:
            return b
        if b + "c" in self.prices:
            return b + "c"
        return b + "c"

    async def spec(self, base: str) -> SymbolSpec:
        resolved = await self.resolve_symbol(base)
        if resolved in self.specs:
            return self.specs[resolved]
        sp = SymbolSpec(symbol=resolved, base_symbol=resolved, digits=5, point=0.00001, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100000, stops_level=20, spread_points=20, trade_tick_value=1.0, trade_tick_size=0.00001)
        self.specs[resolved] = sp
        return sp

    async def tick(self, base: str) -> Tick:
        resolved = await self.resolve_symbol(base)
        mid = self.prices.get(resolved, 1.0850)
        mid = mid * (1 + random.uniform(-0.0002, 0.0002))
        self.prices[resolved] = mid
        spec = await self.spec(base)
        sp = spec.point * spec.spread_points
        return Tick(symbol=resolved, bid=mid - sp / 2, ask=mid + sp / 2, time=0, point=spec.point)

    async def account(self) -> AccountState:
        profit = sum(p.profit for p in self.positions_list)
        return AccountState(login=123456, server="Exness-MT5RealCent" if self.is_cent else "Exness-MT5Trial", currency=self.currency, trade_mode=self.mode, balance=self.balance, equity=self.balance + profit, margin=100.0, margin_free=self.balance - 100.0, profit=profit, is_cent=self.is_cent, connected=True)

    async def positions(self):
        return list(self.positions_list)

    async def open_position(self, req) -> OrderResult:
        tick = await self.tick(req.symbol)
        price = tick.ask if req.side == Side.BUY else tick.bid
        spec = await self.spec(req.symbol)
        sl_pts, tp_pts = resolve_sl_tp_points(req.symbol, req.stop_loss_points, req.take_profit_points, settings=get_settings())
        sl, tp = sl_tp_prices(req.side.value, price, sl_pts, tp_pts, spec)
        ticket = self.next_ticket
        self.next_ticket += 1
        resolved = await self.resolve_symbol(req.symbol)
        self.positions_list.append(Position(ticket=ticket, symbol=resolved, side=req.side.value, volume=req.volume, price_open=price, sl=sl, tp=tp, magic=req.magic, comment=req.comment, time=0))
        self.deals.append({"ticket": ticket, "entry": "IN", "magic": int(req.magic or 0), "time": int(time.time())})
        return OrderResult(ok=True, retcode=10009, ticket=ticket, volume=req.volume, price=price, message="FAKE fill", status=OrderStatus.FILLED, requested_volume=req.volume, filled_volume=req.volume)

    async def modify_position(self, ticket, sl, tp, symbol):
        spec = await self.spec(symbol)
        tick = await self.tick(symbol)
        for p in self.positions_list:
            if p.ticket == ticket:
                reference = tick.bid if str(p.side).upper() == "BUY" else tick.ask
                errors = validate_levels(p.side, reference, float(sl) if sl and sl > 0 else None, float(tp) if tp and tp > 0 else None, spec)
                if errors:
                    return OrderResult(ok=False, retcode=1, ticket=ticket, message=";".join(errors))
                if sl and sl > 0:
                    p.sl = float(sl)
                if tp and tp > 0:
                    p.tp = float(tp)
                return OrderResult(ok=True, retcode=10009, ticket=ticket, status=OrderStatus.ACCEPTED)
        return OrderResult(ok=False, retcode=1, ticket=ticket, message="not found")

    async def deals_count_since(self, epoch_from: float) -> dict:
        bot_magic = int(get_settings().magic_number)
        total = 0
        bot = 0
        for deal in self.deals:
            if deal.get("entry") != "IN" or int(deal.get("time", 0)) < int(epoch_from):
                continue
            total += 1
            if int(deal.get("magic", 0)) == bot_magic:
                bot += 1
        return {"total_entry": total, "bot_entry": bot}

    async def close_position(self, pos: Position) -> OrderResult:
        self.deals.append({"ticket": pos.ticket, "entry": "OUT", "magic": int(pos.magic or 0), "time": int(time.time())})
        self.positions_list = [p for p in self.positions_list if p.ticket != pos.ticket]
        return OrderResult(ok=True, retcode=10009, ticket=pos.ticket, volume=pos.volume, message="FAKE close", status=OrderStatus.FILLED, requested_volume=pos.volume, filled_volume=pos.volume)

    async def calc_margin(self, req):
        return req.volume * 100.0

    async def rates(self, base, timeframe=None, count=300):
        import numpy as np
        import pandas as pd
        rng = np.random.default_rng(42)
        closes = 1.085 + np.cumsum(rng.normal(0, 0.0005, count))
        df = pd.DataFrame({"time": pd.date_range("2026-01-01", periods=count, freq="5min", tz="UTC"), "open": closes, "high": closes + 0.001, "low": closes - 0.001, "close": closes + rng.normal(0, 0.0002, count), "tick_volume": rng.integers(100, 1000, count), "spread": 15, "real_volume": 0})
        return df

    async def history_deals(self, days=1):
        return []
