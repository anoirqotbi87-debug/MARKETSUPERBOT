"""Tests de l'instantane KPI lecture seule (src/api/kpi.py + GET /api/kpi)."""

import asyncio
import math
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

from fastapi.testclient import TestClient

from src.api import kpi as kpi_mod
from src.api.kpi import (
    build_kpi_snapshot,
    closed_deal_nets,
    compute_sharpe,
    compute_winrate,
    daily_pnl_buckets,
    equity_summary,
    is_closing_deal,
    sample_curve,
)
from src.api.provider import MockExnessCentStream
from src.api.routes import RealTelemetryProvider
from src.api.schemas import (
    AccountSnapshot,
    AccountMode,
    BotConfigPayload,
    BotState,
    ExecutionMode,
    PositionItem,
    PositionSide,
    SystemHealth,
)
from src.core.config import Settings

TOKEN = "kpi-test-token-" + "y" * 32
MAGIC = 20261211
NOW = 1_800_000_000.0  # epoch fixe (UTC) pour des calculs deterministes
DAY = 86_400


# ---------------------------------------------------------------------------
# Fonctions pures
# ---------------------------------------------------------------------------

def test_is_closing_deal_accepts_text_and_mt5_codes():
    for entry in ("OUT", "out", " InOut ", "OUT_BY", "1", "2", "3", 1, 2, 3):
        assert is_closing_deal(entry) is True, entry
    for entry in ("IN", "0", "", "DEAL_ENTRY_IN", 0, 4, None, "abc", True):
        assert is_closing_deal(entry) is False, entry


def test_closed_deal_nets_strict_magic_scope_and_net_value():
    deals = [
        {"time": 1000, "magic": MAGIC, "entry": "OUT", "profit": 10.0, "commission": -0.5, "swap": -0.1},
        {"time": 900, "magic": 0, "entry": "OUT", "profit": 999.0, "commission": 0.0, "swap": 0.0},  # manuel exclu
        {"time": 950, "magic": 1234, "entry": "OUT", "profit": 50.0, "commission": 0.0, "swap": 0.0},  # autre EA exclu
        {"time": 1100, "magic": MAGIC, "entry": "IN", "profit": 0.0, "commission": 0.0, "swap": 0.0},  # ouverture exclue
        {"time": 1200, "magic": MAGIC, "entry": 1, "profit": -4.0, "commission": -0.2, "swap": 0.0},
        {"time": 0, "magic": MAGIC, "entry": "OUT", "profit": 7.0},  # temps invalide
    ]
    closing = closed_deal_nets(deals, MAGIC)
    assert closing == [(1000.0, 9.4), (1200.0, -4.2)]

    # Periode limitee (since_epoch).
    assert closed_deal_nets(deals, MAGIC, since_epoch=1001) == [(1200.0, -4.2)]
    # Magic inconnu (0) : aucune attribution possible.
    assert closed_deal_nets(deals, 0) == []
    assert closed_deal_nets(deals, None) == []
    assert closed_deal_nets(None, MAGIC) == []


def test_closed_deal_nets_accepts_object_deals():
    deal = SimpleNamespace(time=5, magic=MAGIC, entry=2, profit=3.0, commission=0.0, swap=-0.5)
    assert closed_deal_nets([deal], MAGIC) == [(5.0, 2.5)]


def test_compute_winrate_ignores_breakeven_and_handles_empty():
    stats = compute_winrate([10.0, -5.0, 0.0, 3.0, -1.0])
    assert stats == {"wins": 2, "losses": 2, "breakeven": 1, "closed": 4, "winrate": 0.5}
    empty = compute_winrate([0.0, -0.0])
    assert empty["closed"] == 0 and empty["winrate"] is None and empty["breakeven"] == 2
    assert compute_winrate([])["winrate"] is None


