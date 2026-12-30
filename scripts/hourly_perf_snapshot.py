#!/usr/bin/env python3
"""Instantane horaire (LECTURE SEULE) : performance du bot en marche + etat du projet MarketSuperBot.

Ce script est concu pour etre lance chaque heure par une automatisation (Qoder cron) et
manuellement. Il n'ecrit QUE dans son dossier de sortie (``runtime/automations/perf`` par
defaut, ignore par git) et ne modifie JAMAIS le bot, les positions, le kill-switch, ``.env``
ni le depot git.

Ce qu'il collecte :
- instances locales de l'API FastAPI sur 127.0.0.1:8000-8019 (``/health``, jeton local via
  ``/api/local-session`` avec l'en-tete ``X-MSB-Client: dashboard``, puis ``/api/state``,
  ``/api/scanner`` et ``/api/config``). Le jeton n'est JAMAIS ecrit ni affiche ;
- journaux recents (``logs/bot.log`` et ``logs/launcher.log``) du dossier de donnees de
  l'application (``%LOCALAPPDATA%\\MarketSuperBot``) et du depot : comptage par niveau,
  classification des erreurs (bruit connu vs a examiner), echantillons et fin de fichier ;
- fichiers ``runtime/`` du bot (``risk_anchors.json``, listing) ;
- etat git du depot (branche, HEAD, commits recents, fichiers modifies/non versionnes) ;
- alertes heuristiques et comparaison avec l'instantane precedent.

Sorties :
- ``<out>/snapshots/hourly-YYYYMMDD-HHMMSS.json`` : instantane complet ;
- ``<out>/history.jsonl`` : une ligne compacte par instantane (append) ;
- ``<out>/latest.json`` : dernier instantane complet ;
- ``<out>/LATEST.md`` : resume lisible (aussi affiche sur stdout).

Usage :
    .venv\\Scripts\\python.exe scripts\\hourly_perf_snapshot.py
    .venv\\Scripts\\python.exe scripts\\hourly_perf_snapshot.py --repo <chemin> --out-dir <chemin>

Le script ne leve jamais d'exception pour un endpoint injoignable ou un fichier absent :
chaque erreur est consignee dans la section concernee. Code de sortie 0 sauf impossibilite
d'ecrire les sorties.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_PORTS = range(8000, 8020)
LOCAL_CLIENT_HEADERS = {"X-MSB-Client": "dashboard"}
POSITION_KEYS = (
    "ticket",
    "symbol",
    "side",
    "volume_lots",
    "open_price",
    "current_price",
    "sl",
    "tp",
    "profit_raw",
    "profit_standard",
    "ml_confidence",
    "open_time",
    "magic_number",
)
SCANNER_RECORD_KEYS = (
    "id",
    "ts",
    "symbol",
    "side",
    "status",
    "reason_code",
    "detail",
    "confidence",
    "proba",
    "threshold",
    "spread_points",
    "ticket",
    "volume",
    "price",
)
SENSITIVE_KEY_RE = re.compile(r"token|secret|password|passwd|credential|api[_-]?key", re.I)
LOG_LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d{3}\s+(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+(.*)$"
)
BENIGN_ERROR_RE = re.compile(
    r"ConnectionResetError|WinError 10054|_call_connection_lost|Invalid HTTP request|favicon\.ico",
    re.I,
)
MT5_IPC_RE = re.compile(r"IPC send failed|No IPC connection|\bIPC\b")
DANGEROUS_PATH_RE = re.compile(r"(^|/)\.env$", re.I)


# --------------------------------------------------------------------------- utilitaires
def iso_now(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time()).astimezone().isoformat(timespec="seconds")


def iso_from_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _trunc(value: Any, limit: int = 300) -> str:
    text = value if isinstance(value, str) else str(value)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _safe_json_loads(text: str) -> Any:
    try:
        return json.loads(text)
    except Exception:
        return None


def http_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """GET JSON sans jamais lever. Retourne {ok, status, data?, error?, elapsed_s}."""
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - loopback uniquement
            raw = resp.read()
            elapsed = round(time.perf_counter() - t0, 3)
            try:
                data = json.loads(raw.decode("utf-8", "replace"))
            except Exception as exc:  # reponse non JSON
                return {"ok": False, "status": resp.status, "error": f"invalid_json: {_trunc(exc, 120)}", "elapsed_s": elapsed}
            return {"ok": True, "status": resp.status, "data": data, "elapsed_s": elapsed}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "error": f"HTTP {exc.code}", "elapsed_s": round(time.perf_counter() - t0, 3)}
    except Exception as exc:  # timeout, connexion refusee, reset...
        return {
            "ok": False,
            "status": None,
            "error": f"{type(exc).__name__}: {_trunc(exc, 140)}",
            "elapsed_s": round(time.perf_counter() - t0, 3),
        }


def _run(cmd: list[str], cwd: str | Path | None = None, timeout: float = 20.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except Exception as exc:
        return 1, "", f"{type(exc).__name__}: {exc}"


# --------------------------------------------------------------------------- systeme / processus
def netstat_listeners() -> dict[int, int]:
    """Retourne {port: pid} pour les sockets TCP en LISTENING sur loopback / toutes interfaces."""
    rc, out, _ = _run(["netstat", "-ano", "-p", "TCP"], timeout=15)
    listeners: dict[int, int] = {}
    if rc != 0:
        return listeners
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP" or parts[3].upper() != "LISTENING":
            continue
        local = parts[1]
        host, _, port_s = local.rpartition(":")
        if not port_s.isdigit():
            continue
        pid_s = parts[4]
        if not pid_s.isdigit():
            continue
        host = host.strip("[]")
        if host in ("127.0.0.1", "0.0.0.0", "::1", "::"):
            listeners.setdefault(int(port_s), int(pid_s))
    return listeners


def process_name(pid: int) -> str | None:
    rc, out, _ = _run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], timeout=10)
    if rc != 0 or not out.strip():
        return None
    first = out.strip().splitlines()[0]
    if first.startswith('"'):
        return first.split('"')[1]
    return first.split(",")[0].strip() or None


# --------------------------------------------------------------------------- collecte API
def _trim_position(pos: Any) -> dict[str, Any]:
    if not isinstance(pos, dict):
        return {"raw": _trunc(pos, 200)}
    return {k: pos.get(k) for k in POSITION_KEYS if k in pos}


def summarize_state(data: Any) -> dict[str, Any] | None:
    """Reduit /api/state (sans candles ni signals) en resume exploitable."""
    if not isinstance(data, dict):
        return None
    account = data.get("account") if isinstance(data.get("account"), dict) else {}
    health = data.get("health") if isinstance(data.get("health"), dict) else {}
    positions = data.get("positions") if isinstance(data.get("positions"), list) else []
    curve = data.get("equity_curve") if isinstance(data.get("equity_curve"), list) else []
    signals = data.get("signals") if isinstance(data.get("signals"), list) else []
    scanner = data.get("scanner") if isinstance(data.get("scanner"), dict) else {}
    numeric_curve = [float(x) for x in curve if isinstance(x, (int, float))]
    trimmed_positions = [_trim_position(p) for p in positions]
    bot_positions = [p for p in trimmed_positions if p.get("magic_number") not in (0, None)]
    manual_positions = [p for p in trimmed_positions if p.get("magic_number") in (0, None)]
    return {
        "account": account,
        "health": health,
        "positions": trimmed_positions,
        "positions_count": len(trimmed_positions),
        "bot_positions_count": len(bot_positions),
        "manual_positions_count": len(manual_positions),
        "equity_curve": {
            "len": len(curve),
            "first": numeric_curve[0] if numeric_curve else None,
            "last": numeric_curve[-1] if numeric_curve else None,
            "min": min(numeric_curve) if numeric_curve else None,
            "max": max(numeric_curve) if numeric_curve else None,
        },
        "signals_count": len(signals),
        "scanner_stats": scanner.get("stats") if scanner else None,
    }


def summarize_scanner(data: Any, records_keep: int = 12) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    records = data.get("records") if isinstance(data.get("records"), list) else []
    trimmed = []
    for rec in records[:records_keep]:
        if isinstance(rec, dict):
            trimmed.append({k: rec.get(k) for k in SCANNER_RECORD_KEYS if k in rec})
    return {
        "stats": data.get("stats"),
        "max_seq": data.get("max_seq"),
        "records_total_returned": len(records),
        "records_last": trimmed,
    }


def sanitize_config(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    out: dict[str, Any] = {}
    for key, value in data.items():
        if str(key).startswith("_") or SENSITIVE_KEY_RE.search(str(key)):
            continue
        out[key] = value
    return out


def _data_dir_for_process(proc: str | None, repo: Path, app_data_dir: Path) -> Path | None:
    if not proc:
        return None
    low = proc.lower()
    if low == "marketsuperbot.exe":
        return app_data_dir
    if low in ("python.exe", "pythonw.exe", "uvicorn.exe"):
        return repo
    return None


def collect_instance(
    port: int,
    pid: int | None,
    proc: str | None,
    repo: Path,
    app_data_dir: Path,
    timeout_state: float,
) -> dict[str, Any]:
    base = f"http://127.0.0.1:{port}"
    inst: dict[str, Any] = {
        "port": port,
        "pid": pid,
        "process": proc,
        "base_url": base,
        "data_dir": str(_data_dir_for_process(proc, repo, app_data_dir)) if proc else None,
        "errors": {},
    }
    health = http_json(base + "/health", timeout=3.0)
    inst["health_http"] = {k: v for k, v in health.items() if k != "data"}
    inst["health"] = health.get("data") if health.get("ok") else None
    if not health.get("ok"):
        inst["errors"]["health"] = health.get("error")

    if inst["health"] is None:
        return inst

    session = http_json(base + "/api/local-session", headers=LOCAL_CLIENT_HEADERS, timeout=4.0)
    token = None
    if session.get("ok") and isinstance(session.get("data"), dict):
        tok = session["data"].get("token")
        if isinstance(tok, str) and tok:
            token = tok
    inst["local_session_ok"] = token is not None
    if token is None:
        inst["errors"]["local_session"] = session.get("error") or "no_token"

    headers = {"Authorization": f"Bearer {token}"} if token else {}

    # /api/state (peut etre lent/timeout sur une instance bloquee)
    state = http_json(base + "/api/state", headers=headers, timeout=timeout_state)
    inst["state_http"] = {k: v for k, v in state.items() if k != "data"}
    if state.get("ok"):
        inst["state"] = summarize_state(state.get("data"))
    else:
        inst["state"] = None
        inst["errors"]["state"] = state.get("error")

    # /api/scanner
    scanner = http_json(base + "/api/scanner?limit=100", headers=headers, timeout=8.0)
    inst["scanner_http"] = {k: v for k, v in scanner.items() if k != "data"}
    if scanner.get("ok"):
        inst["scanner"] = summarize_scanner(scanner.get("data"))
    else:
        inst["scanner"] = None
        inst["errors"]["scanner"] = scanner.get("error")

    # /api/config (champs non sensibles uniquement)
    cfg = http_json(base + "/api/config", headers=headers, timeout=8.0)
    inst["config_http"] = {k: v for k, v in cfg.items() if k != "data"}
    if cfg.get("ok"):
        inst["config"] = sanitize_config(cfg.get("data"))
    else:
        inst["config"] = None
        inst["errors"]["config"] = cfg.get("error")
    return inst


def discover_instances(
    repo: Path,
    app_data_dir: Path,
    ports: range,
    timeout_state: float,
) -> list[dict[str, Any]]:
    listeners = netstat_listeners()
    found: list[dict[str, Any]] = []
    for port in ports:
        pid = listeners.get(port)
        if pid is None:
            continue
        proc = process_name(pid)
        inst = collect_instance(port, pid, proc, repo, app_data_dir, timeout_state)
        # Ne garder que les ports qui repondent vraiment comme une API MarketSuperBot.
        health = inst.get("health")
        if isinstance(health, dict) and "ok" in health:
            found.append(inst)
    return found


# --------------------------------------------------------------------------- journaux
def parse_log_file(
    path: Path,
    since_epoch: float,
    max_bytes: int = 1_500_000,
    tail_lines: int = 8,
) -> dict[str, Any]:
    """Analyse un fichier de log : entrees de la fenetre, niveaux, categories d'erreur, tail."""
    info: dict[str, Any] = {"path": str(path), "exists": path.is_file()}
    if not path.is_file():
        return info
    try:
        stat = path.stat()
        info["size"] = stat.st_size
        info["mtime"] = iso_from_ts(stat.st_mtime)
        with path.open("rb") as fh:
            if stat.st_size > max_bytes:
                fh.seek(stat.st_size - max_bytes)
                raw = fh.read()
                info["truncated"] = True
            else:
                raw = fh.read()
                info["truncated"] = False
        text = raw.decode("utf-8", "replace")
        lines = text.splitlines()
        info["tail"] = [_trunc(line, 240) for line in lines if line.strip()][-tail_lines:]

        levels: dict[str, int] = {}
        entries_window = 0
        categories: dict[str, int] = {}
        warn_counts: dict[str, dict[str, Any]] = {}
        error_samples: list[dict[str, Any]] = []
        error_seen: dict[str, dict[str, Any]] = {}
        benign_count = 0

        current: dict[str, Any] | None = None

        def finalize(entry: dict[str, Any] | None) -> None:
            nonlocal entries_window, benign_count
            if entry is None:
                return
            ts_epoch = entry["epoch"]
            if ts_epoch is None or ts_epoch < since_epoch:
                return
            entries_window += 1
            lvl = entry["level"]
            levels[lvl] = levels.get(lvl, 0) + 1
            msg = entry["message"]
            full = msg + "\n" + "\n".join(entry["extra"])
            if lvl in ("ERROR", "CRITICAL"):
                if BENIGN_ERROR_RE.search(full):
                    categories["benign_connection_reset_or_http"] = categories.get("benign_connection_reset_or_http", 0) + 1
                    benign_count += 1
                else:
                    if MT5_IPC_RE.search(full):
                        categories["mt5_ipc"] = categories.get("mt5_ipc", 0) + 1
                    else:
                        categories["other"] = categories.get("other", 0) + 1
                    key = _trunc(msg + (" | " + entry["extra"][-1] if entry["extra"] else ""), 320)
                    slot = error_seen.get(key)
                    if slot is None:
                        error_seen[key] = {"message": key, "count": 1}
                    else:
                        slot["count"] += 1
            elif lvl == "WARNING":
                # regroupe les messages identiques a chiffres pres (ex: IPC send failed repete)
                key = re.sub(r"-?\d+", "#", _trunc(msg, 160))
                slot = warn_counts.get(key)
                if slot is None:
                    warn_counts[key] = {"message": _trunc(msg, 200), "count": 1}
                else:
                    slot["count"] += 1

        for line in lines:
            m = LOG_LINE_RE.match(line)
            if m:
                finalize(current)
                stamp, level, message = m.group(1), m.group(2), m.group(3)
                try:
                    epoch = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").timestamp()
                except ValueError:
                    epoch = None
                current = {"epoch": epoch, "level": level, "message": message, "extra": []}
            elif current is not None and len(current["extra"]) < 12:
                current["extra"].append(line[:600])
        finalize(current)

        info["entries_in_window"] = entries_window
        info["levels"] = levels
        info["error_categories"] = categories
        info["warnings_count"] = levels.get("WARNING", 0)
        info["errors_count"] = levels.get("ERROR", 0) + levels.get("CRITICAL", 0)
        info["benign_errors_count"] = benign_count
        info["warning_samples"] = [
            slot for _, slot in sorted(warn_counts.items(), key=lambda kv: -kv[1]["count"])[:6]
        ]
        info["error_samples"] = [
            slot for _, slot in sorted(error_seen.items(), key=lambda kv: -kv[1]["count"])[:8]
        ]
    except Exception as exc:  # fichier verrouille, etc.
        info["error"] = f"{type(exc).__name__}: {_trunc(exc, 160)}"
    return info


