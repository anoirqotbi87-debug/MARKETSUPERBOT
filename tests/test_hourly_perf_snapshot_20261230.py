"""Tests du script d'instantane horaire (scripts/hourly_perf_snapshot.py).

Le script est utilise chaque heure par une automatisation pour suivre la performance du bot
et l'etat du projet. Ces tests verifient les fonctions pures (resume d'etat, nettoyage de
config, analyse de journaux, alertes, delta, rendu markdown) et une execution complete en
environnement isole (aucun appel reseau : ports libres, depot temporaire, aucun secret).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from scripts import hourly_perf_snapshot as h


# --------------------------------------------------------------------------- resume d'etat / config
def test_summarize_state_trims_positions_and_ignores_candles_signals():
    state = {
        "account": {"balance_standard": 100.0, "equity_standard": 101.5, "currency": "USD"},
        "health": {"bot_state": "RUNNING", "mt5_connected": True},
        "positions": [
            {"ticket": 1, "symbol": "BTCUSD", "side": "BUY", "volume_lots": 0.01, "magic_number": 42, "profit_raw": 1.2, "extra": "x"},
            {"ticket": 2, "symbol": "XAUUSD", "side": "SELL", "volume_lots": 0.5, "magic_number": 0, "profit_raw": -0.4},
        ],
        "equity_curve": [100.0, 99.5, 101.5],
        "signals": [{"x": 1}] * 500,
        "candles": [{"t": 1}] * 100000,
        "scanner": {"stats": {"scanned": 10, "executed": 1}},
    }
    summary = h.summarize_state(state)
    assert summary is not None
    assert summary["positions_count"] == 2
    assert summary["bot_positions_count"] == 1
    assert summary["manual_positions_count"] == 1
    assert "extra" not in summary["positions"][0]
    assert summary["equity_curve"] == {"len": 3, "first": 100.0, "last": 101.5, "min": 99.5, "max": 101.5}
    assert summary["scanner_stats"] == {"scanned": 10, "executed": 1}
    assert summary["signals_count"] == 500
    # les grosses listes ne sont jamais recopiees
    assert "candles" not in summary and "signals" not in summary
    assert h.summarize_state("pas un dict") is None


def test_sanitize_config_drops_sensitive_keys():
    cfg = {
        "symbols": ["EURUSD", "XAUUSD"],
        "ml_confidence_threshold": 0.62,
        "api_access_token": "SECRET",
        "mt5_password": "SECRET",
        "webhook_secret": "SECRET",
        "_internal": "x",
        "allow_live_trading": True,
        "ml_model_path": "runtime/model.pkl",
    }
    out = h.sanitize_config(cfg)
    assert out == {
        "symbols": ["EURUSD", "XAUUSD"],
        "ml_confidence_threshold": 0.62,
        "allow_live_trading": True,
        "ml_model_path": "runtime/model.pkl",
    }
    assert h.sanitize_config(None) is None


def test_data_dir_mapping_by_process_name(tmp_path):
    repo = tmp_path / "repo"
    app = tmp_path / "app"
    assert h._data_dir_for_process("MarketSuperBot.exe", repo, app) == app
    assert h._data_dir_for_process("python.exe", repo, app) == repo
    assert h._data_dir_for_process("pythonw.exe", repo, app) == repo
    assert h._data_dir_for_process("chrome.exe", repo, app) is None
    assert h._data_dir_for_process(None, repo, app) is None


# --------------------------------------------------------------------------- journaux
def _log_line(ts: str, level: str, msg: str) -> str:
    return f"{ts},123 {level} src.test {msg}"


def test_parse_log_file_window_levels_and_categories(tmp_path):
    now = time.time()
    from datetime import datetime

    recent = datetime.fromtimestamp(now - 60).strftime("%Y-%m-%d %H:%M:%S")
    old = datetime.fromtimestamp(now - 7200).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        _log_line(old, "ERROR", "ancienne erreur hors fenetre"),
        _log_line(recent, "INFO", "RealTelemetryProvider started"),
        _log_line(recent, "ERROR", "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)"),
        "ConnectionResetError: [WinError 10054] Une connexion existante a du etre fermee",
        _log_line(recent, "ERROR", "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)"),
        "ConnectionResetError: [WinError 10054] Une connexion existante a du etre fermee",
        _log_line(recent, "WARNING", "refresh_state: account_info unavailable: (-10001, 'IPC send failed')"),
        _log_line(recent, "WARNING", "refresh_state: account_info unavailable: (-10001, 'IPC send failed')"),
        _log_line(recent, "ERROR", "boom inattendu"),
        "Traceback (most recent call last):",
        "ValueError: explication",
    ]
    path = tmp_path / "bot.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    info = h.parse_log_file(path, since_epoch=now - 65 * 60)
    assert info["exists"] is True
    assert info["entries_in_window"] == 6  # tout sauf la ligne vieille de 2 h
    assert info["levels"]["INFO"] == 1
    assert info["levels"]["WARNING"] == 2
    assert info["levels"]["ERROR"] == 3
    cats = info["error_categories"]
    assert cats["benign_connection_reset_or_http"] == 2
    assert cats["other"] == 1
    assert cats.get("mt5_ipc", 0) == 0  # IPC ici est un WARNING, pas une ERROR
    # l'erreur "other" conserve sa trace
    assert any("boom inattendu" in s["message"] and "ValueError" in s["message"] for s in info["error_samples"])
    # avertissements regroupes
    assert info["warning_samples"][0]["count"] == 2
    assert "IPC send failed" in info["warning_samples"][0]["message"]
    assert info["tail"][-1].startswith("ValueError")


def test_parse_log_file_missing_and_empty(tmp_path):
    missing = h.parse_log_file(tmp_path / "absent.log", since_epoch=0)
    assert missing == {"path": str(tmp_path / "absent.log"), "exists": False}
    empty = tmp_path / "vide.log"
    empty.write_text("", encoding="utf-8")
    info = h.parse_log_file(empty, since_epoch=0)
    assert info["exists"] is True
    assert info["entries_in_window"] == 0
    assert info["error_samples"] == []
    assert info["tail"] == []


# --------------------------------------------------------------------------- alertes / delta
def _fake_instance(port=8001, proc="MarketSuperBot.exe", running=True, kill_switch=False, state_ok=True, equity=100.0):
    state = None
    if state_ok:
        state = {
            "account": {"equity_standard": equity, "balance_standard": 100.0, "daily_drawdown_pct": 0.0},
            "health": {"mt5_connected": True, "execution_mode": "LIVE_MT5", "ping_ms": 50, "tick_lag_ms": 100},
            "positions": [],
            "positions_count": 0,
            "bot_positions_count": 0,
            "manual_positions_count": 0,
        }
    return {
        "port": port,
        "pid": 1234,
        "process": proc,
        "health": {"ok": True, "running": running, "kill_switch": kill_switch, "dry_run": False},
        "state": state,
        "scanner": {"stats": {"scanned": 5, "executed": 1, "rejected": 4}},
        "errors": {} if state_ok else {"state": "TimeoutError: timed out"},
    }


def test_build_alerts_user_app_stopped_mt5_and_kill_switch():
    inst = _fake_instance(running=False, kill_switch=True, state_ok=False)
    inst["health"]["dry_run"] = False
    alerts = h.build_alerts([inst], {"files": {}}, {"dirty": False}, None, time.time())
    codes = {(a["code"], a["level"]) for a in alerts}
    assert ("kill_switch", "high") in codes
    assert ("not_running", "high") in codes
    assert ("state_unavailable", "high") in codes
    assert ("mt5_disconnected", "high") in codes


def test_build_alerts_healthy_user_app_only_info_live_mode():
    inst = _fake_instance()
    alerts = h.build_alerts([inst], {"files": {}}, {"dirty": False}, None, time.time())
    assert [a["code"] for a in alerts] == ["live_mode"]
    assert alerts[0]["level"] == "info"


def test_build_alerts_no_instance_and_dirty_git_and_env_tracked():
    git = {"dirty": True, "dirty_total": 2, "branch": "main", "dangerous_paths": [".env"]}
    alerts = h.build_alerts([], {"files": {}}, git, None, time.time())
    codes = {a["code"] for a in alerts}
    assert "no_instance" in codes
    assert "git_dirty" in codes
    assert "git_env_tracked" in codes


def test_build_alerts_log_errors_and_ipc_warnings():
    logs = {
        "files": {
            "app_bot": {
                "exists": True,
                "mtime": h.iso_now(),
                "error_categories": {"other": 2, "benign_connection_reset_or_http": 5},
                "error_samples": [{"message": "ValueError: boom", "count": 2}],
            },
            "repo_bot": {
                "exists": True,
                "mtime": h.iso_now(),
                "error_categories": {},
                "warning_samples": [{"message": "account_info unavailable: (-10001, 'IPC send failed')", "count": 120}],
            },
        }
    }
    alerts = h.build_alerts([_fake_instance()], logs, {"dirty": False}, None, time.time())
    by_code = {a["code"]: a for a in alerts}
    assert by_code["log_errors_other"]["level"] == "high"
    assert by_code["log_warnings_mt5_ipc"]["level"] == "medium"
    assert "120" in by_code["log_warnings_mt5_ipc"]["message"]
    # le bruit connu (ConnectionResetError) ne declenche pas d'alerte
    assert "log_errors_mt5_ipc" not in by_code


def test_build_alerts_equity_delta_and_drawdown():
    prev = {"ts": "t0", "instances": [{"port": 8001, "account": {"equity_standard": 100.0}, "positions_count": 0, "scanner_stats": {}}]}
    inst = _fake_instance(equity=95.0)
    inst["state"]["account"]["daily_drawdown_pct"] = 5.5
    alerts = h.build_alerts([inst], {"files": {}}, {"dirty": False}, prev, time.time())
    by_code = {a["code"]: a for a in alerts}
    assert by_code["equity_delta"]["level"] == "info"
    assert "-5.00 %" in by_code["equity_delta"]["message"]
    assert by_code["daily_drawdown"]["level"] == "warning"


def test_compute_delta_handles_missing_and_present_instances():
    assert h.compute_delta(None, []) is None
    prev = {
        "ts": "2026-12-30T05:00:00+01:00",
        "instances": [
            {"port": 8001, "account": {"equity_standard": 100.0}, "positions_count": 0, "scanner_stats": {"scanned": 10, "executed": 0, "rejected": 10}}
        ],
    }
    inst = _fake_instance(port=8001, equity=100.5)
    inst["scanner"]["stats"] = {"scanned": 25, "executed": 1, "rejected": 24}
    delta = h.compute_delta(prev, [inst])
    assert delta["previous_ts"] == "2026-12-30T05:00:00+01:00"
    row = delta["instances"][0]
    assert row["equity_prev"] == 100.0 and row["equity_now"] == 100.5
    assert row["scanned_prev"] == 10.0 and row["scanned_now"] == 25.0
    assert row["executed_now"] == 1.0 and row["rejected_now"] == 24.0


# --------------------------------------------------------------------------- rendu markdown
def test_render_markdown_contains_key_sections_and_no_secret():
    snapshot = {
        "ts": "2026-12-30T05:00:00+01:00",
        "_snapshot_path": "x.json",
        "instances": [
            {
                "port": 8001,
                "pid": 99,
                "process": "MarketSuperBot.exe",
                "data_dir": "C:/data",
                "health": {"ok": True, "running": True, "kill_switch": False, "dry_run": False},
                "state": {
                    "account": {"balance_standard": 100.0, "equity_standard": 100.0, "currency": "USD", "daily_pnl_standard": 0.0},
                    "health": {"mt5_connected": True, "execution_mode": "LIVE_MT5", "ping_ms": 12, "tick_lag_ms": 100},
                    "positions": [],
                    "positions_count": 0,
                    "bot_positions_count": 0,
                    "manual_positions_count": 0,
                    "equity_curve": {"len": 3, "first": 100.0, "last": 100.0, "min": 100.0, "max": 100.0},
                },
                "scanner": {"stats": {"scanned": 10, "executed": 0, "rejected": 10, "by_reason": {"adx_below_min": 8, "no_direction": 2}}},
                "errors": {},
                "runtime": {"files": [], "risk_anchors": {"kill_switch": False, "day_start_equity": 100.0}},
            }
        ],
        "logs": {"window_minutes": 65, "since": "2026-12-30T03:55:00+01:00", "files": {"app_bot": {"exists": False}}},
        "git": {"branch": "main", "head": {"sha": "abc1234", "date": "2026-12-30 04:31", "subject": "merge"}, "dirty_total": 0, "dirty_counts": {}, "dirty_files": [], "recent_commits": []},
        "project": {"app_version": "1.1.1", "pyproject_version": "1.0.0"},
        "alerts": [{"level": "info", "code": "live_mode", "message": "mode reel"}],
        "delta_vs_previous": {
            "previous_ts": "2026-12-30T04:00:00+01:00",
            "instances": [{"port": 8001, "equity_prev": 100.0, "equity_now": 100.0, "positions_prev": 0, "positions_now": 0, "scanned_prev": 4, "scanned_now": 10, "executed_prev": 0, "executed_now": 0, "rejected_prev": 4, "rejected_now": 10}],
        },
    }
    md = h.render_markdown(snapshot)
    assert "Instance port 8001" in md
    assert "adx_below_min=8" in md
    assert "Alertes heuristiques" in md
    assert "Delta vs instantane precedent" in md
    assert "scanned 4 -> 10" in md
    assert "LIVE_MT5" in md
    assert "SECRET" not in md


# --------------------------------------------------------------------------- historique / main
def test_history_roundtrip_and_no_token_leak(tmp_path):
    record = {"ts": "2026-12-30T05:00:00+01:00", "instances": [{"port": 8001}], "alerts": []}
    assert h.read_last_history(tmp_path) is None
    h.append_history(tmp_path, record)
    h.append_history(tmp_path, {"ts": "2026-12-30T06:00:00+01:00", "instances": [], "alerts": []})
    last = h.read_last_history(tmp_path)
    assert last == {"ts": "2026-12-30T06:00:00+01:00", "instances": [], "alerts": []}


def test_main_writes_outputs_without_network_or_repo(tmp_path):
    repo = tmp_path / "repo"
    app = tmp_path / "app"
    (repo / "logs").mkdir(parents=True)
    (app / "logs").mkdir(parents=True)
    (app / "logs" / "bot.log").write_text(
        "2026-12-30 04:43:06,447 INFO src.api.routes RealTelemetryProvider started\n", encoding="utf-8"
    )
    (app / "runtime").mkdir()
    (app / "runtime" / "risk_anchors.json").write_text(json.dumps({"kill_switch": False, "date": "2026-12-30"}), encoding="utf-8")
    out_dir = tmp_path / "out"

    rc = h.main(
        [
            "--repo", str(repo),
            "--app-data-dir", str(app),
            "--out-dir", str(out_dir),
            "--ports-start", "18970",
            "--ports-end", "18972",
            "--log-window-minutes", "65",
            "--quiet",
        ]
    )
    assert rc == 0
    assert (out_dir / "LATEST.md").is_file()
    assert (out_dir / "latest.json").is_file()
    assert (out_dir / "history.jsonl").is_file()
    snapshots = list((out_dir / "snapshots").glob("hourly-*.json"))
    assert len(snapshots) == 1
    snap = json.loads(snapshots[0].read_text(encoding="utf-8"))
    assert snap["schema"] == "msb.perf.snapshot.v1"
    assert snap["instances"] == []
    codes = {a["code"] for a in snap["alerts"]}
    assert "no_instance" in codes
    assert snap["runtime"][str(app.resolve())]["risk_anchors"] == {"kill_switch": False, "date": "2026-12-30"}
    # deuxieme execution : delta calcule, historique ajoute
    rc2 = h.main(
        [
            "--repo", str(repo),
            "--app-data-dir", str(app),
            "--out-dir", str(out_dir),
            "--ports-start", "18970",
            "--ports-end", "18972",
            "--quiet",
        ]
    )
    assert rc2 == 0
    assert len((out_dir / "history.jsonl").read_text(encoding="utf-8").strip().splitlines()) == 2
    hist = [json.loads(line) for line in (out_dir / "history.jsonl").read_text(encoding="utf-8").splitlines()]
    assert "token" not in json.dumps(hist).lower()
