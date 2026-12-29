"""Lanceur Windows de MarketSuperBot (installation « double-clic », sans code).

Ce script est l'entrypoint de l'application packagée (PyInstaller). Il :
1. choisit le dossier de données utilisateur (%LOCALAPPDATA%\\MarketSuperBot) ;
2. au premier lancement, affiche un assistant minimal : Simulation ou Compte réel MT5 ;
3. génère un fichier .env sans secret (jeton API aléatoire, garde-fous actifs) ;
4. démarre le serveur local sur 127.0.0.1 uniquement et ouvre le dashboard ;
5. affiche une petite fenêtre avec l'état et un bouton Arrêter.

Options utiles (tests / support) :
  --check                 vérifie le bundle (dashboard présent, imports OK) puis quitte
  --mode simulation|real  force le mode sans passer par l'assistant
  --data-dir PATH         dossier de données utilisateur (défaut %LOCALAPPDATA%\\MarketSuperBot)
  --port N                port HTTP local (défaut 8000, sinon premier port libre)
  --no-browser            n'ouvre pas le navigateur
  --no-gui                démarre sans fenêtre Tk et reste au premier plan (console/CI)
  --setup                 réaffiche l'assistant de choix de mode
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "MarketSuperBot"
APP_VERSION = "1.0.0"
DEFAULT_PORT = 8000
HEALTH_TIMEOUT_S = 180.0
ENV_FILE_NAME = ".env"
LAUNCH_MODE_KEY = "MSB_LAUNCH_MODE"

DEFAULT_SYMBOLS = "EURUSD,GBPUSD,AUDUSD,EURJPY,GBPJPY,AUDJPY,EURAUD,XAUUSD,BTCUSD"
DEFAULT_MT5_PATH = r"C:\Program Files\MetaTrader 5\terminal64.exe"

# Variables que le lanceur pilote dans .env : on retire d'eventuelles valeurs heritees
# de l'environnement du processus pour que le fichier .env soit la seule source de verite.
MANAGED_ENV_KEYS = (
    "USE_FAKE_BROKER",
    "USE_PAPER_BROKER",
    "DRY_RUN",
    "ALLOW_LIVE_TRADING",
    "ALLOW_REAL_CENT_TRADING",
    "API_ACCESS_TOKEN",
    "API_PORT",
    "MT5_PATH",
    "MSB_LAUNCH_MODE",
)

log = logging.getLogger("marketsuperbot.launcher")


# --------------------------------------------------------------------------- chemins
def repo_root() -> Path:
    """Racine du depot en execution source."""
    return Path(__file__).resolve().parents[1]


def resource_dir() -> Path:
    """Repertoire des ressources : _MEIPASS en bundle PyInstaller, sinon la racine du depot."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle)
    return repo_root()


def find_frontend_dir() -> Path:
    """Dashboard compile : frontend_dist dans le bundle, sinon frontend/dist du depot."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidates = [Path(bundle) / "frontend_dist", Path(bundle) / "frontend" / "dist"]
    else:
        candidates = [repo_root() / "frontend" / "dist"]
    for candidate in candidates:
        if (candidate / "index.html").exists():
            return candidate
    return candidates[0]


def default_data_dir() -> Path:
    env = os.environ.get("MSB_DATA_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    local = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if local:
        return Path(local) / APP_NAME
    return Path.home() / ".marketsuperbot"


def resolve_data_dir(cli_value: str | None) -> Path:
    path = Path(cli_value).expanduser() if cli_value else default_data_dir()
    return path.resolve()


# --------------------------------------------------------------------------- MT5
def detect_mt5_path(preferred: str | None = None) -> str | None:
    """Retourne le chemin du terminal MT5 s'il est trouve, sinon None."""
    candidates: list[Path] = []
    if preferred:
        candidates.append(Path(preferred))
    if os.environ.get("MT5_PATH"):
        candidates.append(Path(os.environ["MT5_PATH"]))
    candidates += [
        Path(DEFAULT_MT5_PATH),
        Path(r"C:\Program Files (x86)\MetaTrader 5\terminal64.exe"),
    ]
    for base in (r"C:\Program Files", r"C:\Program Files (x86)"):
        try:
            candidates += sorted(Path(base).glob("*MetaTrader*5*/terminal64.exe"))
            candidates += sorted(Path(base).glob("*Exness*/terminal64.exe"))
        except OSError:
            pass
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return None