def scan_logs(repo: Path, app_data_dir: Path, window_minutes: float) -> dict[str, Any]:
    since_epoch = time.time() - window_minutes * 60.0
    targets = {
        "app_bot": app_data_dir / "logs" / "bot.log",
        "app_launcher": app_data_dir / "logs" / "launcher.log",
        "repo_bot": repo / "logs" / "bot.log",
        "repo_launcher": repo / "logs" / "launcher.log",
    }
    return {
        "window_minutes": window_minutes,
        "since": iso_now(since_epoch),
        "files": {name: parse_log_file(path, since_epoch) for name, path in targets.items()},
    }


# --------------------------------------------------------------------------- runtime / git / projet
def runtime_info(data_dir: Path) -> dict[str, Any]:
    rt = data_dir / "runtime"
    out: dict[str, Any] = {"data_dir": str(data_dir), "runtime_dir": str(rt), "runtime_exists": rt.is_dir(), "files": []}
    if rt.is_dir():
        try:
            for f in sorted(rt.iterdir()):
                if f.is_file():
                    st = f.stat()
                    out["files"].append({"name": f.name, "size": st.st_size, "mtime": iso_from_ts(st.st_mtime)})
        except Exception as exc:
            out["list_error"] = _trunc(exc, 160)
    anchors = rt / "risk_anchors.json"
    if anchors.is_file():
        try:
            out["risk_anchors"] = json.loads(anchors.read_text(encoding="utf-8", errors="replace"))
        except Exception as exc:
            out["risk_anchors_error"] = _trunc(exc, 160)
    demo_anchors = rt / "risk_anchors_demo.json"
    if demo_anchors.is_file():
        try:
            out["risk_anchors_demo"] = json.loads(demo_anchors.read_text(encoding="utf-8", errors="replace"))
        except Exception as exc:
            out["risk_anchors_demo_error"] = _trunc(exc, 160)
    return out


