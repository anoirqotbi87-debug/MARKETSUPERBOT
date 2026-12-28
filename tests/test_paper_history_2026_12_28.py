from types import SimpleNamespace

import pytest

from src.api.routes import RealTelemetryProvider
from src.brokers.paper import ReproduciblePaperBroker
from src.core.config import Settings


@pytest.mark.asyncio
async def test_paper_broker_rates_only_include_elapsed_ticks(tmp_path):
    ticks = [
        {"timestamp": 1767225600 + i * 300, "symbol": "EURUSD", "mid": 1.0850 + i * 0.0001, "spread_points": 15}
        for i in range(5)
    ]
    broker = ReproduciblePaperBroker(ticks=ticks, record_path=str(tmp_path / "paper.jsonl"))

    first = await broker.tick("EURUSD")
    rates = await broker.rates("EURUSD")

    assert len(rates) == 1
    assert int(rates.iloc[-1]["time"].timestamp()) == first.time

    for _ in range(3):
        await broker.tick("EURUSD")
    rates = await broker.rates("EURUSD", count=2)
    assert [int(ts.timestamp()) for ts in rates["time"]] == [ticks[2]["timestamp"], ticks[3]["timestamp"]]


@pytest.mark.asyncio
async def test_real_provider_start_log_labels_paper_mode(tmp_path):
    broker = ReproduciblePaperBroker(
        ticks=[{"timestamp": 1767225600, "symbol": "EURUSD", "mid": 1.0850}],
        record_path=str(tmp_path / "paper.jsonl"),
    )
    provider = RealTelemetryProvider(SimpleNamespace(broker=broker), Settings(_env_file=None))
    messages = []
    provider._add_log = lambda level, source, message, metadata=None: messages.append(message)

    await provider.start()
    await provider.stop()

    assert messages and messages[0] == "RealTelemetryProvider démarré (paper)"