def test_daily_pnl_buckets_utc_days_with_zero_days():
    today = int(NOW // DAY)
    closing = [
        ((today - 0) * DAY + 100, 5.0),
        ((today - 0) * DAY + 200, -2.0),
        ((today - 3) * DAY + 50, -1.5),
        ((today - 40) * DAY + 50, 99.0),  # hors fenetre
    ]
    buckets, active = daily_pnl_buckets(closing, days=30, now_epoch=NOW)
    assert len(buckets) == 30
    assert buckets[-1] == 3.0
    assert buckets[-4] == -1.5
    assert sum(1 for v in buckets if v != 0.0) == 2
    assert active == 2
    assert round(sum(buckets), 6) == 1.5


def test_compute_sharpe_requires_enough_active_days_and_nonzero_std():
    # Moins de 5 jours actifs -> None (zero inclus dans la serie).
    assert compute_sharpe([1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 0.0]) is None
    # 5 jours actifs mais ecart-type nul -> None.
    assert compute_sharpe([2.0] * 5, active_days=5) is None
    assert compute_sharpe([0.0] * 30, active_days=5) is None
    assert compute_sharpe([0.0] * 30, active_days=0) is None
    # Valeur attendue calculee a la main.
    series = [1.0, 2.0, 1.0, 2.0, 1.0, 2.0] + [0.0] * 24
    mean = 9.0 / 30.0
    variance = (sum((v - mean) ** 2 for v in series)) / 29.0
    expected = round(mean / math.sqrt(variance) * math.sqrt(252), 4)
    assert compute_sharpe(series, active_days=6) == expected
    assert compute_sharpe([1.0, 2.0], active_days=2) is None
    assert compute_sharpe([], active_days=0) is None


def test_sample_curve_keeps_endpoints_and_drops_non_finite():
    assert sample_curve([]) == []
    assert sample_curve([1, 2, "x", float("nan"), None, 4]) == [1.0, 2.0, 4.0]
    long = [float(i) for i in range(1000)]
    sampled = sample_curve(long, max_points=120)
    assert len(sampled) == 120
    assert sampled[0] == 0.0 and sampled[-1] == 999.0
    assert sampled == sorted(sampled)
    assert sample_curve(long, max_points=2) == [0.0, 999.0]


def test_equity_summary_computes_range_and_change():
    summary = equity_summary([100.0, 105.0, 95.0, 110.0])
    assert summary == {"first": 100.0, "last": 110.0, "min": 95.0, "max": 110.0, "change_pct": 10.0}
    assert equity_summary([]) == {"first": None, "last": None, "min": None, "max": None, "change_pct": None}
    assert equity_summary([0.0, 1.0])["change_pct"] is None


# ---------------------------------------------------------------------------
# Snapshot avec un provider fake
# ---------------------------------------------------------------------------

class FakeProvider:
    def __init__(self, deals=None, *, raise_history=False, source="real", cent=True):
        self.kpi_source = source
        self._config = BotConfigPayload(symbols=["EURUSDc"], max_drawdown_pct=20.0, max_open_positions=3, magic_number=MAGIC)
        scale = 100.0 if cent else 1.0
        self._account = AccountSnapshot(
            login=123,
            server="TEST",
            account_mode=AccountMode.REAL_CENT if cent else AccountMode.DEMO,
            currency="USC" if cent else "USD",
            cent_scale=scale,
            balance_raw=100_000.0 if cent else 1000.0,
            balance_standard=1000.0,
            equity_raw=104_892.15 if cent else 1048.9215,
            equity_standard=1048.9215,
            floating_pnl_raw=170.0 if cent else 1.7,
            floating_pnl_standard=1.7,
            daily_pnl_raw=-740.0 if cent else -7.4,
            daily_pnl_standard=-7.4,
            daily_drawdown_pct=1.1,
            max_drawdown_pct=4.2,
        )
        self._health = SystemHealth(
            mt5_connected=True,
            bot_state=BotState.RUNNING,
            execution_mode=ExecutionMode.LIVE_MT5,
            kill_switch=False,
        )
        self._positions = [
            PositionItem(ticket=1, symbol="EURUSDc", side=PositionSide.BUY, volume_lots=0.01, open_price=1.0, current_price=1.0, magic_number=MAGIC),
            PositionItem(ticket=2, symbol="XAUUSDc", side=PositionSide.SELL, volume_lots=0.01, open_price=1.0, current_price=1.0, magic_number=0),
            PositionItem(ticket=3, symbol="BTCUSDc", side=PositionSide.BUY, volume_lots=0.01, open_price=1.0, current_price=1.0, magic_number=777),
        ]
        self._equity_curve = [1048.0 + i * 0.01 for i in range(50)]
        self._deals = deals
        self._raise_history = raise_history
        self.history_calls = 0

    def get_account_snapshot(self):
        return self._account

    def get_system_health(self):
        return self._health

    def get_positions(self):
        return list(self._positions)

    def get_config(self):
        return self._config

    def get_bot_magic(self):
        return MAGIC

    async def get_history_deals(self, days=30):
        self.history_calls += 1
        if self._raise_history:
            raise RuntimeError("mt5 history unavailable")
        return self._deals


def _deals_today():
    today = int(NOW // DAY)
    return [
        {"time": today * DAY + 10, "magic": MAGIC, "entry": "OUT", "profit": 12.0, "commission": 0.0, "swap": 0.0},
        {"time": today * DAY + 20, "magic": MAGIC, "entry": "OUT", "profit": -4.0, "commission": 0.0, "swap": 0.0},
        {"time": today * DAY + 30, "magic": MAGIC, "entry": "OUT", "profit": 0.0, "commission": 0.0, "swap": 0.0},
        {"time": today * DAY + 40, "magic": 0, "entry": "OUT", "profit": 500.0, "commission": 0.0, "swap": 0.0},
    ]


def test_build_kpi_snapshot_full_payload_with_deals():
    provider = FakeProvider(deals=_deals_today())
    snap = asyncio.run(build_kpi_snapshot(provider, now=NOW))

    assert snap["source"] == "real"
    assert snap["is_cent"] is True and snap["cent_scale"] == 100.0
    assert snap["currency"] == "USC" and snap["currency_standard"] == "USD"
    assert snap["bot_state"] == "RUNNING" and snap["execution_mode"] == "LIVE_MT5"
    assert snap["kill_switch"] is False and snap["mt5_connected"] is True
    assert snap["max_drawdown_limit_pct"] == 20.0 and snap["max_open_positions"] == 3
    # Winrate sur les clotures du bot uniquement (2 gagnants / 1 perdant / 1 breakeven ; manuel exclu).
    assert snap["wins"] == 1 and snap["losses"] == 1 and snap["breakeven"] == 1
    assert snap["closed_trades"] == 2
    assert snap["winrate"] == 0.5 and snap["winrate_pct"] == 50.0 and snap["winrate_available"] is True
    assert snap["deals_available"] is True and snap["deals_error"] is None
    # Sharpe indisponible (1 seul jour actif).
    assert snap["sharpe_30d"] is None and snap["sharpe_available"] is False
    assert snap["sharpe_observations"] == 1
    assert len(snap["daily_pnl_30d"]) == 30 and snap["daily_pnl_30d"][-1] == 8.0
    # Positions : 1 bot, 1 manuelle, 1 autre EA.
    assert snap["positions_open"] == 3 and snap["positions_bot"] == 1
    assert snap["positions_manual"] == 1 and snap["positions_other"] == 1
    # Courbe d'equite.
    assert snap["equity_curve_points"] == 50
    assert snap["equity_curve_first"] == 1048.0 and snap["equity_curve_last"] == 1048.49
    assert snap["equity_curve_min"] == 1048.0 and snap["equity_curve_max"] == 1048.49
    assert snap["equity_change_pct"] == round(0.49 / 1048.0 * 100.0, 4)
    assert snap["generated_at"].endswith("Z")


def test_build_kpi_snapshot_without_history_returns_none_kpis():
    provider = FakeProvider(deals=None)
    snap = asyncio.run(build_kpi_snapshot(provider, now=NOW))
    assert snap["deals_available"] is False and snap["deals_error"] is None
    assert snap["winrate"] is None and snap["winrate_pct"] is None and snap["winrate_available"] is False
    assert snap["sharpe_30d"] is None and snap["sharpe_available"] is False
    assert snap["daily_pnl_30d"] == []


def test_build_kpi_snapshot_history_error_never_raises():
    provider = FakeProvider(raise_history=True)
    snap = asyncio.run(build_kpi_snapshot(provider, now=NOW))
    assert snap["deals_available"] is False
    assert "RuntimeError" in (snap["deals_error"] or "")
    assert snap["winrate_available"] is False and snap["sharpe_available"] is False
    # Le reste du snapshot reste servi.
    assert snap["positions_open"] == 3 and snap["equity_curve_points"] == 50


def test_build_kpi_snapshot_caches_deals_and_falls_back_on_error():
    provider = FakeProvider(deals=_deals_today())
    first = asyncio.run(build_kpi_snapshot(provider, now=NOW))
    second = asyncio.run(build_kpi_snapshot(provider, now=NOW + 5.0))
    assert provider.history_calls == 1
    assert first["winrate"] == second["winrate"] == 0.5

    # Apres expiration du TTL, l'historique est relu ; s'il echoue, le dernier cache sert de secours.
    provider._raise_history = True
    third = asyncio.run(build_kpi_snapshot(provider, now=NOW + 60.0))
    assert provider.history_calls == 2
    assert third["deals_available"] is True and third["winrate"] == 0.5
    assert "RuntimeError" in (third["deals_error"] or "")
    # Le cache n'est pas ecrase par l'echec : un appel suivant sans erreur reste coherent.
    assert provider._kpi_deals_cache["days"] == 30


def test_mock_provider_exposes_simulation_kpis():
    mock = MockExnessCentStream()
    assert mock.kpi_source == "simulation"
    assert mock.get_bot_magic() == MAGIC
    assert asyncio.run(mock.get_history_deals(days=30)) is None
    snap = asyncio.run(build_kpi_snapshot(mock))
    assert snap["source"] == "simulation"
    assert snap["winrate_available"] is False and snap["sharpe_available"] is False
    assert snap["positions_open"] == 2 and snap["positions_bot"] == 2 and snap["positions_manual"] == 0
    assert snap["max_drawdown_limit_pct"] == 5.0 and snap["max_open_positions"] == 3
    assert isinstance(snap["equity_curve"], list) and snap["equity_curve_points"] >= 2


def test_real_provider_history_deals_and_magic():
    class FakeBroker:
        def __init__(self):
            self.calls = []

        async def history_deals(self, days=1):
            self.calls.append(days)
            return [{"time": 1, "magic": MAGIC, "entry": "OUT", "profit": 1.0}]

    settings = Settings(_env_file=None, symbols="EURUSD", exness_symbol_suffix="c")
    broker = FakeBroker()
    provider = RealTelemetryProvider(SimpleNamespace(broker=broker), settings)

    assert provider.kpi_source == "real"
    assert provider.get_bot_magic() == int(getattr(settings, "magic_number", 0) or 0)
    deals = asyncio.run(provider.get_history_deals(days=30))
    assert broker.calls == [30]
    assert deals == [{"time": 1, "magic": MAGIC, "entry": "OUT", "profit": 1.0}]

    # Broker sans history_deals (ou None) : pas d'erreur, valeurs degradees.
    assert asyncio.run(RealTelemetryProvider(SimpleNamespace(broker=None), settings).get_history_deals(days=5)) is None

    class EmptyBroker:
        async def history_deals(self, days=1):
            return None

    assert asyncio.run(RealTelemetryProvider(SimpleNamespace(broker=EmptyBroker()), settings).get_history_deals()) == []

    # Le snapshot complet fonctionne avec un orchestrateur minimal (sans etat ni risk).
    orchestrator = SimpleNamespace(
        broker=broker,
        state=SimpleNamespace(snapshot=lambda: {}),
        risk=None,
        agents=None,
    )
    full_provider = RealTelemetryProvider(orchestrator, settings)
    snap = asyncio.run(build_kpi_snapshot(full_provider, now=NOW))
    assert snap["source"] == "real" and snap["deals_available"] is True
    # Le seul deal (time=1) est hors fenetre de 30 jours -> aucune cloture retenue.
    assert snap["closed_trades"] == 0 and snap["winrate"] is None
    assert snap["positions_open"] == 0 and snap["equity_curve"] == []


# ---------------------------------------------------------------------------
# Endpoint HTTP
# ---------------------------------------------------------------------------

def _prepare_env(monkeypatch, token=TOKEN):
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    monkeypatch.setenv("API_HOST", "127.0.0.1")
    monkeypatch.setenv("API_ACCESS_TOKEN", token)
    from src.core.config import get_settings

    get_settings.cache_clear()


def _clear_settings_cache():
    from src.core.config import get_settings

    get_settings.cache_clear()


def test_kpi_endpoint_requires_bearer_token(monkeypatch):
    _prepare_env(monkeypatch)
    from src.api.app import app

    try:
        with TestClient(app) as client:
            assert client.get("/api/kpi").status_code == 401
            assert client.get("/api/kpi", headers={"Authorization": "Bearer wrong"}).status_code == 401
            res = client.get("/api/kpi", headers={"Authorization": f"Bearer {TOKEN}"})
            assert res.status_code == 200
            payload = res.json()
            for key in (
                "generated_at",
                "source",
                "bot_state",
                "kill_switch",
                "winrate",
                "winrate_available",
                "wins",
                "losses",
                "closed_trades",
                "sharpe_30d",
                "sharpe_available",
                "daily_pnl_30d",
                "positions_open",
                "positions_bot",
                "positions_manual",
                "equity_curve",
                "equity_curve_points",
                "equity_change_pct",
                "max_drawdown_pct",
                "daily_drawdown_pct",
                "max_drawdown_limit_pct",
                "max_open_positions",
                "is_cent",
                "currency",
                "currency_standard",
            ):
                assert key in payload, key
            assert payload["source"] == "simulation"
            assert isinstance(payload["equity_curve"], list)
            # Simulation : aucune source d'historique de deals -> KPI a None, pas d'erreur.
            assert payload["daily_pnl_30d"] == []
            assert payload["deals_available"] is False and payload["deals_error"] is None
            assert payload["winrate_available"] is False
            assert payload["positions_open"] == 2
    finally:
        _clear_settings_cache()


def test_kpi_endpoint_without_configured_token_fails_closed(monkeypatch):
    _prepare_env(monkeypatch, token="")
    from src.api.app import app

    try:
        with TestClient(app) as client:
            res = client.get("/api/kpi", headers={"Authorization": "Bearer " + "z" * 40})
            assert res.status_code in (401, 503)
    finally:
        _clear_settings_cache()


class _KpiStubHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/api/kpi" and self.headers.get("Authorization") == f"Bearer {TOKEN}":
            body = b'{"source": "real", "winrate_pct": 62.5}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(401)
        self.end_headers()

    def log_message(self, *args):  # silence
        return


def test_launcher_fetch_kpi_sends_bearer_and_parses_json():
    from desktop import launcher

    server = HTTPServer(("127.0.0.1", 0), _KpiStubHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert launcher._fetch_kpi(port, TOKEN, timeout=3.0) == {"source": "real", "winrate_pct": 62.5}
        assert launcher._fetch_kpi(port, "bad-token", timeout=3.0) is None
        assert launcher._fetch_kpi(1, TOKEN, timeout=0.3) is None  # port ferme -> None, jamais d'exception
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)
