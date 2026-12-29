from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LAUNCHERS = (ROOT / "START_SUPERBOT.bat", ROOT / "start_demo.bat")


def test_gitattributes_enforces_crlf_for_batch_files():
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.bat text eol=crlf" in attributes.splitlines()


def test_batch_files_use_crlf_line_endings():
    for launcher in LAUNCHERS:
        data = launcher.read_bytes()
        assert data.count(b"\n") == data.count(b"\r\n"), launcher.name
        assert b"\n" not in data.replace(b"\r\n", b""), launcher.name


def test_launchers_use_project_python_and_keep_errors_visible():
    for launcher in LAUNCHERS:
        text = launcher.read_text(encoding="utf-8")
        assert 'if exist ".venv\\Scripts\\python.exe"' in text
        assert 'set "PYTHON=.venv\\Scripts\\python.exe"' in text
        assert '"%PYTHON%" -c "import fastapi, uvicorn"' in text
        assert "pause" in text
        assert "--host 127.0.0.1" in text


def test_demo_forces_simulation_and_disables_real_trading():
    text = (ROOT / "start_demo.bat").read_text(encoding="utf-8")
    for setting in (
        "USE_FAKE_BROKER=true",
        "DRY_RUN=true",
        "USE_PAPER_BROKER=false",
        "ALLOW_LIVE_TRADING=false",
        "ALLOW_REAL_CENT_TRADING=false",
    ):
        assert f'set "{setting}"' in text or f"set {setting}" in text, setting
    # La simulation reste isolee des ancres de risque et du journal du bot reel.
    assert 'set "RISK_STATE_PATH=runtime/risk_anchors_demo.json"' in text
    assert 'set "LOG_FILE=logs/demo_bot.log"' in text


def test_launchers_open_dashboard_automatically():
    for launcher in LAUNCHERS:
        text = launcher.read_text(encoding="utf-8")
        assert "scripts\\wait_and_open_dashboard.ps1" in text, launcher.name
        assert "MSB_NO_BROWSER" in text, launcher.name
        assert "/health" in text, launcher.name
    ps1 = (ROOT / "scripts" / "wait_and_open_dashboard.ps1").read_text(encoding="utf-8")
    assert "chrome.exe" in ps1
    assert "--new-window" in ps1
    assert "/health" in ps1