def git_state(repo: Path) -> dict[str, Any]:
    state: dict[str, Any] = {"repo": str(repo)}
    rc, branch, _ = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo)
    state["branch"] = branch.strip() if rc == 0 else None
    rc, head, _ = _run(["git", "log", "-1", "--pretty=format:%h|%ad|%s", "--date=format:%Y-%m-%d %H:%M"], cwd=repo)
    if rc == 0 and "|" in head:
        sha, when, subject = head.split("|", 2)
        state["head"] = {"sha": sha, "date": when, "subject": subject}
    else:
        state["head"] = None
    rc, log, _ = _run(["git", "log", "-8", "--pretty=format:%h %ad %s", "--date=format:%Y-%m-%d %H:%M"], cwd=repo)
    state["recent_commits"] = [line for line in log.splitlines() if line.strip()] if rc == 0 else []
    rc, porcelain, _ = _run(["git", "status", "--porcelain"], cwd=repo)
    entries: list[dict[str, str]] = []
    counts = {"modified": 0, "staged": 0, "untracked": 0, "deleted": 0, "other": 0}
    if rc == 0:
        for line in porcelain.splitlines():
            if len(line) < 4:
                continue
            xy, path = line[:2], line[3:].strip()
            if xy == "??":
                counts["untracked"] += 1
                kind = "untracked"
            elif "D" in xy:
                counts["deleted"] += 1
                kind = "deleted"
            elif xy[0] not in (" ", "?"):
                counts["staged"] += 1
                kind = "staged"
            elif xy[1] != " ":
                counts["modified"] += 1
                kind = "modified"
            else:
                counts["other"] += 1
                kind = "other"
            entries.append({"status": xy.strip() or "??", "kind": kind, "path": path})
    state["dirty_counts"] = counts
    state["dirty_total"] = len(entries)
    state["dirty_files"] = entries[:25]
    state["dangerous_paths"] = [e["path"] for e in entries if DANGEROUS_PATH_RE.search(e["path"])]
    state["dirty"] = bool(entries)
    rc, tag, _ = _run(["git", "describe", "--tags", "--abbrev=0"], cwd=repo)
    state["latest_tag"] = tag.strip() if rc == 0 and tag.strip() else None
    return state


