import argparse
import asyncio
import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from src.brokers.paper import ReproduciblePaperBroker
from src.core.models import OrderRequest, Side


_OHLC_COLUMNS = {"open", "high", "low", "close"}


def _parse_timestamp(value: str) -> float:
    try:
        timestamp = float(value)
    except ValueError:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        timestamp = parsed.astimezone(timezone.utc).timestamp()
    if not math.isfinite(timestamp):
        raise ValueError(f"Invalid timestamp: {value}")
    return timestamp


def load_replay_csv(path: str | Path) -> list[dict]:
    """Load sorted mid ticks or OHLC bars; optional signal fields are acted on at the open."""
    events: list[dict] = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError("Replay CSV has no header")
        fields = {name.strip().lower() for name in reader.fieldnames if name}
        required = {"timestamp", "symbol"}
        if not required.issubset(fields) or not ({"mid"} <= fields or _OHLC_COLUMNS.issubset(fields)):
            raise ValueError("Replay CSV needs timestamp,symbol and either mid or open,high,low,close columns")

        previous_timestamp = -math.inf
        sequence = 0
        for raw in reader:
            row = {str(key).strip().lower(): (value or "").strip() for key, value in raw.items() if key}
            try:
                timestamp = _parse_timestamp(row["timestamp"])
                symbol = row["symbol"].upper()
                spread = int(row["spread_points"]) if row.get("spread_points") else None
                signal = row.get("signal", "").upper()
                if signal not in {"", "BUY", "SELL"}:
                    raise ValueError(f"Unsupported signal {signal!r}; use BUY, SELL or empty")
                if not symbol or (spread is not None and spread < 0):
                    raise ValueError("Symbol must be present and spread_points must be non-negative")
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"Invalid replay CSV row: {raw}") from exc

            if timestamp < previous_timestamp:
                raise ValueError("Replay CSV timestamps must be chronological")
            previous_timestamp = timestamp
            is_ohlc = _OHLC_COLUMNS.issubset(row) and all(row[name] for name in _OHLC_COLUMNS)
            if is_ohlc:
                try:
                    prices = {name: float(row[name]) for name in _OHLC_COLUMNS}
                except ValueError as exc:
                    raise ValueError(f"Invalid OHLC values in row: {raw}") from exc
                if any(not math.isfinite(price) or price <= 0 for price in prices.values()):
                    raise ValueError(f"OHLC prices must be finite and positive: {raw}")
                if prices["high"] < max(prices["open"], prices["close"], prices["low"]):
                    raise ValueError(f"OHLC high is inconsistent: {raw}")
                if prices["low"] > min(prices["open"], prices["close"], prices["high"]):
                    raise ValueError(f"OHLC low is inconsistent: {raw}")
                points = [("open", prices["open"]), ("low", prices["low"]), ("high", prices["high"]), ("close", prices["close"])]
            else:
                try:
                    mid = float(row["mid"])
                except (KeyError, ValueError) as exc:
                    raise ValueError(f"Expected a mid tick or complete OHLC bar: {raw}") from exc
                if not math.isfinite(mid) or mid <= 0:
                    raise ValueError(f"Tick mid must be finite and positive: {raw}")
                points = [("tick", mid)]

            for phase, (label, mid) in enumerate(points):
                event = {
                    "timestamp": timestamp,
                    "symbol": symbol,
                    "mid": mid,
                    "spread_points": spread,
                    "_phase": phase,
                    "_sequence": sequence,
                    "_label": label,
                }
                if phase == 0 and signal:
                    trade_parameters = {
                        "volume": float(row["volume"]) if row.get("volume") else None,
                        "stop_loss_points": float(row["stop_loss_points"]) if row.get("stop_loss_points") else None,
                        "take_profit_points": float(row["take_profit_points"]) if row.get("take_profit_points") else None,
                    }
                    if any(value is not None and (not math.isfinite(value) or value <= 0) for value in trade_parameters.values()):
                        raise ValueError(f"Signal parameters must be finite and positive: {raw}")
                    event.update(
                        signal=signal,
                        **trade_parameters,
                    )
                events.append(event)
                sequence += 1

    if not events:
        raise ValueError("Replay CSV has no market data")
    events.sort(key=lambda event: (event["timestamp"], event["_phase"], event["_sequence"]))
    return events


