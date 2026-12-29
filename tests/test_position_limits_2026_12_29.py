"""Limites de positions par symbole et total dynamique (3 x symboles actifs) — 2026-12-29."""

import json

import pytest

from src.api.app import _apply_runtime_config
from src.api.routes import RealTelemetryProvider
from src.api.schemas import BotConfigPayload
from src.core.config import Settings
from src.core.models import AccountState, OrderRequest, Position, Side, SymbolSpec, TradeMode
from src.risk.manager import RiskManager

FIFTEEN_SYMBOLS = (
    "EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD,USDCHF,NZDUSD,EURJPY,GBPJPY,EURGBP,AUDJPY,EURAUD,GBPAUD,XAUUSD,BTCUSD"
)

EUR = SymbolSpec(
    symbol="EURUSD",
    base_symbol="EURUSD",
    digits=5,
    point=0.00001,
    volume_min=0.01,
    volume_max=50,
    volume_step=0.01,
    trade_contract_size=100000,
    stops_level=20,
    spread_points=15,
    trade_tick_value=1.0,
    trade_tick_size=0.00001,
)


def demo_account(equity: float = 1000.0) -> AccountState:
    return AccountState(
        currency="USD",
        trade_mode=TradeMode.DEMO,
        balance=equity,
        equity=equity,
        margin=0.0,
        margin_free=equity,
        connected=True,
    )


def eur_order(symbol: str = "EURUSD") -> OrderRequest:
    return OrderRequest(
        symbol=symbol,
        side=Side.BUY,
        volume=0.01,
        stop_loss_points=150,
        take_profit_points=300,
        entry_price=1.085,
    )


def positions_with_symbols(names: list[str], volume: float = 0.01) -> list[Position]:
    return [Position(ticket=idx + 1, symbol=name, side="BUY", volume=volume, price_open=1.0) for idx, name in enumerate(names)]


def make_provider(settings: Settings) -> RealTelemetryProvider:
    provider = object.__new__(RealTelemetryProvider)
    provider._settings = settings
    provider._suffix = "c"
    provider._add_log = lambda *args, **kwargs: None
    provider._notify = lambda *args, **kwargs: None
    return provider


# --- Settings / configuration -------------------------------------------------


def test_total_limit_is_static_when_auto_disabled():
    settings = Settings(
        _env_file=None,
        symbols="EURUSD,GBPUSD,XAUUSD,BTCUSD,US30",
        max_open_positions=3,
        max_positions_per_symbol=3,
    )
    assert settings.max_open_positions_auto is False
    assert settings.effective_max_open_positions == 3


def test_auto_total_limit_is_three_times_active_symbols():
    five = Settings(
        _env_file=None,
        symbols="EURUSD,GBPUSD,XAUUSD,BTCUSD,US30",
        max_open_positions_auto=True,
        max_positions_per_symbol=3,
    )
    assert five.active_symbol_count == 5
    assert five.effective_max_open_positions == 15

    fifteen = Settings(
        _env_file=None,
        symbols=FIFTEEN_SYMBOLS,
        max_open_positions_auto=True,
        max_positions_per_symbol=3,
    )
    assert fifteen.active_symbol_count == 15
    assert fifteen.effective_max_open_positions == 45


def test_auto_total_limit_ignores_duplicates_case_and_blank_entries():
    settings = Settings(
        _env_file=None,
        symbols=" eurusd , EURUSD,, xauusd ",
        max_open_positions_auto=True,
        max_positions_per_symbol=3,
    )
    assert settings.active_symbol_count == 2
    assert settings.effective_max_open_positions == 6


def test_auto_total_limit_is_capped_at_100_and_never_below_per_symbol():
    many = Settings(
        _env_file=None,
        symbols=",".join(f"SYM{i}" for i in range(40)),
        max_open_positions_auto=True,
        max_positions_per_symbol=3,
    )
    assert many.effective_max_open_positions == 100

    empty = Settings(_env_file=None, symbols=" , ", max_open_positions_auto=True, max_positions_per_symbol=3)
    assert empty.active_symbol_count == 0
    assert empty.effective_max_open_positions == 3


def test_auto_total_limit_follows_symbol_list_changes():
    settings = Settings(
        _env_file=None,
        symbols=FIFTEEN_SYMBOLS,
        max_open_positions_auto=True,
        max_positions_per_symbol=3,
    )
    assert settings.effective_max_open_positions == 45
    settings.symbols = "EURUSD,GBPUSD"
    assert settings.effective_max_open_positions == 6


def test_config_endpoint_exposes_effective_total_and_auto_flag():
    settings = Settings(
        _env_file=None,
        symbols=FIFTEEN_SYMBOLS,
        max_open_positions_auto=True,
        max_open_positions=45,
        max_positions_per_symbol=3,
    )
    config = make_provider(settings).get_config()
    assert config.max_open_positions == 45
    assert config.max_open_positions_auto is True
    assert config.max_positions_per_symbol == 3


@pytest.mark.asyncio
async def test_set_config_preserves_auto_flag_when_payload_omits_it():
    settings = Settings(
        _env_file=None,
        symbols=FIFTEEN_SYMBOLS,
        max_open_positions_auto=True,
        max_open_positions=45,
        max_positions_per_symbol=3,
    )
    provider = make_provider(settings)

    await provider.set_config(BotConfigPayload(max_positions_per_symbol=3, max_open_positions=45))
    assert settings.max_open_positions_auto is True
    assert provider.get_config().max_open_positions == 45

    await provider.set_config(BotConfigPayload(max_open_positions_auto=False, max_open_positions=12, max_positions_per_symbol=3))
    assert settings.max_open_positions_auto is False
    assert provider.get_config().max_open_positions == 12