def project_info(repo: Path) -> dict[str, Any]:
    info: dict[str, Any] = {}
    launcher = repo / "desktop" / "launcher.py"
    if launcher.is_file():
        try:
            text = launcher.read_text(encoding="utf-8", errors="replace")
            m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
            info["app_version"] = m.group(1) if m else None
        except Exception as exc:
            info["app_version_error"] = _trunc(exc, 120)
    pyproject = repo / "pyproject.toml"
    if pyproject.is_file():
        try:
            m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8", errors="replace"), re.M)
            info["pyproject_version"] = m.group(1) if m else None
        except Exception as exc:
            info["pyproject_error"] = _trunc(exc, 120)
    release_dir = repo / "release"
    artifacts = []
    if release_dir.is_dir():
        for name in ("MarketSuperBot-Setup.exe", "MarketSuperBot-Portable.zip", "SHA256SUMS.txt"):
            f = release_dir / name
            if f.is_file():
                st = f.stat()
                artifacts.append({"name": name, "size": st.st_size, "mtime": iso_from_ts(st.st_mtime)})
    info["release_artifacts"] = artifacts
    docs = repo / "docs"
    info["docs_count"] = sum(1 for _ in docs.glob("*.md")) if docs.is_dir() else 0
    return info


# --------------------------------------------------------------------------- alertes
def _num(d: Any, key: str, default: float | None = None) -> float | None:
    if not isinstance(d, dict):
        return default
    value = d.get(key)
    if isinstance(value, (int, float)):
        return float(value)
    return default


