import random
from src.core.models import AccountState, OrderResult, Position, Side, SymbolSpec, Tick, TradeMode


class FakeBroker:
    def __init__(self, balance=10000.0, currency="USC", is_cent=True, mode=TradeMode.DEMO):
        self.balance = balance
        self.currency = currency
        self.is_cent = is_cent
        self.mode = mode
        self.positions_list: list[Position] = []
        self.next_ticket = 1001
        self.prices = {"EURUSDc": 1.0850, "XAUUSDc": 2650.0, "BTCUSDc": 97000.0, "US30c": 44000.0, "EURUSD": 1.0850, "XAUUSD": 2650.0}
        self.specs = {
            "EURUSDc": SymbolSpec(symbol="EURUSDc", base_symbol="EURUSD", digits=5, point=0.00001, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100000, stops_level=20, spread_points=15, trade_tick_value=1.0, trade_tick_size=0.00001),
            "XAUUSDc": SymbolSpec(symbol="XAUUSDc", base_symbol="XAUUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100, stops_level=30, spread_points=25, trade_tick_value=1.0, trade_tick_size=0.01),
        }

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
        sp = (await self.spec(base)).point * (await self.spec(base)).spread_points
        return Tick(symbol=resolved, bid=mid - sp / 2, ask=mid + sp / 2, time=0)

    async def account(self) -> AccountState:
        profit = sum(p.profit for p in self.positions_list)
        return AccountState(login=123456, server="Exness-MT5RealCent", currency=self.currency, trade_mode=self.mode, balance=self.balance, equity=self.balance + profit, margin=100.0, margin_free=self.balance - 100.0, profit=profit, is_cent=self.is_cent, connected=True)

    async def positions(self):
        return list(self.positions_list)

    async def open_position(self, req) -> OrderResult:
        tick = await self.tick(req.symbol)
        price = tick.ask if req.side == Side.BUY else tick.bid
        spec = await self.spec(req.symbol)
        from src.brokers.mt5_exness.normalize import sl_tp_prices
        sl, tp = sl_tp_prices(req.side.value, price, req.stop_loss_points, req.take_profit_points, spec)
        ticket = self.next_ticket
        self.next_ticket += 1
        resolved = await self.resolve_symbol(req.symbol)
        self.positions_list.append(Position(ticket=ticket, symbol=resolved, side=req.side.value, volume=req.volume, price_open=price, sl=sl, tp=tp, magic=req.magic, comment=req.comment))
        return OrderResult(ok=True, retcode=10009, ticket=ticket, volume=req.volume, price=price, message="FAKE fill")

    async def modify_position(self, ticket, sl, tp, symbol):
        for p in self.positions_list:
            if p.ticket == ticket:
                p.sl, p.tp = sl, tp
                return OrderResult(ok=True, retcode=10009, ticket=ticket)
        return OrderResult(ok=False, retcode=1, message="not found")

    async def close_position(self, pos: Position) -> OrderResult:
        self.positions_list = [p for p in self.positions_list if p.ticket != pos.ticket]
        return OrderResult(ok=True, retcode=10009, ticket=pos.ticket, volume=pos.volume, message="FAKE close")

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
