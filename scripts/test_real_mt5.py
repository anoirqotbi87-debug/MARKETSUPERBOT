import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.config import get_settings
from src.core.models import OrderRequest, Side


async def main() -> int:
    p = argparse.ArgumentParser(description="Test reel MT5 Exness garde: dry-run par defaut, --live exige confirmations")
    p.add_argument("--live", action="store_true", help="Executer un vrai ordre micro-lot (Demo prioritaire)")
    p.add_argument("--confirm", default="", help="Taper EXECUTE_DEMO ou EXECUTE_REAL_CENT")
    p.add_argument("--symbol", default="EURUSD")
    args = p.parse_args()
    s = get_settings()
    os.environ.setdefault("USE_FAKE_BROKER", "0")
    if not args.live:
        print("DRY-RUN par defaut: aucun ordre reel envoye. Relancer avec --live --confirm EXECUTE_DEMO (compte demo) apres connexion MT5.")
        print(f"MT5_PATH={s.mt5_path} suffix={s.exness_symbol_suffix} dry_run={s.dry_run} allow_live={s.allow_live_trading} allow_real_cent={s.allow_real_cent_trading}")
        return 0
    from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
    from src.core.events import EventBus
    from src.core.state import AppState
    from src.main import BotOrchestrator
    bridge = ExnessMT5Bridge(s, dry_run=False)
    print("Connexion MT5 (terminal doit etre ouvert et connecte)...")
    await bridge.connect()
    acct = await bridge.account()
    print(f"Account login={acct.login} server={acct.server} currency={acct.currency} mode={acct.trade_mode.value} cent={acct.is_cent} balance_raw={acct.balance}")
    is_real = acct.trade_mode.value == "REAL"
    if is_real:
        if args.confirm != "EXECUTE_REAL_CENT" or not (s.allow_live_trading and s.allow_real_cent_trading):
            print("BLOQUE: compte REEL exige --confirm EXECUTE_REAL_CENT + ALLOW_LIVE_TRADING=true + ALLOW_REAL_CENT_TRADING=true dans .env")
            await bridge.shutdown()
            return 2
    else:
        if args.confirm != "EXECUTE_DEMO":
            print("BLOQUE: --confirm EXECUTE_DEMO requis")
            await bridge.shutdown()
            return 2
    resolved = await bridge.resolve_symbol(args.symbol)
    spec = await bridge.spec(args.symbol)
    tick = await bridge.tick(args.symbol)
    print(f"resolved={resolved} spec point={spec.point} vol_min={spec.volume_min} tick_value={spec.trade_tick_value} bid={tick.bid} ask={tick.ask}")
    orch = BotOrchestrator(s, AppState(dry_run=False), EventBus())
    orch.broker = bridge
    vol = spec.volume_min
    if is_real:
        vol = min(vol, s.real_cent_max_lot)
    sl_pts, tp_pts = s.points_for_symbol(args.symbol)
    req = OrderRequest(symbol=args.symbol, side=Side.BUY, volume=vol, stop_loss_points=sl_pts, take_profit_points=tp_pts, comment="TESTREAL MSB", magic=s.magic_number)
    result = await orch.execute(req)
    print(f"open ok={result.ok} retcode={result.retcode} ticket={result.ticket} price={result.price} msg={result.message}")
    if not result.ok or not result.ticket:
        await bridge.shutdown()
        return 1
    positions = await bridge.positions()
    pos = next((x for x in positions if x.ticket == result.ticket), None)
    if pos:
        tick2 = await bridge.tick(pos.symbol)
        direction = 1.0 if pos.side == "BUY" else -1.0
        new_sl = round(float(pos.sl) - direction * 20 * spec.point, spec.digits) if pos.sl else 0.0
        new_tp = round(float(pos.tp) + direction * 20 * spec.point, spec.digits) if pos.tp else 0.0
        mod = await bridge.modify_position(pos.ticket, new_sl, new_tp, pos.symbol)
        print(f"modify (widen) ok={mod.ok} retcode={mod.retcode} {mod.message}")
        bad_sl = round(tick2.ask + 10 * spec.point, spec.digits) if pos.side == "BUY" else round(tick2.bid - 10 * spec.point, spec.digits)
        bad = await bridge.modify_position(pos.ticket, bad_sl, pos.tp, pos.symbol)
        print(f"modify (reject expected) ok={bad.ok} retcode={bad.retcode} {bad.message}")
        close = await bridge.close_position(pos)
        print(f"close ok={close.ok} retcode={close.retcode} {close.message}")
    hist = await bridge.history_deals(days=1)
    print(f"history deals (1d): {len(hist) if hist else 0}")
    await bridge.shutdown()
    print("Cycle termine.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
