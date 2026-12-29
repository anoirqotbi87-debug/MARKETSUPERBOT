"""Non-regression pour la passe de revue de code du 2026-12-29 (couche API).

Couverture :
1. ``POST /api/config`` refuse une configuration rejetee par le moteur de risque :
   statut 409, aucun fichier ``runtime_config.json`` ecrit, aucun echo trompeur.
2. ``POST /api/config`` renvoie l'etat reellement applique (``GET /api/config``).
3. ``POST /api/control/reset-risk`` ne leve pas le kill-switch sans demande
   explicite (``deactivate_kill`` par defaut a ``false``).
4. ``GET /api/health`` derive running/kill_switch/dry_run d'un seul snapshot.
"""

TEST_API_TOKEN = "review-token-0123456789abcdef0123456789"
HEADERS = {"Authorization": f"Bearer {TEST_API_TOKEN}"}


def _make_client(monkeypatch):
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    monkeypatch.setenv("API_ACCESS_TOKEN", TEST_API_TOKEN)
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
        payload["max_daily_loss_pct"] = 50.0
        payload["max_drawdown_pct"] = 80.0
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
