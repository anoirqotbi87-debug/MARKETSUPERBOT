"""Non-regression pour la passe de revue de code du 2026-12-29 (couche API).

Couverture :
1. ``POST /api/config`` refuse une configuration rejetee par le moteur de risque :
   statut 409, aucun fichier ``runtime_config.json`` ecrit, aucun echo trompeur.
2. ``POST /api/config`` renvoie l'etat reellement applique (``GET /api/config``).
3. ``POST /api/config`` refuse tout elargissement des plafonds de risque au-dela
   du ``.env`` (403).
4. ``POST /api/control/reset-risk`` ne leve pas le kill-switch sans demande
   explicite (``deactivate_kill`` par defaut a ``false``).
5. ``GET /api/health`` derive running/kill_switch/dry_run d'un seul snapshot.
6. ``GET /api/local-session`` refuse une requete relayee par un proxy.
"""

TEST_API_TOKEN = "review-token-0123456789abcdef0123456789"
HEADERS = {"Authorization": f"Bearer {TEST_API_TOKEN}"}
# Plafonds equivalents au .env de production (l'API ne peut que resserrer).
ENVELOPE_ENV = {
    "RISK_PER_TRADE_PCT": "0.5",
    "MAX_DAILY_LOSS_PCT": "10.0",
    "MAX_DRAWDOWN_PCT": "20.0",
    "REAL_CENT_MAX_LOT": "0.01",
    "MAX_OPEN_POSITIONS": "45",
    "MAX_POSITIONS_PER_SYMBOL": "3",
    "MAX_TOTAL_LOTS": "0.75",
    "MAX_STRATEGY_LOTS": "0.10",
    "MAX_MARGIN_USAGE_PCT": "30.0",
    "MAX_SPREAD_POINTS": "700",
}


def _make_client(monkeypatch):
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    monkeypatch.setenv("API_ACCESS_TOKEN", TEST_API_TOKEN)
    for key, value in ENVELOPE_ENV.items():
        monkeypatch.setenv(key, value)
    from src.core.config import get_settings

    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from src.api.app import app

    return TestClient(app)


class _DelegatingProvider:
    """Wraps the real provider so lifecycle calls (start/stop) keep working."""

    def __init__(self, base):
        self._base = base

    def __getattr__(self, name):
        return getattr(self._base, name)


def test_config_refusal_is_not_persisted(monkeypatch, tmp_path):
    """Un refus du provider doit remonter 409 et ne rien ecrire sur disque."""
    monkeypatch.chdir(tmp_path)
    from src.api import routes as routes_mod

    with _make_client(monkeypatch) as client:
        current = client.get("/api/config", headers=HEADERS).json()
        baseline = routes_mod._provider

        class _RefusingProvider(_DelegatingProvider):
            async def set_config(self, config):
                return False

        monkeypatch.setattr(routes_mod, "_provider", _RefusingProvider(baseline))
        payload = dict(current)
        payload["ml_confidence_threshold"] = 0.55
        response = client.post("/api/config", headers=HEADERS, json=payload)

        assert response.status_code == 409
        assert not (tmp_path / "config" / "runtime_config.json").exists()


def test_config_returns_applied_state(monkeypatch, tmp_path):
    """La reponse doit refleter l'etat applique, pas l'echo de la requete."""
    monkeypatch.chdir(tmp_path)
    with _make_client(monkeypatch) as client:
        current = client.get("/api/config", headers=HEADERS).json()
        payload = dict(current)
        payload["max_daily_loss_pct"] = 5.0
        payload["max_drawdown_pct"] = 15.0
        response = client.post("/api/config", headers=HEADERS, json=payload)

        assert response.status_code == 200
        applied = client.get("/api/config", headers=HEADERS).json()
        assert response.json() == applied
        assert applied["max_daily_loss_pct"] == 5.0
        assert (tmp_path / "config" / "runtime_config.json").exists()


def test_config_refuses_risk_envelope_expansion(monkeypatch, tmp_path):
    """Tout plafond soumis au-dessus du .env doit etre refuse (403), sans ecriture."""
    monkeypatch.chdir(tmp_path)
    with _make_client(monkeypatch) as client:
        current = client.get("/api/config", headers=HEADERS).json()
        payload = dict(current)
        payload["max_daily_loss_pct"] = 40.0
        payload["max_drawdown_pct"] = 60.0
        response = client.post("/api/config", headers=HEADERS, json=payload)

        assert response.status_code == 403
        assert "max_daily_loss_pct" in response.json()["detail"]
        assert not (tmp_path / "config" / "runtime_config.json").exists()


