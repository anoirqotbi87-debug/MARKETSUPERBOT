import asyncio
from types import SimpleNamespace

from src.core.config import Settings
from src.core.models import AccountState, SymbolSpec, Tick, TradeMode
import scripts.test_real_mt5 as real_mt5


def test_settings_empty_mt5_env_vars(monkeypatch):
    for key in ("MT5_LOGIN", "MT5_PASSWORD", "MT5_SERVER"):
        monkeypatch.setenv(key, "")
    settings = Settings(_env_file=None)
    assert settings.mt5_login is None
    assert settings.mt5_password is None
    assert settings.mt5_server is None
    assert settings.mt5_password_plain == ""


class FakeObservationBridge:
    def __init__(self, settings, dry_run=None):
        self.settings = settings
        self.dry_run = settings.dry_run if dry_run is None else dry_run
        self.mt5 = SimpleNamespace(
            terminal_info=lambda: SimpleNamespace(
                name="MetaTrader 5",
                company="MetaQuotes Ltd.",
                path=r"C:\Program Files\MetaTrader 5",
                connected=True,
                trade_allowed=False,
                build=6416,
            )
        )
        self.trading_calls = []

    async def connect(self):
        return True

    async def account(self):
        return AccountState(
            login=123456,
            server="Exness-Test",
            currency="USC",
            trade_mode=TradeMode.REAL,
            balance=100.0,
            equity=100.0,
            margin=0.0,
            margin_free=100.0,
            connected=True,
            is_cent=True,
        )

    async def ping(self):
        return 12

    async def positions(self):
        return []

    async def resolve_symbol(self, base):
        return f"{base}c"

    async def spec(self, base):
        return SymbolSpec(
            symbol=f"{base}c",
            base_symbol=base,
            digits=5,
            point=0.00001,
            volume_min=0.01,
            volume_max=50.0,
            volume_step=0.01,
            trade_contract_size=100000.0,
            stops_level=0,
            spread_points=12,
            trade_tick_value=1.0,
            trade_tick_size=0.00001,
        )

    async def tick(self, base):
        return Tick(symbol=f"{base}c", bid=1.08, ask=1.08001, point=0.00001)

    async def rates(self, base, timeframe=None, count=300):
        return [object()] * min(count, 5)

    async def shutdown(self):
        return None


def test_observation_dry_run_reports_account_and_symbols(monkeypatch, capsys):
    monkeypatch.setattr("src.brokers.mt5_exness.bridge.ExnessMT5Bridge", FakeObservationBridge)
    settings = Settings(_env_file=None)
    rc = asyncio.run(real_mt5.observe(settings, ["EURUSD", "XAUUSD"]))
    output = capsys.readouterr().out
    assert rc == 0
    assert "DRY-RUN / OBSERVATION: aucun ordre reel ne sera envoye." in output
    assert "CONNEXION MT5: OK" in output
    assert "COMPTE login=123456 server=Exness-Test currency=USC mode=REAL cent=True" in output
    assert "SYMBOLE OK base=EURUSD resolved=EURUSDc" in output
    assert "SYMBOLE OK base=XAUUSD resolved=XAUUSDc" in output


class ZeroTickBridge(FakeObservationBridge):
    async def tick(self, base):
        return Tick(symbol=f"{base}c", bid=0.0, ask=0.0, point=0.00001)


def test_observation_reports_zero_quote_as_failure(monkeypatch, capsys):
    monkeypatch.setattr("src.brokers.mt5_exness.bridge.ExnessMT5Bridge", ZeroTickBridge)
    monkeypatch.setattr(real_mt5.asyncio, "sleep", lambda delay: _noop())
    settings = Settings(_env_file=None)
    rc = asyncio.run(real_mt5.observe(settings, ["EURUSD"]))
    output = capsys.readouterr().out
    assert rc == 1
    assert "SYMBOLE ECHEC base=EURUSD erreur=RuntimeError: tick indisponible" in output


async def _noop():
    return None
