import asyncio
from types import SimpleNamespace

import pytest

from src.api.routes import RealTelemetryProvider
from src.core.config import Settings


@pytest.mark.asyncio
async def test_candle_loop_waits_for_broker_connection_before_rates():
    state = {"connected": False}
    rates_started = asyncio.Event()

    class Broker:
        async def rates(self, *args, **kwargs):
            rates_started.set()
            await asyncio.sleep(3600)

    orchestrator = SimpleNamespace(
        broker=Broker(),
        state=SimpleNamespace(snapshot=lambda: dict(state)),
        risk=SimpleNamespace(kill_switch=False),
    )
    provider = RealTelemetryProvider(orchestrator, Settings(_env_file=None, symbols="EURUSD"))
    provider._running = True
    task = asyncio.create_task(provider._candle_loop())
    try:
        await asyncio.sleep(0.1)
        assert rates_started.is_set() is False

        state["connected"] = True
        await asyncio.wait_for(rates_started.wait(), timeout=2.0)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