def test_local_session_rejects_proxied_requests(monkeypatch):
    """Un en-tete de proxy (X-Forwarded-For / Forwarded / X-Real-IP) invalide le bootstrap."""
    from src.api import routes as routes_mod

    with _make_client(monkeypatch) as client:
        # Force la condition loopback (le TestClient n'a pas d'adresse 127.0.0.1) pour
        # isoler la seule regle testee ici : le rejet des en-tetes de proxy.
        monkeypatch.setattr(routes_mod, "_is_loopback_host", lambda host: True)
        direct = client.get("/api/local-session", headers={"X-MSB-Client": "dashboard"})
        proxied = client.get(
            "/api/local-session",
            headers={"X-MSB-Client": "dashboard", "X-Forwarded-For": "203.0.113.10"},
        )
        forwarded = client.get(
            "/api/local-session",
            headers={"X-MSB-Client": "dashboard", "Forwarded": "for=203.0.113.10"},
        )
        real_ip = client.get(
            "/api/local-session",
            headers={"X-MSB-Client": "dashboard", "X-Real-IP": "203.0.113.10"},
        )

        assert direct.status_code == 200
        assert direct.json() == {"token": TEST_API_TOKEN}
        assert proxied.status_code == 403
        assert forwarded.status_code == 403
        assert real_ip.status_code == 403


def test_reset_risk_requires_explicit_kill_clear(monkeypatch):
    """Sans ``deactivate_kill`` explicite, le kill-switch n'est pas leve."""
    from src.api import routes as routes_mod

    calls: list[bool] = []

    with _make_client(monkeypatch) as client:
        baseline = routes_mod._provider

        class _RecordingProvider(_DelegatingProvider):
            async def control_reset_risk(self, *, clear_kill: bool = False):
                calls.append(clear_kill)
                return {"ok": True, "kill_switch": False, "anchors": {}}

        monkeypatch.setattr(routes_mod, "_provider", _RecordingProvider(baseline))
        empty_body = client.post("/api/control/reset-risk", headers=HEADERS, content=b"")
        explicit = client.post(
            "/api/control/reset-risk", headers=HEADERS, json={"deactivate_kill": True}
        )

        assert empty_body.status_code == 200
        assert explicit.status_code == 200
        assert calls == [False, True]


def test_health_single_snapshot(monkeypatch):
    """``/api/health`` derive running/kill_switch/dry_run d'un seul snapshot."""
    from src.api import routes as routes_mod

    reads: list[int] = []

    with _make_client(monkeypatch) as client:
        baseline = routes_mod._provider

        class _CountingProvider(_DelegatingProvider):
            def get_system_health(self):
                reads.append(1)
                return self._base.get_system_health()

        monkeypatch.setattr(routes_mod, "_provider", _CountingProvider(baseline))
        response = client.get("/health")

        assert response.status_code == 200
        assert len(reads) == 1


def test_reset_consecutive_losses_route_requires_token_and_calls_provider(monkeypatch):
    from src.api import routes as routes_mod

    calls: list[int] = []

    with _make_client(monkeypatch) as client:
        baseline = routes_mod._provider

        class _RecordingProvider(_DelegatingProvider):
            async def control_reset_consecutive_losses(self):
                calls.append(1)
                return {
                    "ok": True,
                    "bot_consecutive_losses": 0,
                    "bot_loss_gate": False,
                    "bot_consec_reset_ts": 123.0,
                    "kill_switch": False,
                }

        monkeypatch.setattr(routes_mod, "_provider", _RecordingProvider(baseline))

        unauthorized = client.post("/api/control/reset-consecutive-losses")
        response = client.post("/api/control/reset-consecutive-losses", headers=HEADERS)

        assert unauthorized.status_code == 401
        assert response.status_code == 200
        assert calls == [1]
        data = response.json()
        assert data["ok"] is True
        assert data["bot_consecutive_losses"] == 0
        assert data["bot_loss_gate"] is False
        assert data["kill_switch"] is False


def test_reset_consecutive_losses_route_returns_503_when_provider_fails(monkeypatch):
    from src.api import routes as routes_mod

    with _make_client(monkeypatch) as client:
        baseline = routes_mod._provider

        class _FailingProvider(_DelegatingProvider):
            async def control_reset_consecutive_losses(self):
                return {"ok": False, "error": "boom"}

        monkeypatch.setattr(routes_mod, "_provider", _FailingProvider(baseline))
        response = client.post("/api/control/reset-consecutive-losses", headers=HEADERS)

        assert response.status_code == 503


def test_health_exposes_paused_bot_state_without_changing_running(monkeypatch):
    from src.api import routes as routes_mod
    from src.api.schemas import BotState, ExecutionMode, SystemHealth

    with _make_client(monkeypatch) as client:
        baseline = routes_mod._provider

        class _PausedProvider(_DelegatingProvider):
            def get_system_health(self):
                return SystemHealth(
                    bot_state=BotState.PAUSED,
                    kill_switch=False,
                    execution_mode=ExecutionMode.PAPER,
                )

        monkeypatch.setattr(routes_mod, "_provider", _PausedProvider(baseline))
        response = client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["running"] is False
        assert data["paused"] is True
        assert data["bot_state"] == "PAUSED"
        assert data["kill_switch"] is False
