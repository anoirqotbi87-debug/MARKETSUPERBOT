from datetime import timezone
from pathlib import Path
from types import SimpleNamespace

from src.api import routes
from src.api.routes import RealTelemetryProvider, _enabled_symbols, _parse_bot_log_line
from src.api.schemas import LogLevel
from src.core.config import Settings


def make_provider(settings=None):
    settings = settings or Settings(
        _env_file=None,
        symbols="EURUSD,GBPUSD,XAUUSD,BTCUSD,US30",
        exness_symbol_suffix="c",
        signal_engine_mode="ATR_HYBRID",
    )
    return RealTelemetryProvider(SimpleNamespace(broker=None), settings)


def test_symbol_with_suffix_handles_non_usd_and_existing_suffix():
    provider = make_provider()

    assert provider._symbol_with_suffix("US30") == "US30c"
    assert provider._symbol_with_suffix("us30c") == "US30c"
    assert provider._symbol_with_suffix("EURUSD") == "EURUSDc"
    assert provider._symbol_with_suffix("BTCUSDc") == "BTCUSDc"
    assert provider._symbol_with_suffix("") == ""

    fallback = RealTelemetryProvider(SimpleNamespace(broker=None), Settings(_env_file=None, exness_symbol_suffix=""))
    # Le provider retombe sur le suffixe "c" si la config est vide.
    assert fallback._symbol_with_suffix("US30") == "US30c"


def test_get_symbols_and_config_expose_all_configured_symbols():
    provider = make_provider()

    assert provider.get_symbols() == ["EURUSDc", "GBPUSDc", "XAUUSDc", "BTCUSDc", "US30c"]
    assert _enabled_symbols(provider) == ["EURUSDc", "GBPUSDc", "XAUUSDc", "BTCUSDc", "US30c"]
    config = provider.get_config()
    assert config.symbols == ["EURUSDc", "GBPUSDc", "XAUUSDc", "BTCUSDc", "US30c"]
    assert config.signal_engine_mode == "ATR_HYBRID"
    assert config.max_drawdown_pct == 5.0


def test_parse_bot_log_line_maps_levels_and_sources():
    risk = _parse_bot_log_line(
        "2026-12-28 23:31:14,564 WARNING src.agents.agents RiskGuard kill-switch: max_daily_loss 3.74%\n"
    )
    assert risk is not None
    assert risk.level == LogLevel.RISK
    assert risk.message == "RiskGuard kill-switch: max_daily_loss 3.74%"
    assert risk.timestamp.tzinfo == timezone.utc
    assert risk.metadata["logger"] == "src.agents.agents"

    trade = _parse_bot_log_line(
        "2026-12-28 23:31:15,001 INFO src.main Position opened ticket=123\n"
    )
    assert trade is not None and trade.level == LogLevel.TRADE

    error = _parse_bot_log_line(
        "2026-12-28 23:31:16,001 ERROR src.main MT5 connection failed\n"
    )
    assert error is not None and error.level == LogLevel.ERROR
    assert _parse_bot_log_line("not a log line") is None


def test_log_tail_seed_and_incremental_read(tmp_path: Path):
    provider = make_provider()
    log_file = tmp_path / "bot.log"
    log_file.write_text(
        "2026-12-28 23:28:59,380 INFO src.api.routes RealTelemetryProvider started\n"
        "2026-12-28 23:29:00,000 WARNING src.agents.agents stale ticks detected\n"
        "2026-12-28 23:31:14,564 WARNING src.agents.agents RiskGuard kill-switch: max_daily_loss 3.74%\n",
        encoding="utf-8",
    )
    provider._seed_log_tail(log_file)
    messages = [entry.message for entry in provider._logs]

    assert "RealTelemetryProvider started" in messages
    assert "RiskGuard kill-switch: max_daily_loss 3.74%" in messages
    assert all("stale ticks" not in message for message in messages)

    offset = provider._log_offset
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write("2026-12-28 23:32:00,100 WARNING src.risk.manager KILL SWITCH activated\n")
        fh.write("2026-12-28 23:32:01,100 INFO src.main partial")
    provider._tail_log_file(log_file)

    assert provider._logs[0].message == "KILL SWITCH activated"
    assert provider._logs[0].level == LogLevel.RISK
    assert provider._log_offset > offset
    # La ligne partielle n'est pas consommée tant qu'elle n'est pas terminée
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(" line\n")
    provider._tail_log_file(log_file)
    assert provider._logs[0].message == "partial line"