# --------------------------------------------------------------------------- .env
def _read_env_value(text: str, key: str) -> str | None:
    prefix = f"{key}="
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped[len(prefix):].strip()
    return None


def read_launch_mode(env_text: str | None) -> str | None:
    if not env_text:
        return None
    value = (_read_env_value(env_text, LAUNCH_MODE_KEY) or "").lower()
    if value in ("simulation", "real"):
        return value
    fake = (_read_env_value(env_text, "USE_FAKE_BROKER") or "").lower()
    if fake in ("1", "true", "yes"):
        return "simulation"
    dry = (_read_env_value(env_text, "DRY_RUN") or "").lower()
    if dry in ("0", "false", "no"):
        return "real"
    return None


def valid_token(token: str | None) -> bool:
    return bool(token) and len(token) >= 32 and " " not in token


def build_env_text(mode: str, port: int, token: str, mt5_path: str | None) -> str:
    """Genere le contenu de .env pour le mode choisi (aucun identifiant personnel)."""
    if mode not in ("simulation", "real"):
        raise ValueError("mode must be 'simulation' or 'real'")
    if not valid_token(token):
        raise ValueError("API token must be at least 32 characters")
    sim = mode == "simulation"
    resolved_mt5 = mt5_path or DEFAULT_MT5_PATH
    lines = [
        f"# {APP_NAME} - configuration generee par l'assistant de demarrage.",
        "# Le bot utilise la session du terminal MT5 DEJA connecte sur ce PC (aucun mot de passe stocke ici).",
        "# Ce fichier est prive : ne le partagez pas (il contient le jeton d'acces local).",
        f"{LAUNCH_MODE_KEY}={mode}",
        f"MT5_PATH={resolved_mt5}",
        "MT5_TIMEOUT_MS=60000",
        "EXNESS_SYMBOL_SUFFIX=c",
        f"SYMBOLS={DEFAULT_SYMBOLS}",
        "TIMEFRAME=M5",
        "MAGIC_NUMBER=20261211",
        f"ALLOW_LIVE_TRADING={'false' if sim else 'true'}",
        f"ALLOW_REAL_CENT_TRADING={'false' if sim else 'true'}",
        "REAL_CENT_MAX_LOT=0.01",
        "REAL_CENT_MAX_TRADES=120",
        f"DRY_RUN={'true' if sim else 'false'}",
        f"USE_FAKE_BROKER={'true' if sim else 'false'}",
        "USE_PAPER_BROKER=false",
        "RISK_PER_TRADE_PCT=0.5",
        "RISK_FIXED_AMOUNT=",
        "MAX_DAILY_LOSS_PCT=10.0",
        "MAX_DRAWDOWN_PCT=20.0",
        "RISK_BOT_GUARD_ENABLED=true",
        "RISK_BOT_MAX_DAILY_LOSS_PCT=10",
        "RISK_BOT_MAX_DRAWDOWN_PCT=20",
        "RISK_BOT_MAX_CONSECUTIVE_LOSSES=4",
        "ACCOUNT_KILL_MARGIN_LEVEL_PCT=200",
        "ACCOUNT_KILL_EQUITY_DROP_PCT=50",
        "RISK_STATE_PATH=runtime/risk_anchors.json",
        "MAX_OPEN_POSITIONS=3",
        "MAX_OPEN_POSITIONS_AUTO=true",
        "MAX_POSITIONS_PER_SYMBOL=3",
        "MAX_TOTAL_LOTS=0.75",
        "MAX_MARGIN_USAGE_PCT=30.0",
        "MAX_SPREAD_POINTS=700",
        "MAX_SPREAD_POINTS_METALS=",
        "MAX_SPREAD_POINTS_CRYPTO=",
        "MAX_STRATEGY_LOTS=0.10",
        "ALLOW_MIN_LOT_OVERRIDE=false",
        "STOP_LOSS_POINTS=150",
        "TAKE_PROFIT_POINTS=300",
        "SL_TP_PROFILE=AUTO",
        "ML_THRESHOLD=0.62",
        "ML_MODEL_PATH=runtime/model.pkl",
        "ML_MODEL_SHA256=",
        "SIGNAL_ENGINE_MODE=ATR_HYBRID",
        "SIGNAL_MIN_CONFIDENCE=0.0",
        "SIGNAL_ATR_SL_MULT=2.5",
        "SIGNAL_ATR_TP_MULT=3.0",
        "SIGNAL_RSI_BUY_MAX=60",
        "SIGNAL_RSI_SELL_MIN=40",
        "SIGNAL_TREND_EMA_FAST=12",
        "SIGNAL_TREND_EMA_SLOW=26",
        "SIGNAL_ML_OVERLAY=false",
        "SIGNAL_CLOSED_BAR_ONLY=true",
        "SIGNAL_MIN_RR=1.0",
        "SIGNAL_ADX_MIN=20",
        "SIGNAL_H1_TREND_FILTER=true",
        "SIGNAL_SESSION_START_HOUR=7",
        "SIGNAL_SESSION_END_HOUR=17",
        "ONE_ENTRY_PER_SYMBOL_PER_BAR=true",
        "LOSS_COOLDOWN_MINUTES=15",
        "RECONCILE_BLOCK_MINUTES=15",
        "API_HOST=127.0.0.1",
        f"API_PORT={int(port)}",
        f"API_ACCESS_TOKEN={token}",
        "LOG_LEVEL=INFO",
        "LOG_FILE=logs/bot.log",
        "LOG_RETENTION_DAYS=14",
    ]
    return "\n".join(lines) + "\n"


