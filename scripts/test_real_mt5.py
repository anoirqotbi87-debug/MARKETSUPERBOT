import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.config import get_settings
from src.core.models import OrderRequest, Side


async def observe(settings, symbols: list[str]) -> int:
    from src.brokers.mt5_exness.bridge import ExnessMT5Bridge

    print("DRY-RUN / OBSERVATION: aucun ordre reel ne sera envoye.")
    print(
        f"MT5_PATH={settings.mt5_path} suffix={settings.exness_symbol_suffix} "
        f"dry_run={settings.dry_run} allow_live={settings.allow_live_trading} "
        f"allow_real_cent={settings.allow_real_cent_trading}"
    )
    bridge = ExnessMT5Bridge(settings, dry_run=True)
    failures = 0
    try:
        await bridge.connect()
        print("CONNEXION MT5: OK")
        terminal = bridge.mt5.terminal_info() if bridge.mt5 else None
        if terminal is not None:
            print(
                "TERMINAL "
                f"name={terminal.name} company={terminal.company} path={terminal.path} "
                f"connected={terminal.connected} trade_allowed={terminal.trade_allowed} build={terminal.build}"
            )
        else:
            print("TERMINAL: indisponible")
        account = await bridge.account()
        print(
            f"COMPTE login={account.login} server={account.server} currency={account.currency} "
            f"mode={account.trade_mode.value} cent={account.is_cent} connected={account.connected} "
            f"balance={account.balance} equity={account.equity} margin={account.margin} margin_free={account.margin_free}"
        )
        print(f"PING_MS={await bridge.ping()}")
        try:
            print(f"POSITIONS_OUVERTES={len(await bridge.positions())}")
        except Exception as exc:
            print(f"POSITIONS_ERR={type(exc).__name__}: {exc}")
        for base in symbols:
            try:
                resolved = await bridge.resolve_symbol(base)
                tick = await bridge.tick(base)
                for _ in range(10):
                    if tick.bid > 0 and tick.ask > 0 and tick.ask >= tick.bid:
                        break
                    await asyncio.sleep(0.5)
                    tick = await bridge.tick(base)
                if tick.bid <= 0 or tick.ask <= 0 or tick.ask < tick.bid:
                    raise RuntimeError(f"tick indisponible bid={tick.bid} ask={tick.ask}")
                spec = await bridge.spec(base)
                rates = await bridge.rates(base, count=5)
                if len(rates) == 0:
                    raise RuntimeError("aucune barre disponible")
                print(
                    f"SYMBOLE OK base={base} resolved={resolved} digits={spec.digits} point={spec.point} "
                    f"vol_min={spec.volume_min} vol_max={spec.volume_max} vol_step={spec.volume_step} "
                    f"tick_value={spec.trade_tick_value} tick_size={spec.trade_tick_size} "
                    f"stops_level={spec.stops_level} spread_points={spec.spread_points} "
                    f"bid={tick.bid} ask={tick.ask} rates={len(rates)}"
                )
            except Exception as exc:
                failures += 1
                print(f"SYMBOLE ECHEC base={base} erreur={type(exc).__name__}: {exc}")
    except Exception as exc:
        print(f"ECHEC MT5: {type(exc).__name__}: {exc}")
        return 1
    finally:
        try:
            await bridge.shutdown()
        except Exception as exc:
            print(f"ARRET MT5: {type(exc).__name__}: {exc}")
    return 1 if failures else 0


async def main() -> int:
    p = argparse.ArgumentParser(description="Test reel MT5 Exness garde: dry-run par defaut, --live exige confirmations")
    p.add_argument("--live", action="store_true", help="Executer un vrai ordre micro-lot (Demo prioritaire)")
    p.add_argument("--confirm", default="", help="Taper EXECUTE_DEMO ou EXECUTE_REAL_CENT")
    p.add_argument("--symbol", default=None, help="Symbole a tester (defaut: tous les SYMBOLS en observation, EURUSD en live)")
    args = p.parse_args()
    s = get_settings()
    os.environ.setdefault("USE_FAKE_BROKER", "0")
    if not args.live:
        symbols = [args.symbol] if args.symbol else s.symbol_list
        return await observe(s, symbols)
    from src.brokers.mt5_exness.bridge import ExnessMT5Bridge
    from src.core.events import EventBus
    from src.core.state import AppState
    from src.main import BotOrchestrator

    symbol = args.symbol or "EURUSD"
    bridge = ExnessMT5Bridge(s, dry_run=False)
    print("Connexion MT5 (terminal doit etre ouvert et connecte)...")
    await bridge.connect()
    acct = await bridge.account()
    print(f"Account login={acct.login} server={acct.server} currency={acct.currency} mode={acct.trade_mode.value} cent={acct.is_cent} balance_raw={acct.balance}")
    is_real = acct.trade_mode.value == "REAL"
    if is_real:
        if acct.is_cent:
            real_allowed = s.allow_real_cent_trading
            required_lock = "ALLOW_REAL_CENT_TRADING=true"
        else:
            real_allowed = s.allow_live_trading
            required_lock = "ALLOW_LIVE_TRADING=true"
        if args.confirm != "EXECUTE_REAL_CENT" or not real_allowed:
            print(f"BLOQUE: compte REEL exige --confirm EXECUTE_REAL_CENT + {required_lock} dans .env")
            await bridge.shutdown()
            return 2
    else:
        if args.confirm != "EXECUTE_DEMO":
            print("BLOQUE: --confirm EXECUTE_DEMO requis")
            await bridge.shutdown()
            return 2
    resolved = await bridge.resolve_symbol(symbol)
    spec = await bridge.spec(symbol)
    tick = await bridge.tick(symbol)
    print(f"resolved={resolved} spec point={spec.point} vol_min={spec.volume_min} tick_value={spec.trade_tick_value} bid={tick.bid} ask={tick.ask}")
    orch = BotOrchestrator(s, AppState(dry_run=False), EventBus())
    orch.broker = bridge
    vol = spec.volume_min
    if is_real:
        vol = min(vol, s.real_cent_max_lot)
    sl_pts, tp_pts = s.points_for_symbol(symbol)
    req = OrderRequest(symbol=symbol, side=Side.BUY, volume=vol, stop_loss_points=sl_pts, take_profit_points=tp_pts, comment="TESTREAL MSB", magic=s.magic_number)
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
