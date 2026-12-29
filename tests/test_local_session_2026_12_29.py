from fastapi.testclient import TestClient

from src.api import routes

LOCAL_TOKEN = "local-session-test-token-" + "x" * 32


def _clear_settings_cache():
    from src.core.config import get_settings

    get_settings.cache_clear()


def _prepare_env(monkeypatch, token=LOCAL_TOKEN):
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    monkeypatch.setenv("API_HOST", "127.0.0.1")
    monkeypatch.setenv("API_ACCESS_TOKEN", token)
    _clear_settings_cache()


def test_is_loopback_host_accepts_local_forms_only():
    assert routes._is_loopback_host("127.0.0.1")
    assert routes._is_loopback_host("127.0.0.1:8000")
    assert routes._is_loopback_host("LOCALHOST:8000")
    assert routes._is_loopback_host("localhost")
    assert routes._is_loopback_host("::1")
    assert routes._is_loopback_host("[::1]:8000")
    assert not routes._is_loopback_host("")
    assert not routes._is_loopback_host("testserver")
    assert not routes._is_loopback_host("192.168.1.20:8000")
    assert not routes._is_loopback_host("evil.example.com")
    assert not routes._is_loopback_host("127.0.0.1.evil.com")


def test_local_session_requires_loopback_client_host_and_header(monkeypatch):
    _prepare_env(monkeypatch)
    from src.api.app import app

    try:
        # Client de test non loopback (testserver) : refuse meme avec l'en-tete dashboard.
        with TestClient(app) as client:
            assert client.get("/api/local-session", headers={"X-MSB-Client": "dashboard"}).status_code == 403

        with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50123)) as client:
            # En-tete client absent ou incorrect : refuse.
            assert client.get("/api/local-session").status_code == 403
            assert client.get("/api/local-session", headers={"X-MSB-Client": "other"}).status_code == 403
            # Host non loopback (DNS rebinding) : refuse.
            assert (
                client.get(
                    "/api/local-session",
                    headers={"X-MSB-Client": "dashboard", "Host": "evil.example.com"},
                ).status_code
                == 403
            )
            # Cas nominal : client loopback + Host loopback + en-tete dashboard.
            res = client.get("/api/local-session", headers={"X-MSB-Client": "dashboard"})
            assert res.status_code == 200
            assert res.json() == {"token": LOCAL_TOKEN}
            # Le jeton fourni ouvre bien les routes protegees.
            api = client.get(
                "/api/config",
                headers={"Authorization": f"Bearer {res.json()['token']}"},
            )
            assert api.status_code == 200

        # Client distant (meme avec Host loopback) : refuse.
        with TestClient(app, base_url="http://127.0.0.1:8000", client=("192.168.1.50", 50124)) as client:
            assert client.get("/api/local-session", headers={"X-MSB-Client": "dashboard"}).status_code == 403
    finally:
        _clear_settings_cache()


def test_local_session_fails_closed_without_token_or_non_loopback_server(monkeypatch):
    _prepare_env(monkeypatch, token="")
    from src.api.app import app

    try:
        with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50125)) as client:
            assert client.get("/api/local-session", headers={"X-MSB-Client": "dashboard"}).status_code == 503
    finally:
        _clear_settings_cache()

    _prepare_env(monkeypatch)
    monkeypatch.setenv("API_HOST", "0.0.0.0")
    _clear_settings_cache()
    try:
        with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50126)) as client:
            assert client.get("/api/local-session", headers={"X-MSB-Client": "dashboard"}).status_code == 403
    finally:
        _clear_settings_cache()