def test_runtime_config_applies_auto_flag(tmp_path, monkeypatch):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "runtime_config.json").write_text(
        json.dumps({"max_positions_per_symbol": 3, "max_open_positions": 45, "max_open_positions_auto": True}),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    settings = Settings(_env_file=None, symbols=FIFTEEN_SYMBOLS)
    assert settings.effective_max_open_positions == 3

    _apply_runtime_config(settings)

    assert settings.max_open_positions_auto is True
    assert settings.effective_max_open_positions == 45


def test_runtime_config_without_auto_flag_keeps_current_setting(tmp_path, monkeypatch):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "runtime_config.json").write_text(json.dumps({"max_positions_per_symbol": 3}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    settings = Settings(
        _env_file=None,
        symbols="EURUSD,GBPUSD,XAUUSD,BTCUSD,US30",
        max_open_positions_auto=True,
        max_positions_per_symbol=1,
    )

    _apply_runtime_config(settings)

    assert settings.max_open_positions_auto is True
    assert settings.effective_max_open_positions == 15


# --- Risk manager --------------------------------------------------------------


@pytest.mark.asyncio
async def test_risk_manager_enforces_dynamic_total_limit():
    settings = Settings(
        _env_file=None,
        symbols="EURUSD,GBPUSD,XAUUSD,BTCUSD,US30",
        max_open_positions_auto=True,
        max_positions_per_symbol=3,
        max_open_positions=2,  # static value must be ignored while auto is on
        max_total_lots=1.0,
    )
    manager = RiskManager(settings, state_path=None)
    others = [
        "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "EURJPY",
        "GBPJPY", "EURGBP", "AUDJPY", "EURAUD", "GBPAUD", "EURCHF", "CADJPY",
    ]
    fourteen = positions_with_symbols(others)
    assert len(fourteen) == 14

    allowed = await manager.evaluate_order(eur_order(), EUR, demo_account(), fourteen, margin_estimate=1.0, spread_points=0)
    assert allowed.allowed is True, allowed.reasons

    fifteen = positions_with_symbols(others + ["CHFJPY"])
    rejected = await manager.evaluate_order(eur_order(), EUR, demo_account(), fifteen, margin_estimate=1.0, spread_points=0)
    assert rejected.allowed is False
    assert rejected.reasons == ["max_open_positions"]


@pytest.mark.asyncio
async def test_risk_manager_keeps_static_total_limit_when_auto_disabled():
    settings = Settings(
        _env_file=None,
        symbols="EURUSD,GBPUSD,XAUUSD,BTCUSD,US30",
        max_open_positions_auto=False,
        max_open_positions=2,
        max_positions_per_symbol=3,
        max_total_lots=1.0,
    )
    manager = RiskManager(settings, state_path=None)

    decision = await manager.evaluate_order(
        eur_order(),
        EUR,
        demo_account(),
        positions_with_symbols(["GBPUSD", "USDJPY"]),
        margin_estimate=1.0,
        spread_points=0,
    )
    assert decision.allowed is False
    assert decision.reasons == ["max_open_positions"]


@pytest.mark.asyncio
async def test_three_positions_per_symbol_allowed_fourth_rejected():
    settings = Settings(
        _env_file=None,
        symbols="EURUSD,GBPUSD",
        max_open_positions_auto=True,
        max_positions_per_symbol=3,
        max_total_lots=1.0,
    )
    manager = RiskManager(settings, state_path=None)

    two_open = positions_with_symbols(["EURUSDc", "EURUSDc"])
    third = await manager.evaluate_order(eur_order("EURUSDc"), EUR, demo_account(), two_open, margin_estimate=1.0, spread_points=0)
    assert third.allowed is True, third.reasons

    three_open = positions_with_symbols(["EURUSDc", "EURUSDc", "EURUSDc"])
    fourth = await manager.evaluate_order(eur_order("EURUSDc"), EUR, demo_account(), three_open, margin_estimate=1.0, spread_points=0)
    assert fourth.allowed is False
    assert fourth.reasons == ["max_positions_per_symbol"]


@pytest.mark.asyncio
async def test_per_symbol_limit_is_independent_between_symbols():
    settings = Settings(
        _env_file=None,
        symbols="EURUSD,GBPUSD",
        max_open_positions_auto=True,
        max_positions_per_symbol=3,
        max_total_lots=1.0,
    )
    manager = RiskManager(settings, state_path=None)
    three_eur = positions_with_symbols(["EURUSDc", "EURUSDc", "EURUSDc"])
    gbp_spec = SymbolSpec(
        symbol="GBPUSD",
        base_symbol="GBPUSD",
        digits=5,
        point=0.00001,
        volume_min=0.01,
        volume_max=50,
        volume_step=0.01,
        trade_contract_size=100000,
        stops_level=20,
        spread_points=15,
        trade_tick_value=1.0,
        trade_tick_size=0.00001,
    )

    decision = await manager.evaluate_order(eur_order("GBPUSDc"), gbp_spec, demo_account(), three_eur, margin_estimate=1.0, spread_points=0)
    assert decision.allowed is True, decision.reasons
