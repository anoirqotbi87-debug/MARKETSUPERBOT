import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.main import BotOrchestrator
from src.core.config import get_settings
from src.core.events import EventBus
from src.core.state import AppState


async def test():
    s = get_settings()
    print(f"Settings: dry_run={s.dry_run}, allow_live={s.allow_live_trading}, symbols={s.symbol_list}")
    orch = BotOrchestrator(s, AppState(dry_run=s.dry_run), EventBus())
    if hasattr(orch.broker, "connect"):
        await orch.broker.connect()
        print("MT5 connected")
    await orch.refresh_state()
    snap = orch.state.snapshot()
    acc = snap.get("account", {})
    print(f"Account balance: {acc.get('balance', 0)} {acc.get('currency', '')}")
    print(f"Positions: {len(snap.get('positions', []))}")
    for sym in s.symbol_list[:1]:
        print(f"\n--- Cycle {sym} ---")
        await orch.cycle_symbol(sym)
        print(f"Signal: {orch.state.snapshot().get('last_signal')}")
    print("\nTest cycle complete")
    await orch.stop()


if __name__ == "__main__":
    asyncio.run(test())