def build_alerts(
    instances: list[dict[str, Any]],
    logs: dict[str, Any],
    git: dict[str, Any],
    previous: dict[str, Any] | None,
    now_epoch: float,
) -> list[dict[str, str]]:
    alerts: list[dict[str, str]] = []

    def add(level: str, code: str, message: str) -> None:
        alerts.append({"level": level, "code": code, "message": message})

    if not instances:
        add("high", "no_instance", "Aucune instance MarketSuperBot ne repond sur 127.0.0.1:8000-8019.")

    prev_by_port: dict[int, dict[str, Any]] = {}
    if isinstance(previous, dict):
        for item in previous.get("instances") or []:
            if isinstance(item, dict) and isinstance(item.get("port"), int):
                prev_by_port[item["port"]] = item

    for inst in instances:
        port = inst.get("port")
        proc = (inst.get("process") or "").lower()
        is_user_app = proc == "marketsuperbot.exe"
        health = inst.get("health") if isinstance(inst.get("health"), dict) else {}
        state = inst.get("state") if isinstance(inst.get("state"), dict) else None
        account = (state or {}).get("account") or {}
        shealth = (state or {}).get("health") or {}
        anchors = (inst.get("runtime") or {}).get("risk_anchors") if isinstance(inst.get("runtime"), dict) else None
        tag = f"port {port} ({inst.get('process')})"

        if not health.get("ok", True):
            add("warning", "health_failed", f"{tag} : /health en echec.")
        running = health.get("running")
        ks = health.get("kill_switch")
        if ks:
            kill_reason = (
                shealth.get("kill_reason")
                or health.get("kill_reason")
                or (anchors.get("kill_reason") if isinstance(anchors, dict) else None)
            )
            add("high" if is_user_app else "medium", "kill_switch", f"{tag} : kill-switch actif (kill_reason={kill_reason}).")
        if running is False:
            add("high" if is_user_app else "medium", "not_running", f"{tag} : bot arrete (running=false).")
        if is_user_app:
            if shealth.get("mt5_connected") is False or (state is None and not health.get("dry_run", False)):
                add("high", "mt5_disconnected", f"{tag} : MT5 non connecte.")
            if inst.get("state") is None:
                add("high", "state_unavailable", f"{tag} : /api/state indisponible ({inst.get('errors', {}).get('state')}).")
            if health.get("dry_run") is False and shealth.get("execution_mode") == "LIVE_MT5":
                add("info", "live_mode", f"{tag} : mode reel LIVE_MT5 actif (dry_run=false).")
        elif inst.get("state") is None:
            add("low", "state_unavailable", f"{tag} : /api/state indisponible ({inst.get('errors', {}).get('state')}).")

        ping = _num(shealth, "ping_ms") or _num(health, "ping_ms")
        if ping is not None and ping > 1500:
            add("warning", "ping_high", f"{tag} : ping MT5 eleve ({ping:.0f} ms).")
        lag = _num(shealth, "tick_lag_ms")
        if lag is not None and lag > 15000:
            add("warning", "tick_lag_high", f"{tag} : tick lag eleve ({lag:.0f} ms).")

        if account:
            dd = _num(account, "daily_drawdown_pct") or 0.0
            bdd = _num(account, "bot_drawdown_pct") or 0.0
            bdl = _num(account, "bot_daily_loss_pct") or 0.0
            consec = _num(account, "bot_consecutive_losses") or 0.0
            if dd >= 5:
                if ks:
                    add("info", "daily_drawdown", f"{tag} : drawdown journalier compte {dd:.2f} % (fige, kill-switch deja actif).")
                else:
                    add("warning" if dd < 8 else "high", "daily_drawdown", f"{tag} : drawdown journalier compte {dd:.2f} %.")
            if bdd >= 5:
                add("warning" if bdd < 10 else "high", "bot_drawdown", f"{tag} : drawdown bot {bdd:.2f} %.")
            if bdl >= 3:
                add("warning", "bot_daily_loss", f"{tag} : perte journaliere bot {bdl:.2f} %.")
            if consec >= 2:
                add("warning", "consecutive_losses", f"{tag} : {consec:.0f} SL consecutifs.")
            margin_level = _num(account, "account_margin_level_pct")
            if margin_level is not None and 0 < margin_level < 400:
                add("warning", "margin_level_low", f"{tag} : niveau de marge {margin_level:.0f} %.")

        positions = (state or {}).get("positions") or []
        if positions:
            add("info", "positions_open", f"{tag} : {len(positions)} position(s) ouverte(s).")
            for p in positions:
                if not p.get("sl") and not p.get("tp"):
                    add("info", "position_no_sl_tp", f"{tag} : position {p.get('ticket')} {p.get('symbol')} sans SL ni TP.")

        equity = _num(account, "equity_standard")
        prev = prev_by_port.get(port)
        if prev and equity is not None:
            prev_eq = _num(prev.get("account"), "equity_standard")
            if prev_eq and abs(prev_eq) > 1e-9:
                delta_pct = (equity - prev_eq) / abs(prev_eq) * 100.0
                if abs(delta_pct) >= 1.0:
                    add("info", "equity_delta", f"{tag} : equity {prev_eq:.2f} -> {equity:.2f} ({delta_pct:+.2f} % vs instantane precedent).")

    for name, info in (logs.get("files") or {}).items():
        if not isinstance(info, dict) or not info.get("exists"):
            continue
        cats = info.get("error_categories") or {}
        other = int(cats.get("other", 0))
        ipc = int(cats.get("mt5_ipc", 0))
        if other > 0:
            sample = (info.get("error_samples") or [{}])[0].get("message", "")
            add("high" if "app_" in name else "medium", "log_errors_other", f"{name} : {other} erreur(s) a examiner dans la fenetre ({_trunc(sample, 140)}).")
        if ipc > 0:
            add("medium", "log_errors_mt5_ipc", f"{name} : {ipc} erreur(s) IPC MT5 dans la fenetre.")
        ipc_warnings = sum(
            int(s.get("count", 0))
            for s in (info.get("warning_samples") or [])
            if isinstance(s, dict) and MT5_IPC_RE.search(str(s.get("message", "")))
        )
        if ipc_warnings >= 50:
            add(
                "medium",
                "log_warnings_mt5_ipc",
                f"{name} : {ipc_warnings} avertissement(s) IPC MT5 (account_info unavailable) dans la fenetre.",
            )
        if name in ("app_bot", "app_launcher") and info.get("mtime"):
            try:
                mtime_epoch = datetime.fromisoformat(info["mtime"]).timestamp()
                if now_epoch - mtime_epoch > 3 * 3600:
                    add("warning", "app_log_stale", f"{name} : aucun evenement depuis {info['mtime']} (plus de 3 h).")
            except Exception:
                pass

    if git.get("dirty"):
        add("info", "git_dirty", f"Depot : {git.get('dirty_total')} fichier(s) modifie(s)/non versionne(s) sur {git.get('branch')}.")
    if git.get("dangerous_paths"):
        add("high", "git_env_tracked", f"Depot : fichier .env present dans git status ({git.get('dangerous_paths')}).")
    return alerts


# --------------------------------------------------------------------------- resume / sortie
def compact_instance(inst: dict[str, Any]) -> dict[str, Any]:
    health = inst.get("health") if isinstance(inst.get("health"), dict) else {}
    state = inst.get("state") if isinstance(inst.get("state"), dict) else None
    account = (state or {}).get("account") or {}
    shealth = (state or {}).get("health") or {}
    scanner = inst.get("scanner") if isinstance(inst.get("scanner"), dict) else None
    return {
        "port": inst.get("port"),
        "pid": inst.get("pid"),
        "process": inst.get("process"),
        "data_dir": inst.get("data_dir"),
        "health_ok": health.get("ok"),
        "running": health.get("running"),
        "kill_switch": health.get("kill_switch"),
        "dry_run": health.get("dry_run"),
        "state_ok": state is not None,
        "state_error": (inst.get("errors") or {}).get("state"),
        "account": account,
        "health": shealth or health,
        "positions_count": (state or {}).get("positions_count", 0) if state else None,
        "bot_positions_count": (state or {}).get("bot_positions_count", 0) if state else None,
        "manual_positions_count": (state or {}).get("manual_positions_count", 0) if state else None,
        "equity_curve": (state or {}).get("equity_curve") if state else None,
        "scanner_stats": (scanner or {}).get("stats") if scanner else None,
        "errors": inst.get("errors") or {},
    }


