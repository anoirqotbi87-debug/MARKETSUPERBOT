import json
import math
import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from src.core.models import AccountState, OrderRequest, OrderResult, OrderStatus, Position, Side, SymbolSpec, Tick, TradeMode
from src.brokers.mt5_exness.normalize import estimate_pnl_at_price, sl_tp_prices


class ReproduciblePaperBroker:
    """Timestamped, deterministic paper execution. Never connects to a brokerage."""

    def __init__(
        self,
        initial_balance: float = 10000.0,
        ticks: Iterable[dict] | None = None,
        commission_bps: float = 1.0,
        slippage_points: int = 1,
        spread_points: int = 15,
        record_path: str = "runtime/paper-trades.jsonl",
        ticks_csv_path: str | None = None,
        data_source: str | None = None,
    ) -> None:
        self.balance = float(initial_balance)
        self.initial_balance = float(initial_balance)
        self.realized_pnl = 0.0
        self.commission_paid = 0.0
        self.commission_bps = max(float(commission_bps), 0.0)
        self.slippage_points = max(int(slippage_points), 0)
        self.default_spread_points = max(int(spread_points), 0)
        self.record_path = Path(record_path)
        self.record_path.parent.mkdir(parents=True, exist_ok=True)
        if ticks is not None and ticks_csv_path is not None:
            raise ValueError("Provide either ticks or ticks_csv_path, not both")
        self._ticks = list(ticks) if ticks is not None else self.load_ticks_csv(ticks_csv_path) if ticks_csv_path else []
        self.data_source = data_source or (
            "historical_csv" if ticks_csv_path else ("provided_ticks" if ticks is not None else "synthetic_demo")
        )
        self._tick_index = 0
        self._ticks_by_symbol: dict[str, list[dict]] = {}
        self._symbol_tick_indexes: dict[str, int] = {}
        self._last_ticks: dict[str, dict] = {}
        for row in self._ticks:
            symbol = str(row.get("symbol", "EURUSD")).upper()
            symbol = symbol[:-1] if symbol.endswith(("C", "M")) else symbol
            self._ticks_by_symbol.setdefault(symbol, []).append(row)
        self.positions_list: list[Position] = []
        self._open_commissions: dict[int, float] = {}
        self._planned_stop_loss: dict[int, float] = {}
        self.deals: list[dict] = []
        self.next_ticket = 5000001
        self.last_ping_ms = 1
        self.specs = {
            "EURUSD": SymbolSpec(symbol="EURUSD", base_symbol="EURUSD", digits=5, point=0.00001, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100000, stops_level=20, spread_points=15),
            "GBPUSD": SymbolSpec(symbol="GBPUSD", base_symbol="GBPUSD", digits=5, point=0.00001, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100000, stops_level=20, spread_points=15),
            "XAUUSD": SymbolSpec(symbol="XAUUSD", base_symbol="XAUUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=100, stops_level=30, spread_points=25, trade_tick_value=1.0, trade_tick_size=0.01),
            "BTCUSD": SymbolSpec(symbol="BTCUSD", base_symbol="BTCUSD", digits=2, point=0.01, volume_min=0.01, volume_max=50, volume_step=0.01, trade_contract_size=1, stops_level=100, spread_points=120, trade_tick_value=0.01, trade_tick_size=0.01),
        }
        if not self._ticks:
            self._ticks = self._deterministic_ticks("EURUSD", 1.0850)

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def load_ticks_csv(path: str) -> list[dict]:
        """Load a trusted CSV with timestamp,symbol,mid and optional spread_points."""
        rows = []
        with Path(path).open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames or not {"timestamp", "symbol", "mid"}.issubset(reader.fieldnames):
                raise ValueError("Paper tick CSV needs timestamp,symbol,mid columns")
            for row in reader:
                try:
                    raw_time = row["timestamp"].strip()
                    try:
                        timestamp = float(raw_time)
                    except ValueError:
                        parsed = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
                        if parsed.tzinfo is None:
                            parsed = parsed.replace(tzinfo=timezone.utc)
                        timestamp = parsed.astimezone(timezone.utc).timestamp()
                    symbol = row["symbol"].strip().upper()
                    mid = float(row["mid"])
                    spread_points = int(row["spread_points"]) if row.get("spread_points") else None
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Invalid paper tick row: {row}") from exc
                if (
                    not symbol
                    or not math.isfinite(timestamp)
                    or not math.isfinite(mid)
                    or mid <= 0
                    or (spread_points is not None and spread_points < 0)
                ):
                    raise ValueError(f"Invalid paper tick row: {row}")
                rows.append({"timestamp": timestamp, "symbol": symbol, "mid": mid, "spread_points": spread_points})
        if not rows:
            raise ValueError("Paper tick CSV has no records")
        if any(rows[i]["timestamp"] > rows[i + 1]["timestamp"] for i in range(len(rows) - 1)):
            raise ValueError("Paper tick CSV timestamps must be chronological")
        return rows

    def _deterministic_ticks(self, symbol: str, mid: float) -> list[dict]:
        ticks = []
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        price = mid
        for i in range(500):
            drift = 0.00002 * math.sin(i / 17.0) + 0.00001 * math.cos(i / 7.0)
            price += drift
            timestamp = start.timestamp() + i * 300
            ticks.append({"timestamp": timestamp, "symbol": symbol, "mid": price})
        return ticks

    def _append_record(self, record: dict) -> None:
        record = {**record, "data_source": self.data_source, "timestamp": record.get("timestamp") or self._utc_now()}
        with self.record_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")

    async def ping(self) -> int:
        return self.last_ping_ms

    async def resolve_symbol(self, base: str) -> str:
        symbol = base.upper()
        if symbol.endswith("C") or symbol.endswith("M"):
            symbol = symbol[:-1]
        if symbol not in self.specs:
            raise ValueError(f"Paper broker has no instrument specification for {symbol}")
        return symbol

    async def spec(self, base: str) -> SymbolSpec:
        return self.specs[await self.resolve_symbol(base)]

    @staticmethod
    def _spread_points(row: dict, default: int) -> int:
        value = row.get("spread_points")
        return int(default if value is None else value)

    async def advance(self, symbol: str | None = None) -> Tick:
        if not self._ticks:
            raise RuntimeError("No historical ticks configured")
        if symbol is None:
            row = self._ticks[min(self._tick_index, len(self._ticks) - 1)]
            self._tick_index += 1
            resolved = str(row.get("symbol", "EURUSD")).upper()
            resolved = resolved[:-1] if resolved.endswith(("C", "M")) else resolved
            self._symbol_tick_indexes[resolved] = self._symbol_tick_indexes.get(resolved, 0) + 1
        else:
            resolved = await self.resolve_symbol(symbol)
            rows = self._ticks_by_symbol.get(resolved, [])
            if not rows:
                raise ValueError(f"No paper ticks are configured for {resolved}")
            index = self._symbol_tick_indexes.get(resolved, 0)
            row = rows[min(index, len(rows) - 1)]
            self._symbol_tick_indexes[resolved] = index + 1
        spec = self.specs.get(resolved)
        if spec is None:
            raise ValueError(f"Paper broker has no instrument specification for {resolved}")
        mid = float(row["mid"])
        spread_points = self._spread_points(row, spec.spread_points or self.default_spread_points)
        spread = spread_points * spec.point
        tick = Tick(
            symbol=resolved,
            bid=mid - spread / 2,
            ask=mid + spread / 2,
            time=int(row.get("timestamp", 0)),
            point=spec.point,
        )
        self._last_ticks[resolved] = row
        for pos in list(self.positions_list):
            if pos.symbol != resolved:
                continue
            exit_price = tick.bid if pos.side.upper() == "BUY" else tick.ask
            pos.profit = self._unrealized_pnl(pos, exit_price)
            stop_hit = pos.sl > 0 and ((pos.side.upper() == "BUY" and tick.bid <= pos.sl) or (pos.side.upper() == "SELL" and tick.ask >= pos.sl))
            target_hit = pos.tp > 0 and ((pos.side.upper() == "BUY" and tick.bid >= pos.tp) or (pos.side.upper() == "SELL" and tick.ask <= pos.tp))
            if stop_hit or target_hit:
                if stop_hit:
                    is_gap = (
                        (pos.side.upper() == "BUY" and exit_price < pos.sl)
                        or (pos.side.upper() == "SELL" and exit_price > pos.sl)
                    ) and not math.isclose(exit_price, pos.sl, rel_tol=1e-12, abs_tol=1e-12)
                    reason = "stop_loss_gap" if is_gap else "stop_loss"
                else:
                    reason = "take_profit"
                self._append_record({
                    "event": "trigger",
                    "ticket": pos.ticket,
                    "symbol": pos.symbol,
                    "reason": reason,
                    "trigger_level": pos.sl if stop_hit else pos.tp,
                    "fill_reference": tick.bid if pos.side.upper() == "BUY" else tick.ask,
                    "timestamp": tick.time,
                })
                await self.close_position(pos, reason=reason)
        self._append_record({
            "event": "mark_to_market",
            "symbol": resolved,
            "timestamp": datetime.fromtimestamp(tick.time, tz=timezone.utc).isoformat() if tick.time else self._utc_now(),
            "mid": mid,
            "balance": self.balance,
            "equity": self.equity(mid),
            "realized_pnl": self.realized_pnl,
            "commission_paid": self.commission_paid,
        })
        return tick

    async def tick(self, base: str) -> Tick:
        return await self.advance(base)

    async def rates(self, base: str, timeframe: str | None = None, count: int = 300):
        import pandas as pd

        symbol = await self.resolve_symbol(base)
        symbol_rows = self._ticks_by_symbol.get(symbol, [])
        if not symbol_rows:
            raise ValueError(f"No paper ticks are configured for {symbol}")
        index = self._symbol_tick_indexes.get(symbol, 0)
        # Only expose elapsed ticks (up to and including the current one) so
        # strategy/ML features can never read future prices from the CSV.
        end = min(max(index, 1), len(symbol_rows))
        window = max(int(count), 1)
        rows = symbol_rows[max(0, end - window):end]
        spec = self.specs[symbol]
        records = []
        for row in rows:
            mid = float(row["mid"])
            spread = self._spread_points(row, spec.spread_points) * spec.point
            records.append({
                "time": pd.Timestamp(datetime.fromtimestamp(int(row["timestamp"]), tz=timezone.utc)),
                "open": mid,
                "high": mid + spread,
                "low": mid - spread,
                "close": mid,
                "tick_volume": 100,
                "spread": spread / spec.point,
                "real_volume": 0,
            })
        return pd.DataFrame(records)

    async def account(self) -> AccountState:
        unrealized = sum(p.profit for p in self.positions_list)
        equity = self.balance + unrealized
        return AccountState(
            login=None,
            server="PAPER_HISTORICAL_REPLAY" if self.data_source != "synthetic_demo" else "PAPER_SYNTHETIC_DEMO",
            currency="USD",
            trade_mode=TradeMode.DEMO,
            balance=self.balance,
            equity=equity,
            margin=0.0,
            margin_free=equity,
            profit=unrealized,
            is_cent=False,
            connected=True,
        )

    def equity(self, mid: float | None = None) -> float:
        return self.balance + sum(p.profit for p in self.positions_list)

    def gross_exposure(self) -> float:
        exposure = 0.0
        for position in self.positions_list:
            spec = self.specs.get(position.symbol)
            row = self._last_ticks.get(position.symbol)
            mid = float(row["mid"]) if row else position.price_open
            contract_size = spec.trade_contract_size if spec else 0.0
            exposure += abs(position.volume) * contract_size * mid
        return exposure

    def _unrealized_pnl(self, pos: Position, mid: float) -> float:
        spec = self.specs.get(pos.symbol, self.specs["EURUSD"])
        return estimate_pnl_at_price(pos.side, pos.price_open, mid, pos.volume, spec)

    async def open_position(self, req: OrderRequest) -> OrderResult:
        symbol = await self.resolve_symbol(req.symbol)
        spec = self.specs[symbol]
        row = self._last_ticks.get(symbol)
        if row is None:
            symbol_rows = self._ticks_by_symbol.get(symbol, [])
            row = symbol_rows[0] if symbol_rows else None
        if row is None:
            return OrderResult(ok=False, retcode=1, message=f"No paper ticks are configured for {symbol}")
        mid = float(row["mid"])
        spread = self._spread_points(row, spec.spread_points) * spec.point
        slippage = self.slippage_points * spec.point
        fill = mid + spread / 2 + slippage if req.side == Side.BUY else mid - spread / 2 - slippage
        commission = abs(req.volume) * spec.trade_contract_size * mid * self.commission_bps / 10000.0
        if req.volume < spec.volume_min:
            self._append_record({"event": "reject", "reason": "below_min", "symbol": symbol, "timestamp": row.get("timestamp"), "volume": req.volume})
            return OrderResult(ok=False, retcode=1, message="below_min")
        if req.volume > spec.volume_max:
            self._append_record({"event": "reject", "reason": "above_max", "symbol": symbol, "timestamp": row.get("timestamp"), "volume": req.volume})
            return OrderResult(ok=False, retcode=1, message="above_max")
        if fill <= 0:
            self._append_record({"event": "reject", "reason": "invalid_fill", "symbol": symbol, "timestamp": row.get("timestamp")})
            return OrderResult(ok=False, retcode=1, message="invalid_fill")
        ticket = self.next_ticket
        self.next_ticket += 1
        sl, tp = sl_tp_prices(
            req.side.value,
            fill,
            float(req.stop_loss_points or 0.0),
            float(req.take_profit_points or 0.0),
            spec,
        )
        pos = Position(ticket=ticket, symbol=symbol, side=req.side.value, volume=req.volume, price_open=fill, sl=sl if req.stop_loss_points else 0.0, tp=tp if req.take_profit_points else 0.0, magic=req.magic, comment=req.comment, time=int(row.get("timestamp", 0)))
        liquidation_price = mid - spread / 2 if req.side == Side.BUY else mid + spread / 2
        pos.profit = self._unrealized_pnl(pos, liquidation_price)
        self.positions_list.append(pos)
        self._open_commissions[ticket] = commission
        self._planned_stop_loss[ticket] = float(req.planned_stop_loss or 0.0)
        self.balance -= commission
        self.commission_paid += commission
        record = {"event": "open", "ticket": ticket, "symbol": symbol, "side": req.side.value, "volume": req.volume, "fill": fill, "mid": mid, "commission": commission, "planned_risk_amount": req.planned_risk_amount, "planned_stop_loss": req.planned_stop_loss, "timestamp": row.get("timestamp")}
        self.deals.append(record)
        self._append_record(record)
        return OrderResult(ok=True, retcode=10009, ticket=ticket, volume=req.volume, price=fill, message="PAPER fill", dry_run=True, status=OrderStatus.FILLED, requested_volume=req.volume, filled_volume=req.volume)

    async def modify_position(self, ticket: int, sl: float, tp: float, symbol: str) -> OrderResult:
        for pos in self.positions_list:
            if pos.ticket == ticket:
                pos.sl = float(sl) if sl and sl > 0 else 0.0
                pos.tp = float(tp) if tp and tp > 0 else 0.0
                self._append_record({"event": "modify", "ticket": ticket, "symbol": symbol, "sl": pos.sl, "tp": pos.tp})
                return OrderResult(ok=True, retcode=10009, ticket=ticket, dry_run=True, status=OrderStatus.ACCEPTED)
        return OrderResult(ok=False, retcode=1, ticket=ticket, message="not found")

    async def close_position(self, pos: Position, reason: str = "manual") -> OrderResult:
        for existing in list(self.positions_list):
            if existing.ticket != pos.ticket:
                continue
            row = self._last_ticks.get(existing.symbol)
            if row is None:
                return OrderResult(ok=False, retcode=1, ticket=pos.ticket, message=f"No paper ticks are configured for {existing.symbol}")
            mid = float(row["mid"])
            spec = self.specs.get(existing.symbol, self.specs["EURUSD"])
            spread = self._spread_points(row, spec.spread_points) * spec.point
            slippage = self.slippage_points * spec.point
            fill = mid - spread / 2 - slippage if existing.side.upper() == "BUY" else mid + spread / 2 + slippage
            pnl = self._unrealized_pnl(existing, fill)
            commission = abs(existing.volume) * spec.trade_contract_size * mid * self.commission_bps / 10000.0
            open_commission = self._open_commissions.pop(existing.ticket, 0.0)
            net_pnl = pnl - open_commission - commission
            self.balance += pnl - commission
            self.realized_pnl += net_pnl
            self.commission_paid += commission
            self.positions_list.remove(existing)
            planned_stop_loss = self._planned_stop_loss.pop(existing.ticket, 0.0)
            actual_loss = max(-net_pnl, 0.0)
            record = {"event": "close", "reason": reason, "ticket": existing.ticket, "symbol": existing.symbol, "side": existing.side, "volume": existing.volume, "fill": fill, "mid": mid, "gross_pnl": pnl, "commission": commission + open_commission, "net_pnl": net_pnl, "realized_pnl": self.realized_pnl, "planned_stop_loss": planned_stop_loss, "actual_loss_to_planned_stop_ratio": actual_loss / planned_stop_loss if planned_stop_loss > 0 else None, "timestamp": row.get("timestamp")}
            self.deals.append(record)
            self._append_record(record)
            return OrderResult(ok=True, retcode=10009, ticket=existing.ticket, volume=existing.volume, price=fill, message="PAPER close", dry_run=True, status=OrderStatus.FILLED, requested_volume=existing.volume, filled_volume=existing.volume)
        return OrderResult(ok=False, retcode=1, ticket=pos.ticket, message="not found")

    async def close_all_positions(self) -> dict:
        closed = 0
        for pos in list(self.positions_list):
            result = await self.close_position(pos)
            closed += int(result.ok)
        return {"closed": closed}

    async def calc_margin(self, req: OrderRequest) -> float:
        return float(req.volume) * 100.0

    async def positions(self):
        return list(self.positions_list)

    async def deals_count_since(self, epoch_from: float) -> dict:
        total = 0
        for deal in self.deals:
            if deal.get("event") != "open":
                continue
            if float(deal.get("timestamp") or 0) >= float(epoch_from):
                total += 1
        return {"total_entry": total, "bot_entry": total}

    async def history_deals(self, days: int = 1):
        return [dict(d) for d in self.deals]