def prepare_env(data_dir: Path, mode: str, port: int, mt5_path: str | None) -> Path:
    """Cree ou met a jour .env dans le dossier de donnees en conservant le jeton existant."""
    env_path = data_dir / ENV_FILE_NAME
    previous = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    token = _read_env_value(previous, "API_ACCESS_TOKEN") or ""
    if not valid_token(token):
        token = secrets.token_urlsafe(32)
    env_path.write_text(build_env_text(mode, port, token, mt5_path), encoding="utf-8")
    return env_path


# --------------------------------------------------------------------------- reseau / serveur
def port_is_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        # Sous Windows, SO_REUSEADDR autoriserait a ecouter sur un port deja utilise :
        # on ne l'active que sur POSIX (contournement de TIME_WAIT).
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def pick_port(preferred: int) -> int:
    for candidate in [preferred] + [p for p in range(DEFAULT_PORT, DEFAULT_PORT + 20) if p != preferred]:
        if port_is_free(candidate):
            return candidate
    raise RuntimeError("Aucun port local libre entre 8000 et 8019")


def health_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
            if resp.status != 200:
                return False
            payload = json.loads(resp.read().decode("utf-8"))
            return bool(payload.get("ok", True))
    except (urllib.error.URLError, OSError, ValueError):
        return False


def wait_health(port: int, timeout: float = HEALTH_TIMEOUT_S, stop_event: threading.Event | None = None) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if stop_event is not None and stop_event.is_set():
            return False
        if health_ok(port):
            return True
        time.sleep(0.5)
    return False


class BotServer:
    """Serveur uvicorn embarque, execute dans un thread daemon."""

    def __init__(self, port: int):
        self.port = port
        self._server = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(self) -> None:
        import uvicorn

        from src.api.app import app as fastapi_app

        config = uvicorn.Config(
            fastapi_app,
            host="127.0.0.1",
            port=self.port,
            log_config=None,
            access_log=False,
            log_level="warning",
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, name="marketsuperbot-http", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=8)


def _configure_environment(data_dir: Path, mode: str, port: int, mt5_path: str | None) -> tuple[Path, int]:
    """Prepare le dossier de donnees, .env, le cwd et les variables d'environnement du bundle."""
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "runtime").mkdir(exist_ok=True)
    (data_dir / "logs").mkdir(exist_ok=True)
    os.chdir(data_dir)
    for key in MANAGED_ENV_KEYS:
        os.environ.pop(key, None)
    frontend = find_frontend_dir()
    if (frontend / "index.html").exists():
        os.environ["MSB_FRONTEND_DIR"] = str(frontend)
    env_path = prepare_env(data_dir, mode, port, mt5_path)
    return env_path, port