def history_record(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "ts": snapshot["ts"],
        "ts_epoch": snapshot["ts_epoch"],
        "instances": [compact_instance(i) for i in snapshot.get("instances") or []],
        "alerts": snapshot.get("alerts") or [],
        "git": {
            "branch": (snapshot.get("git") or {}).get("branch"),
            "head": ((snapshot.get("git") or {}).get("head") or {}).get("sha"),
            "dirty_total": (snapshot.get("git") or {}).get("dirty_total"),
        },
        "logs": {
            name: {
                "exists": bool(info.get("exists")),
                "entries_in_window": info.get("entries_in_window", 0),
                "levels": info.get("levels") or {},
                "error_categories": info.get("error_categories") or {},
            }
            for name, info in ((snapshot.get("logs") or {}).get("files") or {}).items()
            if isinstance(info, dict)
        },
    }


def _fmt(value: Any, digits: int = 2, unit: str = "") -> str:
    if isinstance(value, bool) or value is None:
        return "-" if value is None else str(value).lower()
    if isinstance(value, (int, float)):
        return f"{value:.{digits}f}{unit}"
    return str(value)


def _fmt_count(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return str(int(round(value)))
    return str(value)


def _fmt_stats(stats: Any) -> str:
    if not isinstance(stats, dict):
        return "n/a"
    parts = [
        f"scanned={stats.get('scanned', '?')}",
        f"executed={stats.get('executed', '?')}",
        f"rejected={stats.get('rejected', '?')}",
        f"blocked={stats.get('blocked', '?')}",
        f"failed={stats.get('failed', '?')}",
        f"signals={stats.get('signals', '?')}",
    ]
    by_reason = stats.get("by_reason")
    if isinstance(by_reason, dict) and by_reason:
        top = sorted(by_reason.items(), key=lambda kv: -kv[1] if isinstance(kv[1], (int, float)) else 0)[:6]
        parts.append("rejets: " + ", ".join(f"{k}={v}" for k, v in top))
    return "; ".join(parts)


def render_markdown(snapshot: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"# Instantane MarketSuperBot — {snapshot['ts']}")
    lines.append("")
    lines.append(f"- Fenetre journaux : {snapshot['logs'].get('window_minutes')} min (depuis {snapshot['logs'].get('since')})")
    git = snapshot.get("git") or {}
    head = git.get("head") or {}
    lines.append(
        f"- Depot : branche `{git.get('branch')}` @ `{head.get('sha')}` ({head.get('date')} — {head.get('subject')})"
        f" ; modifs={git.get('dirty_total')} ; tag={git.get('latest_tag')}"
    )
    proj = snapshot.get("project") or {}
    lines.append(f"- Application : version {proj.get('app_version')} (pyproject {proj.get('pyproject_version')})")
    lines.append("")

    instances = snapshot.get("instances") or []
    if not instances:
        lines.append("## Instances")
        lines.append("")
        lines.append("Aucune instance MarketSuperBot detectee sur 127.0.0.1:8000-8019.")
        lines.append("")
    for inst in instances:
        health = inst.get("health") if isinstance(inst.get("health"), dict) else {}
        state = inst.get("state") if isinstance(inst.get("state"), dict) else None
        account = (state or {}).get("account") or {}
        shealth = (state or {}).get("health") or {}
        scanner = inst.get("scanner") if isinstance(inst.get("scanner"), dict) else None
        lines.append(f"## Instance port {inst.get('port')} — {inst.get('process')} (PID {inst.get('pid')})")
        lines.append("")
        lines.append(f"- Dossier de donnees : `{inst.get('data_dir')}`")
        lines.append(
            "- Health : running={} kill_switch={} dry_run={} mode={} mt5={} ping={}ms tick_lag={}ms agents={}".format(
                _fmt(health.get("running")),
                _fmt(health.get("kill_switch")),
                _fmt(health.get("dry_run")),
                shealth.get("execution_mode", "-"),
                _fmt(shealth.get("mt5_connected")),
                _fmt(shealth.get("ping_ms"), 0),
                _fmt(shealth.get("tick_lag_ms"), 0),
                ",".join(shealth.get("active_agents") or []) or "-",
            )
        )
        if health.get("kill_reason") or shealth.get("kill_reason"):
            lines.append(f"- Kill reason : {shealth.get('kill_reason') or health.get('kill_reason')}")
        if state:
            lines.append(
                "- Compte : solde {} {} equity {} pnl_jour {} ({}) flottant {} marge_libre {} niveau_marge {} %".format(
                    _fmt(account.get("balance_standard")),
                    account.get("currency", ""),
                    _fmt(account.get("equity_standard")),
                    _fmt(account.get("daily_pnl_standard")),
                    account.get("account_mode", "-"),
                    _fmt(account.get("floating_pnl_standard")),
                    _fmt(account.get("margin_free_raw")),
                    _fmt(account.get("account_margin_level_pct"), 0),
                )
            )
            lines.append(
                "- Risque bot : pnl_jour {} perte_jour {} % drawdown_bot {} % drawdown_compte {} % SL_consecutifs {} garde={}".format(
                    _fmt(account.get("bot_pnl_today_standard")),
                    _fmt(account.get("bot_daily_loss_pct")),
                    _fmt(account.get("bot_drawdown_pct")),
                    _fmt(account.get("daily_drawdown_pct")),
                    _fmt(account.get("bot_consecutive_losses"), 0),
                    _fmt(account.get("bot_guard_enabled")),
                )
            )
            curve = state.get("equity_curve") or {}
            lines.append(
                "- Courbe equity : n={} premier={} dernier={} min={} max={}".format(
                    curve.get("len"), _fmt(curve.get("first")), _fmt(curve.get("last")), _fmt(curve.get("min")), _fmt(curve.get("max"))
                )
            )
            lines.append(
                "- Positions : {} (bot {}, manuelles {})".format(
                    state.get("positions_count"), state.get("bot_positions_count"), state.get("manual_positions_count")
                )
            )
            for p in state.get("positions") or []:
                lines.append(
                    "  - ticket {} {} {} {} lots @ {} (actuel {}) SL {} TP {} PnL {} (std {}) magic {}".format(
                        p.get("ticket"), p.get("symbol"), p.get("side"), p.get("volume_lots"), p.get("open_price"),
                        p.get("current_price"), p.get("sl"), p.get("tp"), p.get("profit_raw"), p.get("profit_standard"),
                        p.get("magic_number"),
                    )
                )
        else:
            lines.append(f"- /api/state indisponible : {inst.get('errors', {}).get('state')}")
        if scanner:
            lines.append(f"- Scanner : {_fmt_stats(scanner.get('stats'))}")
        elif inst.get("errors", {}).get("scanner"):
            lines.append(f"- Scanner indisponible : {inst['errors']['scanner']}")
        if inst.get("errors"):
            other = {k: v for k, v in inst["errors"].items() if k not in ("state",)}
            if other:
                lines.append(f"- Erreurs endpoints : {json.dumps(other, ensure_ascii=False, default=str)}")
        rt = inst.get("runtime")
        if isinstance(rt, dict):
            anchors = rt.get("risk_anchors") if isinstance(rt.get("risk_anchors"), dict) else None
            if anchors:
                lines.append(
                    "- risk_anchors : date={} kill_switch={} kill_reason={} day_start_equity={} peak_equity={} bot_peak_pnl={}".format(
                        anchors.get("date"), anchors.get("kill_switch"), anchors.get("kill_reason"),
                        anchors.get("day_start_equity"), anchors.get("peak_equity"), anchors.get("bot_peak_pnl"),
                    )
                )
            lines.append(f"- runtime/ : {len(rt.get('files') or [])} fichier(s)")
        lines.append("")

    lines.append("## Journaux (fenetre)")
    lines.append("")
    for name, info in ((snapshot.get("logs") or {}).get("files") or {}).items():
        if not isinstance(info, dict) or not info.get("exists"):
            lines.append(f"- **{name}** : absent")
            continue
        levels = info.get("levels") or {}
        cats = info.get("error_categories") or {}
        lines.append(
            "- **{}** : {} entree(s) ({}), erreurs={} (dont bruit connu={}, ipc_mt5={}, autres={}), avertissements={}, taille={} o (mtime {})".format(
                name,
                info.get("entries_in_window", 0),
                ", ".join(f"{k}={v}" for k, v in sorted(levels.items())) or "aucun niveau",
                info.get("errors_count", 0),
                info.get("benign_errors_count", 0),
                cats.get("mt5_ipc", 0),
                cats.get("other", 0),
                info.get("warnings_count", 0),
                info.get("size", 0),
                info.get("mtime", "-"),
            )
        )
        for sample in info.get("error_samples") or []:
            lines.append(f"  - ERREUR x{sample.get('count')} : {sample.get('message')}")
        for sample in (info.get("warning_samples") or [])[:3]:
            lines.append(f"  - WARNING x{sample.get('count')} : {sample.get('message')}")
        if info.get("truncated"):
            lines.append("  - (fichier tronque : seule la fin a ete analysee)")
        if info.get("error"):
            lines.append(f"  - erreur de lecture : {info['error']}")
    lines.append("")

    lines.append("## Alertes heuristiques")
    lines.append("")
    alerts = snapshot.get("alerts") or []
    if not alerts:
        lines.append("- aucune")
    for alert in alerts:
        lines.append(f"- [{alert.get('level')}] {alert.get('code')} : {alert.get('message')}")
    lines.append("")

    deltas = snapshot.get("delta_vs_previous")
    if deltas:
        lines.append("## Delta vs instantane precedent")
        lines.append("")
        lines.append(f"- Precedent : {deltas.get('previous_ts')}")
        for d in deltas.get("instances") or []:
            lines.append(
                "- port {} : equity {} -> {} | positions {} -> {} | scanned {} -> {} | executed {} -> {} | rejetes {} -> {}".format(
                    d.get("port"), _fmt(d.get("equity_prev")), _fmt(d.get("equity_now")),
                    _fmt_count(d.get("positions_prev")), _fmt_count(d.get("positions_now")),
                    _fmt_count(d.get("scanned_prev")), _fmt_count(d.get("scanned_now")),
                    _fmt_count(d.get("executed_prev")), _fmt_count(d.get("executed_now")),
                    _fmt_count(d.get("rejected_prev")), _fmt_count(d.get("rejected_now")),
                )
            )
        lines.append("")

    lines.append("## Depot (git)")
    lines.append("")
    counts = git.get("dirty_counts") or {}
    lines.append(
        f"- Fichiers modifies : modified={counts.get('modified', 0)} staged={counts.get('staged', 0)}"
        f" untracked={counts.get('untracked', 0)} deleted={counts.get('deleted', 0)}"
    )
    for entry in (git.get("dirty_files") or [])[:10]:
        lines.append(f"  - {entry.get('status')} {entry.get('path')}")
    for commit in (git.get("recent_commits") or [])[:5]:
        lines.append(f"- `{commit.split(' ', 1)[0]}` {commit.split(' ', 1)[1] if ' ' in commit else ''}")
    lines.append("")
    lines.append(f"Fichier complet : `{snapshot.get('_snapshot_path', '')}`")
    lines.append("")
    return "\n".join(lines)


def compute_delta(previous: dict[str, Any] | None, instances: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not isinstance(previous, dict):
        return None
    prev_by_port = {
        i["port"]: i for i in (previous.get("instances") or []) if isinstance(i, dict) and isinstance(i.get("port"), int)
    }
    out_instances = []
    for inst in instances:
        port = inst.get("port")
        prev = prev_by_port.get(port)
        if not prev:
            continue
        account = ((inst.get("state") or {}).get("account") or {}) if isinstance(inst.get("state"), dict) else {}
        prev_account = prev.get("account") or {}
        stats_now = ((inst.get("scanner") or {}).get("stats") or {}) if isinstance(inst.get("scanner"), dict) else {}
        stats_prev = prev.get("scanner_stats") or {}
        out_instances.append(
            {
                "port": port,
                "equity_prev": _num(prev_account, "equity_standard"),
                "equity_now": _num(account, "equity_standard"),
                "positions_prev": prev.get("positions_count"),
                "positions_now": (inst.get("state") or {}).get("positions_count") if isinstance(inst.get("state"), dict) else None,
                "scanned_prev": _num(stats_prev, "scanned"),
                "scanned_now": _num(stats_now, "scanned"),
                "executed_prev": _num(stats_prev, "executed"),
                "executed_now": _num(stats_now, "executed"),
                "rejected_prev": _num(stats_prev, "rejected"),
                "rejected_now": _num(stats_now, "rejected"),
            }
        )
    return {"previous_ts": previous.get("ts"), "instances": out_instances}


def read_last_history(out_dir: Path) -> dict[str, Any] | None:
    path = out_dir / "history.jsonl"
    if not path.is_file():
        return None
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            chunk = min(size, 200_000)
            fh.seek(size - chunk)
            data = fh.read().decode("utf-8", "replace")
        for line in reversed(data.splitlines()):
            if line.strip():
                obj = _safe_json_loads(line)
                if isinstance(obj, dict):
                    return obj
    except Exception:
        return None
    return None


def append_history(out_dir: Path, record: dict[str, Any]) -> None:
    path = out_dir / "history.jsonl"
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


# --------------------------------------------------------------------------- main
def build_snapshot(args: argparse.Namespace) -> tuple[dict[str, Any], Path, Path]:
    repo = Path(args.repo).resolve()
    app_data_dir = Path(args.app_data_dir).expanduser().resolve() if args.app_data_dir else (
        Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "MarketSuperBot"
    )
    out_dir = Path(args.out_dir).resolve() if args.out_dir else repo / "runtime" / "automations" / "perf"
    ports = range(args.ports_start, args.ports_end + 1)

    now_epoch = time.time()
    ts = datetime.fromtimestamp(now_epoch).astimezone()
    stamp = ts.strftime("%Y%m%d-%H%M%S")

    previous = read_last_history(out_dir)

    instances = discover_instances(repo, app_data_dir, ports, timeout_state=args.timeout_state)

    # Journaux : on scanne les dossiers de donnees connus (app + depot) et ceux des instances.
    logs = scan_logs(repo, app_data_dir, args.log_window_minutes)

    # runtime/ par dossier de donnees rencontre
    runtime_by_dir: dict[str, Any] = {}
    for data_dir in {str(app_data_dir), str(repo)}:
        runtime_by_dir[data_dir] = runtime_info(Path(data_dir))
    for inst in instances:
        dd = inst.get("data_dir")
        if dd and dd not in runtime_by_dir:
            runtime_by_dir[dd] = runtime_info(Path(dd))
        if dd and dd in runtime_by_dir:
            inst["runtime"] = runtime_by_dir[dd]

    git = git_state(repo)
    project = project_info(repo)
    alerts = build_alerts(instances, logs, git, previous, now_epoch)
    delta = compute_delta(previous, instances)

    snapshot: dict[str, Any] = {
        "schema": "msb.perf.snapshot.v1",
        "ts": ts.isoformat(timespec="seconds"),
        "ts_epoch": round(now_epoch, 3),
        "host": os.environ.get("COMPUTERNAME") or "unknown",
        "repo": str(repo),
        "app_data_dir": str(app_data_dir),
        "out_dir": str(out_dir),
        "instances": instances,
        "logs": logs,
        "runtime": runtime_by_dir,
        "git": git,
        "project": project,
        "alerts": alerts,
        "delta_vs_previous": delta,
        "previous_ts": previous.get("ts") if isinstance(previous, dict) else None,
    }

    snapshots_dir = out_dir / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = snapshots_dir / f"hourly-{stamp}.json"
    snapshot["_snapshot_path"] = str(snapshot_path)

    snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (out_dir / "latest.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    append_history(out_dir, history_record(snapshot))
    markdown = render_markdown(snapshot)
    (out_dir / "LATEST.md").write_text(markdown, encoding="utf-8")
    return snapshot, snapshot_path, out_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Instantane horaire (lecture seule) : perf du bot MarketSuperBot + etat du projet."
    )
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent), help="Racine du depot MARKETSUPERBOT")
    parser.add_argument("--app-data-dir", default=None, help="Dossier de donnees de l'application (defaut: %%LOCALAPPDATA%%\\MarketSuperBot)")
    parser.add_argument("--out-dir", default=None, help="Dossier de sortie (defaut: <repo>/runtime/automations/perf)")
    parser.add_argument("--ports-start", type=int, default=DEFAULT_PORTS.start)
    parser.add_argument("--ports-end", type=int, default=DEFAULT_PORTS.stop - 1)
    parser.add_argument("--log-window-minutes", type=float, default=65.0)
    parser.add_argument("--timeout-state", type=float, default=12.0)
    parser.add_argument("--quiet", action="store_true", help="N'affiche pas le resume markdown sur stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = build_parser().parse_args(argv)
    try:
        snapshot, snapshot_path, out_dir = build_snapshot(args)
    except Exception as exc:
        print(f"hourly_perf_snapshot: echec d'ecriture des sorties : {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if not args.quiet:
        print((out_dir / "LATEST.md").read_text(encoding="utf-8"))
    else:
        print(f"snapshot={snapshot_path} instances={len(snapshot.get('instances') or [])} alerts={len(snapshot.get('alerts') or [])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