def _snapshot(broker: ReproduciblePaperBroker, timestamp: float, state: dict) -> None:
    equity = broker.equity()
    state["peak_equity"] = max(state["peak_equity"], equity)
    drawdown = max(state["peak_equity"] - equity, 0.0)
    drawdown_pct = drawdown / state["peak_equity"] * 100 if state["peak_equity"] > 0 else 0.0
    exposure = broker.gross_exposure()
    state["max_equity"] = max(state["max_equity"], equity)
    state["max_drawdown"] = max(state["max_drawdown"], drawdown)
    state["max_drawdown_pct"] = max(state["max_drawdown_pct"], drawdown_pct)
    state["max_gross_exposure"] = max(state["max_gross_exposure"], exposure)
    state["equity_points"].append({"timestamp": timestamp, "equity": equity, "gross_exposure": exposure})


async def run_replay(
    market_csv: str | Path,
    trades_out: str | Path,
    initial_balance: float = 10000.0,
    commission_bps: float = 1.0,
    slippage_points: int = 1,
    default_spread_points: int = 15,
    default_volume: float = 0.01,
    default_stop_loss_points: float = 150,
    default_take_profit_points: float = 300,
    source_name: str | None = None,
    source_url: str | list[str] | None = None,
) -> dict:
    numeric_options = {
        "initial_balance": initial_balance,
        "commission_bps": commission_bps,
        "default_volume": default_volume,
        "default_stop_loss_points": default_stop_loss_points,
        "default_take_profit_points": default_take_profit_points,
        "slippage_points": slippage_points,
        "default_spread_points": default_spread_points,
    }
    if any(not math.isfinite(value) for value in numeric_options.values()):
        raise ValueError("Replay numeric options must be finite")
    if initial_balance <= 0 or commission_bps < 0 or default_volume <= 0:
        raise ValueError("Initial balance and default volume must be positive; commission cannot be negative")
    if default_stop_loss_points <= 0 or default_take_profit_points <= 0:
        raise ValueError("Default stop-loss and take-profit distances must be positive")
    if slippage_points < 0 or default_spread_points < 0:
        raise ValueError("Spread and slippage points cannot be negative")

    events = load_replay_csv(market_csv)
    output_path = Path(trades_out)
    if output_path.exists():
        raise FileExistsError(f"Refusing to append to existing trade journal: {output_path}")
    broker = ReproduciblePaperBroker(
        initial_balance=initial_balance,
        ticks=events,
        commission_bps=commission_bps,
        slippage_points=slippage_points,
        spread_points=default_spread_points,
        record_path=str(output_path),
        data_source="csv_replay",
    )
    state = {
        "peak_equity": initial_balance,
        "max_equity": initial_balance,
        "max_drawdown": 0.0,
        "max_drawdown_pct": 0.0,
        "max_gross_exposure": 0.0,
        "equity_points": [],
    }

    for event in events:
        symbol = event["symbol"]
        await broker.tick(symbol)
        if event.get("signal"):
            if any(position.symbol == (symbol[:-1] if symbol.endswith(("C", "M")) else symbol) for position in broker.positions_list):
                broker._append_record({
                    "event": "reject",
                    "reason": "position_already_open",
                    "symbol": symbol,
                    "timestamp": event["timestamp"],
                })
            else:
                request = OrderRequest(
                    symbol=symbol,
                    side=Side(event["signal"]),
                    volume=event.get("volume") or default_volume,
                    stop_loss_points=event.get("stop_loss_points") or default_stop_loss_points,
                    take_profit_points=event.get("take_profit_points") or default_take_profit_points,
                    comment="historical replay",
                    planned_stop_loss=(
                        (event.get("stop_loss_points") or default_stop_loss_points)
                        * broker.specs[(symbol[:-1] if symbol.endswith(("C", "M")) else symbol)].trade_tick_value
                        * (event.get("volume") or default_volume)
                    ),
                )
                await broker.open_position(request)
        _snapshot(broker, event["timestamp"], state)

    for position in list(broker.positions_list):
        await broker.close_position(position, reason="end_of_data")
        _snapshot(broker, events[-1]["timestamp"], state)

    closes = [deal for deal in broker.deals if deal.get("event") == "close"]
    opens = [deal for deal in broker.deals if deal.get("event") == "open"]
    rejects = [deal for deal in broker.deals if deal.get("event") == "reject"]
    final_equity = broker.equity()
    report = {
        "data": {
            "path": str(Path(market_csv)),
            "source_name": source_name or "local CSV; provenance not independently verified",
            "source_url": source_url,
            "symbols": sorted({event["symbol"] for event in events}),
            "events": len(events),
            "time_start_utc": datetime.fromtimestamp(events[0]["timestamp"], timezone.utc).isoformat(),
            "time_end_utc": datetime.fromtimestamp(events[-1]["timestamp"], timezone.utc).isoformat(),
            "ohlc_path": "open-low-high-close; deterministic bar expansion, not intrabar quote data",
        },
        "assumptions": {
            "initial_balance": initial_balance,
            "commission_bps_per_side": commission_bps,
            "slippage_points_per_fill": slippage_points,
            "default_spread_points": default_spread_points,
            "signals": "explicit BUY/SELL CSV field; no strategy is inferred",
            "financing_or_swap_included": False,
        },
        "performance": {
            "opening_fills": len(opens),
            "closed_trades": len(closes),
            "rejected_orders": len(rejects),
            "net_pnl": final_equity - initial_balance,
            "realized_net_pnl": broker.realized_pnl,
            "commission_paid": broker.commission_paid,
            "final_equity": final_equity,
            "max_equity": state["max_equity"],
            "max_drawdown": state["max_drawdown"],
            "max_drawdown_pct": state["max_drawdown_pct"],
            "max_gross_exposure": state["max_gross_exposure"],
            "max_exposure_to_initial_equity": state["max_gross_exposure"] / initial_balance if initial_balance else None,
            "max_realized_loss_to_planned_stop_ratio": max(
                (float(deal["actual_loss_to_planned_stop_ratio"]) for deal in closes if deal.get("actual_loss_to_planned_stop_ratio") is not None),
                default=None,
            ),
            "equity_points": state["equity_points"],
        },
        "journal": str(output_path),
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay local timestamped ticks/OHLC as paper trades; never connects to a broker.")
    parser.add_argument("--csv", required=True, help="Chronological CSV containing timestamp,symbol,mid or OHLC columns")
    parser.add_argument("--trades-out", required=True, help="New JSONL journal path (existing files are not overwritten)")
    parser.add_argument("--report-out", help="Optional JSON summary path")
    parser.add_argument("--initial-balance", type=float, default=10000.0)
    parser.add_argument("--commission-bps", type=float, default=1.0)
    parser.add_argument("--slippage-points", type=int, default=1)
    parser.add_argument("--spread-points", type=int, default=15)
    parser.add_argument("--volume", type=float, default=0.01)
    parser.add_argument("--stop-loss-points", type=float, default=150.0)
    parser.add_argument("--take-profit-points", type=float, default=300.0)
    parser.add_argument("--source-name", help="Human-readable provenance recorded in the report")
    parser.add_argument("--source-url", action="append", help="Public dataset URL to record (repeat for multiple sources)")
    args = parser.parse_args()
    report_path = Path(args.report_out) if args.report_out else None
    if report_path and report_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing report: {report_path}")
    if report_path and report_path.resolve() == Path(args.trades_out).resolve():
        raise ValueError("Trade journal and report paths must be different")
    report = asyncio.run(
        run_replay(
            args.csv,
            args.trades_out,
            initial_balance=args.initial_balance,
            commission_bps=args.commission_bps,
            slippage_points=args.slippage_points,
            default_spread_points=args.spread_points,
            default_volume=args.volume,
            default_stop_loss_points=args.stop_loss_points,
            default_take_profit_points=args.take_profit_points,
            source_name=args.source_name,
            source_url=args.source_url,
        )
    )
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