def _setup_logging(data_dir: Path) -> Path:
    logs_dir = data_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "launcher.log"
    root = logging.getLogger()
    if not any(getattr(h, "baseFilename", None) == str(log_path.resolve()) for h in root.handlers):
        handler = logging.FileHandler(log_path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    return log_path


def _safe_print(message: str) -> None:
    stream = sys.stdout
    if stream is None:
        return
    try:
        stream.write(message + "\n")
        stream.flush()
    except Exception:
        pass


# --------------------------------------------------------------------------- assistant Tk
def _run_gui(data_dir: Path, args: argparse.Namespace) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox

    env_path = data_dir / ENV_FILE_NAME
    existing = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    saved_mode = None if args.setup else read_launch_mode(existing)
    state: dict[str, object] = {"mode": args.mode or saved_mode, "server": None, "port": None}
    stop_event = threading.Event()

    root = tk.Tk()
    root.title(f"{APP_NAME} {APP_VERSION}")
    root.configure(bg="#0b0f14")
    root.geometry("620x430")
    root.minsize(560, 400)
    root.resizable(False, False)

    def style_button(parent, text, command, bg="#1f6feb", fg="#ffffff"):
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground="#2f81f7",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=18,
            pady=10,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        )

    container = tk.Frame(root, bg="#0b0f14", padx=26, pady=22)
    container.pack(fill="both", expand=True)

    title = tk.Label(container, text=APP_NAME, bg="#0b0f14", fg="#e6edf3", font=("Segoe UI", 20, "bold"), anchor="w")
    title.pack(fill="x")
    subtitle = tk.Label(
        container,
        text="Assistant de démarrage — aucune ligne de commande, aucun code.",
        bg="#0b0f14",
        fg="#8b949e",
        font=("Segoe UI", 9),
        anchor="w",
    )
    subtitle.pack(fill="x", pady=(2, 14))

    wizard = tk.Frame(container, bg="#0b0f14")
    status_frame = tk.Frame(container, bg="#0b0f14")

    def clear_frames():
        wizard.pack_forget()
        status_frame.pack_forget()

    def stop_server():
        server = state.get("server")
        if isinstance(server, BotServer):
            server.stop()
        state["server"] = None
        stop_event.clear()

    def show_status(mode: str, port: int):
        clear_frames()
        for widget in status_frame.winfo_children():
            widget.destroy()
        is_sim = mode == "simulation"
        badge_bg = "#0f5132" if is_sim else "#7c2d12"
        badge_fg = "#7ee787" if is_sim else "#ffa657"
        badge_text = "MODE SIMULATION — aucun ordre réel" if is_sim else "MODE COMPTE RÉEL MT5 — ordres réels possibles"
        tk.Label(status_frame, text=badge_text, bg=badge_bg, fg=badge_fg, font=("Segoe UI", 9, "bold"), padx=10, pady=6).pack(anchor="w")
        status_label = tk.Label(status_frame, text="Démarrage du bot…", bg="#0b0f14", fg="#e6edf3", font=("Segoe UI", 12, "bold"), anchor="w")
        status_label.pack(fill="x", pady=(16, 4))
        detail = tk.Label(
            status_frame,
            text="Le dashboard va s'ouvrir dans votre navigateur.\nNe fermez pas cette fenêtre : elle maintient le bot en marche.",
            bg="#0b0f14",
            fg="#8b949e",
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
        )
        detail.pack(fill="x")
        url = f"http://127.0.0.1:{port}/"
        url_label = tk.Label(status_frame, text=url, bg="#0b0f14", fg="#58a6ff", font=("Consolas", 10), anchor="w")
        url_label.pack(fill="x", pady=(12, 14))
        buttons = tk.Frame(status_frame, bg="#0b0f14")
        buttons.pack(fill="x", pady=(4, 0))

        def open_dashboard():
            webbrowser.open(url)

        def change_mode():
            if not messagebox.askyesno(APP_NAME, "Changer de mode arrête le bot en cours.\nContinuer ?"):
                return
            stop_server()
            show_wizard()

        def quit_app():
            stop_server()
            root.destroy()

        style_button(buttons, "Ouvrir le dashboard", open_dashboard, bg="#238636").pack(side="left")
        style_button(buttons, "Changer de mode", change_mode, bg="#30363d").pack(side="left", padx=(10, 0))
        style_button(buttons, "Arrêter le bot et quitter", quit_app, bg="#8b2c2c").pack(side="right")
        status_frame.pack(fill="both", expand=True)

        def poll_ready():
            if stop_event.is_set():
                return
            if health_ok(port):
                status_label.config(text="Bot démarré — dashboard prêt", fg="#7ee787")
                detail.config(text="Le dashboard est ouvert dans votre navigateur.\nFermer cette fenêtre arrête le bot.")
                if not args.no_browser:
                    webbrowser.open(url)
                return
            started_at = float(state.get("_started_at") or time.time())
            if time.time() - started_at > HEALTH_TIMEOUT_S:
                status_label.config(text="Le bot n'a pas répondu à temps", fg="#ff7b72")
                detail.config(
                    text=f"Vérifiez {data_dir / 'logs' / 'bot.log'} puis relancez.\n"
                    "En mode réel, assurez-vous que MetaTrader 5 est ouvert et connecté."
                )
                return
            root.after(500, poll_ready)

        root.after(300, poll_ready)

    def start_mode(mode: str):
        if mode == "real":
            mt5_path = detect_mt5_path()
            if not mt5_path:
                if not messagebox.askyesno(
                    APP_NAME,
                    "MetaTrader 5 n'a pas été trouvé automatiquement.\n\n"
                    "Voulez-vous indiquer l'emplacement de terminal64.exe ?\n"
                    "(Annuler pour continuer sans : le bot restera déconnecté tant que MT5 est introuvable.)",
                ):
                    mt5_path = DEFAULT_MT5_PATH
                else:
                    chosen = filedialog.askopenfilename(
                        title="Sélectionnez terminal64.exe (MetaTrader 5)",
                        filetypes=[("MetaTrader 5", "terminal64.exe"), ("Exécutables", "*.exe"), ("Tous", "*.*")],
                    )
                    mt5_path = chosen or DEFAULT_MT5_PATH
        else:
            mt5_path = detect_mt5_path() or DEFAULT_MT5_PATH
        port = args.port or DEFAULT_PORT
        if not port_is_free(port):
            port = pick_port(port)
        try:
            _configure_environment(data_dir, mode, port, mt5_path)
        except Exception as exc:  # pragma: no cover - dialogue d'erreur
            messagebox.showerror(APP_NAME, f"Impossible de préparer la configuration :\n{exc}")
            return
        _setup_logging(data_dir)
        log.info("Demarrage mode=%s port=%s data_dir=%s mt5=%s", mode, port, data_dir, mt5_path)
        state["mode"] = mode
        state["port"] = port
        state["_started_at"] = time.time()
        stop_event.clear()
        server = BotServer(port)
        try:
            server.start()
        except Exception as exc:  # pragma: no cover - dialogue d'erreur
            log.exception("Echec demarrage serveur")
            messagebox.showerror(APP_NAME, f"Impossible de démarrer le bot :\n{exc}")
            return
        state["server"] = server
        show_status(mode, port)

    def choose_simulation():
        start_mode("simulation")

    def choose_real():
        confirmed = messagebox.askyesno(
            "Compte réel MT5",
            "Le bot va utiliser le compte MetaTrader 5 connecté sur ce PC.\n\n"
            "ATTENTION : en mode réel, le bot peut ouvrir et fermer de vrais ordres automatiquement.\n"
            "Les garde-fous (perte journalière 10 %, drawdown 20 %, 4 SL consécutifs, "
            "marge < 200 %, baisse d'équité ≥ 50 %) sont activés.\n\n"
            "Confirmez-vous que MetaTrader 5 est ouvert, connecté à votre compte, "
            "et que vous acceptez le risque ?",
            icon="warning",
            default="no",
        )
        if confirmed:
            start_mode("real")

    def show_wizard():
        clear_frames()
        for widget in wizard.winfo_children():
            widget.destroy()
        tk.Label(
            wizard,
            text="Que voulez-vous faire ?",
            bg="#0b0f14",
            fg="#e6edf3",
            font=("Segoe UI", 12, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 8))
        tk.Label(
            wizard,
            text=(
                "1. Ouvrez MetaTrader 5 et connectez-vous à votre compte (Exness ou autre).\n"
                "2. Choisissez le mode ci-dessous. C'est tout."
            ),
            bg="#0b0f14",
            fg="#c9d1d9",
            font=("Segoe UI", 10),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 16))
        style_button(wizard, "Démarrer en simulation (recommandé pour découvrir)", choose_simulation, bg="#238636").pack(fill="x")
        tk.Label(
            wizard,
            text="Aucun argent réel, aucun terminal MT5 requis : le bot simule avec des données factices.",
            bg="#0b0f14",
            fg="#8b949e",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x", pady=(4, 14))
        style_button(wizard, "Démarrer avec mon compte MT5 connecté (réel)", choose_real, bg="#9e6a03").pack(fill="x")
        tk.Label(
            wizard,
            text=(
                "Le bot lit le compte déjà connecté dans MetaTrader 5 sur ce PC.\n"
                "Aucun mot de passe n'est demandé ni enregistré par le bot."
            ),
            bg="#0b0f14",
            fg="#8b949e",
            font=("Segoe UI", 8),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(4, 0))
        wizard.pack(fill="both", expand=True)

    def on_close():
        if messagebox.askokcancel(APP_NAME, "Fermer cette fenêtre arrête le bot.\nVoulez-vous vraiment quitter ?"):
            stop_server()
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)

    if state["mode"] in ("simulation", "real"):
        root.after(150, lambda: start_mode(str(state["mode"])))
    else:
        show_wizard()
    root.mainloop()
    return 0


# --------------------------------------------------------------------------- CLI / headless
def _run_check(data_dir: Path, output: Path | None) -> int:
    frontend = find_frontend_dir()
    result: dict[str, object] = {
        "app": APP_NAME,
        "version": APP_VERSION,
        "frozen": bool(getattr(sys, "frozen", False)),
        "resource_dir": str(resource_dir()),
        "data_dir": str(data_dir),
        "frontend_dir": str(frontend),
        "frontend_ok": (frontend / "index.html").is_file(),
        "mt5_path": detect_mt5_path(),
        "imports_ok": False,
        "error": None,
    }
    try:
        if result["frontend_ok"]:
            os.environ["MSB_FRONTEND_DIR"] = str(frontend)
        os.chdir(data_dir)
        import src.api.app as api_app  # noqa: F401

        result["imports_ok"] = True
        result["resolved_frontend_dir"] = str(api_app.frontend_dir)
    except Exception as exc:  # pragma: no cover - diagnostic bundle
        result["error"] = f"{type(exc).__name__}: {exc}"
    if output:
        output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    _safe_print(json.dumps(result, indent=2))
    return 0 if (result["frontend_ok"] and result["imports_ok"]) else 1


def _run_headless(data_dir: Path, args: argparse.Namespace) -> int:
    env_path = data_dir / ENV_FILE_NAME
    existing = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    mode = args.mode or read_launch_mode(existing) or "simulation"
    mt5_path = detect_mt5_path() or DEFAULT_MT5_PATH
    port = args.port or DEFAULT_PORT
    if not port_is_free(port):
        port = pick_port(port)
    _configure_environment(data_dir, mode, port, mt5_path)
    _setup_logging(data_dir)
    log.info("Demarrage headless mode=%s port=%s data_dir=%s", mode, port, data_dir)
    server = BotServer(port)
    server.start()
    try:
        if not wait_health(port):
            log.error("Le serveur n'a pas repondu sur le port %s", port)
            _safe_print("ERROR: health timeout")
            return 1
        url = f"http://127.0.0.1:{port}/"
        _safe_print(f"{APP_NAME} ready: {url} (mode={mode})")
        if not args.no_browser:
            webbrowser.open(url)
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        return 0
    finally:
        server.stop()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="Lanceur MarketSuperBot")
    parser.add_argument("--mode", choices=("simulation", "real"), default=None)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-gui", action="store_true")
    parser.add_argument("--setup", action="store_true", help="réafficher l'assistant de choix de mode")
    parser.add_argument("--check", action="store_true", help="vérifier le bundle puis quitter")
    parser.add_argument("--check-json", default=None, help="écrire le résultat de --check dans un fichier")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    data_dir = resolve_data_dir(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    if args.check:
        return _run_check(data_dir, Path(args.check_json) if args.check_json else None)
    if args.no_gui or not _has_display():
        return _run_headless(data_dir, args)
    try:
        return _run_gui(data_dir, args)
    except Exception:
        log.exception("Erreur GUI, bascule en mode headless")
        return _run_headless(data_dir, args)


def _has_display() -> bool:
    if sys.platform.startswith("win"):
        return True
    return bool(os.environ.get("DISPLAY"))


if __name__ == "__main__":
    sys.exit(main())
