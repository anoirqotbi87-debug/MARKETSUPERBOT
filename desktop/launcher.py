"""Lanceur Windows de MarketSuperBot (installation « double-clic », sans code).

Ce script est l'entrypoint de l'application packagée (PyInstaller). Il :
1. choisit le dossier de données utilisateur (%LOCALAPPDATA%\\MarketSuperBot) ;
2. a chaque lancement, affiche l'assistant minimal : Simulation ou Compte réel MT5
   (aucun demarrage automatique : le mode est toujours choisi par l'utilisateur) ;
3. génère un fichier .env sans secret (jeton API aléatoire, garde-fous actifs) ;
4. démarre le serveur local sur 127.0.0.1 uniquement et ouvre le dashboard ;
5. affiche une petite fenêtre avec l'état et un bouton Arrêter.

Options utiles (tests / support) :
  --check                 vérifie le bundle (dashboard présent, imports OK) puis quitte
  --mode simulation|real  mode du lanceur sans interface (--no-gui) ; sans cette option : simulation
  --data-dir PATH         dossier de données utilisateur (défaut %LOCALAPPDATA%\\MarketSuperBot)
  --port N                port HTTP local (défaut 8000, sinon premier port libre)
  --no-browser            n'ouvre pas le navigateur
  --no-gui                démarre sans fenêtre Tk et reste au premier plan (console/CI)
  --setup                 (compatibilite) l'assistant est de toute facon toujours affiche
  --lang fr|en            force la langue de l'interface (prioritaire sur language.txt)

Langue de l'interface (FR / EN) : --lang > variable MSB_UI_LANG > fichier
%LOCALAPPDATA%\\MarketSuperBot\\language.txt (écrit par l'installeur selon la langue choisie,
puis par le bouton FR/EN de la fenêtre du lanceur) > langue de Windows > français.
Le dashboard reçoit la langue via l'URL (?lang=fr|en) et propose aussi son propre bouton FR/EN.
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
APP_VERSION = "1.1.1"
DEFAULT_PORT = 8000
HEALTH_TIMEOUT_S = 180.0
ENV_FILE_NAME = ".env"
LANG_FILE_NAME = "language.txt"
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


# --------------------------------------------------------------------------- langue (FR / EN)
SUPPORTED_LANGS = ("fr", "en")
DEFAULT_LANG = "fr"

TRANSLATIONS: dict[str, dict[str, str]] = {
    "fr": {
        "subtitle": "Assistant de démarrage — aucune ligne de commande, aucun code.",
        "wizard_q": "Que voulez-vous faire ?",
        "wizard_steps": (
            "1. Ouvrez MetaTrader 5 et connectez-vous à votre compte (Exness ou autre).\n"
            "2. Choisissez le mode ci-dessous. C'est tout."
        ),
        "btn_sim": "Démarrer en simulation (recommandé pour découvrir)",
        "sim_hint": "Aucun argent réel, aucun terminal MT5 requis : le bot simule avec des données factices.",
        "btn_real": "Démarrer avec mon compte MT5 connecté (réel)",
        "real_hint": (
            "Le bot lit le compte déjà connecté dans MetaTrader 5 sur ce PC.\n"
            "Aucun mot de passe n'est demandé ni enregistré par le bot."
        ),
        "badge_sim": "MODE SIMULATION — aucun ordre réel",
        "badge_real": "MODE COMPTE RÉEL MT5 — ordres réels possibles",
        "starting": "Démarrage du bot…",
        "status_detail": (
            "Le dashboard va s'ouvrir dans votre navigateur.\n"
            "Ne fermez pas cette fenêtre : elle maintient le bot en marche."
        ),
        "btn_open": "Ouvrir le dashboard",
        "btn_change_mode": "Changer de mode",
        "btn_quit": "Arrêter le bot et quitter",
        "confirm_change_mode": "Changer de mode arrête le bot en cours.\nContinuer ?",
        "ready": "Bot démarré — dashboard prêt",
        "ready_detail": "Le dashboard est ouvert dans votre navigateur.\nFermer cette fenêtre arrête le bot.",
        "timeout": "Le bot n'a pas répondu à temps",
        "timeout_detail": (
            "Vérifiez {log} puis relancez.\n"
            "En mode réel, assurez-vous que MetaTrader 5 est ouvert et connecté."
        ),
        "mt5_missing": (
            "MetaTrader 5 n'a pas été trouvé automatiquement.\n\n"
            "Voulez-vous indiquer l'emplacement de terminal64.exe ?\n"
            "(Annuler pour continuer sans : le bot restera déconnecté tant que MT5 est introuvable.)"
        ),
        "dlg_mt5_title": "Sélectionnez terminal64.exe (MetaTrader 5)",
        "dlg_mt5_type": "Exécutables",
        "dlg_all": "Tous",
        "err_config": "Impossible de préparer la configuration :\n{err}",
        "err_start": "Impossible de démarrer le bot :\n{err}",
        "real_confirm_title": "Compte réel MT5",
        "real_confirm_body": (
            "Le bot va utiliser le compte MetaTrader 5 connecté sur ce PC.\n\n"
            "ATTENTION : en mode réel, le bot peut ouvrir et fermer de vrais ordres automatiquement.\n"
            "Les garde-fous (perte journalière 10 %, drawdown 20 %, 4 SL consécutifs, "
            "marge < 200 %, baisse d'équité ≥ 50 %) sont activés.\n\n"
            "Confirmez-vous que MetaTrader 5 est ouvert, connecté à votre compte, "
            "et que vous acceptez le risque ?"
        ),
        "confirm_close": "Fermer cette fenêtre arrête le bot.\nVoulez-vous vraiment quitter ?",
    },
    "en": {
        "subtitle": "Startup wizard — no command line, no code.",
        "wizard_q": "What do you want to do?",
        "wizard_steps": (
            "1. Open MetaTrader 5 and log in to your account (Exness or any other).\n"
            "2. Choose a mode below. That's it."
        ),
        "btn_sim": "Start in simulation (recommended to explore)",
        "sim_hint": "No real money, no MT5 terminal required: the bot simulates with fake data.",
        "btn_real": "Start with my connected MT5 account (live)",
        "real_hint": (
            "The bot reads the account already logged in to MetaTrader 5 on this PC.\n"
            "No password is requested or stored by the bot."
        ),
        "badge_sim": "SIMULATION MODE — no real order",
        "badge_real": "LIVE MT5 ACCOUNT MODE — real orders possible",
        "starting": "Starting the bot…",
        "status_detail": (
            "The dashboard will open in your browser.\n"
            "Do not close this window: it keeps the bot running."
        ),
        "btn_open": "Open the dashboard",
        "btn_change_mode": "Change mode",
        "btn_quit": "Stop the bot and quit",
        "confirm_change_mode": "Changing mode stops the running bot.\nContinue?",
        "ready": "Bot started — dashboard ready",
        "ready_detail": "The dashboard is open in your browser.\nClosing this window stops the bot.",
        "timeout": "The bot did not respond in time",
        "timeout_detail": (
            "Check {log} and restart.\n"
            "In live mode, make sure MetaTrader 5 is open and connected."
        ),
        "mt5_missing": (
            "MetaTrader 5 was not found automatically.\n\n"
            "Do you want to locate terminal64.exe?\n"
            "(Cancel to continue without it: the bot will stay disconnected as long as MT5 is missing.)"
        ),
        "dlg_mt5_title": "Select terminal64.exe (MetaTrader 5)",
        "dlg_mt5_type": "Executables",
        "dlg_all": "All files",
        "err_config": "Unable to prepare the configuration:\n{err}",
        "err_start": "Unable to start the bot:\n{err}",
        "real_confirm_title": "Live MT5 account",
        "real_confirm_body": (
            "The bot will use the MetaTrader 5 account connected on this PC.\n\n"
            "WARNING: in live mode, the bot can open and close real orders automatically.\n"
            "The safeguards (daily loss 10%, drawdown 20%, 4 consecutive SL, "
            "margin < 200%, equity drop ≥ 50%) are enabled.\n\n"
            "Do you confirm that MetaTrader 5 is open, connected to your account, "
            "and that you accept the risk?"
        ),
        "confirm_close": "Closing this window stops the bot.\nDo you really want to quit?",
    },
}


def normalize_lang(value: str | None) -> str | None:
    """Normalise une langue (fr, fr-FR, french, en, en-US, english...) vers 'fr' ou 'en'."""
    if value is None:
        return None
    v = str(value).strip().lower()
    if not v:
        return None
    if v in ("fr", "french", "francais", "français") or v.startswith("fr-") or v.startswith("fr_"):
        return "fr"
    if v in ("en", "english", "anglais") or v.startswith("en-") or v.startswith("en_"):
        return "en"
    return None


def language_file_path(data_dir: Path) -> Path:
    return Path(data_dir) / LANG_FILE_NAME


def read_language_file(data_dir: Path) -> str | None:
    """Lit data_dir/language.txt (ecrit par l'installeur ou par le bouton FR/EN du lanceur)."""
    try:
        path = language_file_path(data_dir)
        if not path.is_file():
            return None
        return normalize_lang(path.read_text(encoding="utf-8").strip())
    except OSError:
        return None


def write_language_file(data_dir: Path, lang: str, *, overwrite: bool = True) -> bool:
    """Persiste la langue choisie dans data_dir/language.txt.

    overwrite=False : n'ecrit que si le fichier n'existe pas encore (choix de l'utilisateur preserve).
    """
    norm = normalize_lang(lang)
    if norm is None:
        return False
    path = language_file_path(data_dir)
    try:
        if not overwrite and path.exists():
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(norm + "\n", encoding="utf-8")
        return True
    except OSError:
        return False


def system_ui_language() -> str:
    """Langue de l'interface Windows : 'fr' pour un Windows francais, 'en' sinon (hors Windows : LANG)."""
    try:
        if sys.platform.startswith("win"):
            import ctypes

            langid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage()) & 0x3FF
            return "fr" if langid == 0x0C else "en"
        loc = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "").strip().lower()
        if loc:
            return "fr" if loc.startswith("fr") else "en"
    except Exception:
        pass
    return DEFAULT_LANG


def resolve_ui_language(
    cli_value: str | None = None,
    data_dir: Path | None = None,
    env: dict[str, str] | None = None,
    system_lang: str | None = None,
) -> str:
    """Langue du lanceur : --lang > MSB_UI_LANG > language.txt > langue systeme > fr."""
    environ = os.environ if env is None else env
    for candidate in (cli_value, environ.get("MSB_UI_LANG")):
        lang = normalize_lang(candidate)
        if lang:
            return lang
    if data_dir is not None:
        lang = read_language_file(Path(data_dir))
        if lang:
            return lang
    if system_lang:
        lang = normalize_lang(system_lang)
        if lang:
            return lang
    return system_ui_language()


def dashboard_url(port: int, lang: str | None = None) -> str:
    """URL locale du dashboard, avec ?lang=fr|en pour que l'interface s'ouvre dans la bonne langue."""
    base = f"http://127.0.0.1:{int(port)}/"
    norm = normalize_lang(lang)
    return f"{base}?lang={norm}" if norm else base


def ui_text(lang: str, key: str, **fmt: object) -> str:
    """Texte d'interface du lanceur (FR/EN) avec substitution {cle} optionnelle."""
    norm = normalize_lang(lang) or DEFAULT_LANG
    table = TRANSLATIONS.get(norm, TRANSLATIONS[DEFAULT_LANG])
    text = table.get(key) or TRANSLATIONS[DEFAULT_LANG].get(key, key)
    for name, value in fmt.items():
        text = text.replace("{" + name + "}", str(value))
    return text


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


def resolve_headless_mode(cli_mode: str | None) -> str:
    """Mode du lanceur sans interface (--no-gui) : uniquement sur demande explicite.

    Sans --mode, le lanceur sans interface demarre toujours en simulation : le mode
    memorise dans .env n'est jamais reutilise automatiquement (jamais de reel implicite).
    """
    return cli_mode if cli_mode in ("simulation", "real") else "simulation"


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
        "MAX_SPREAD_POINTS=20",
        "MAX_SPREAD_POINTS_METALS=300",
        "MAX_SPREAD_POINTS_CRYPTO=700",
        "MAX_STRATEGY_LOTS=0.10",
        "ALLOW_MIN_LOT_OVERRIDE=false",
        "RISK_MIN_LOT_MAX_PCT=1.6",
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
        "SIGNAL_ADX_MIN=15",
        "SIGNAL_H1_TREND_FILTER=true",
        "SIGNAL_SESSION_START_HOUR=0",
        "SIGNAL_SESSION_END_HOUR=24",
        "SIGNAL_MAX_SPREAD_ATR_PCT=0",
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
def _apply_window_icon(root, state: dict[str, object]) -> None:
    """Applique le logo MarketSuperBot comme icone de fenetre / barre des taches."""
    assets = resource_dir() / "assets"
    ico = assets / "logo.ico"
    png = assets / "logo-256.png"
    applied = False
    try:
        if ico.is_file():
            root.iconbitmap(default=str(ico))
            applied = True
    except Exception:
        applied = False
    if not applied:
        try:
            import tkinter as tk

            if png.is_file():
                image = tk.PhotoImage(file=str(png))
                state["_icon"] = image  # evite le ramassage memoire de l'image
                root.iconphoto(True, image)
        except Exception:
            pass


def _run_gui(data_dir: Path, args: argparse.Namespace) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox

    # Aucun demarrage automatique : meme si .env decrit un mode (y compris "real"),
    # l'assistant demande toujours a l'utilisateur de choisir Simulation ou Compte reel MT5.
    state: dict[str, object] = {
        "mode": None,
        "server": None,        "port": None,
        "running_mode": None,
        "lang": resolve_ui_language(getattr(args, "lang", None), data_dir),
        "gen": 0,
        "browser_opened": False,
    }
    stop_event = threading.Event()

    root = tk.Tk()
    root.configure(bg="#0b0f14")
    root.geometry("640x450")
    root.minsize(580, 430)
    root.resizable(False, False)
    _apply_window_icon(root, state)

    def t(key: str, **fmt: object) -> str:
        return ui_text(str(state["lang"]), key, **fmt)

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

    def stop_server():
        server = state.get("server")
        if isinstance(server, BotServer):
            server.stop()
        state["server"] = None
        stop_event.clear()

    def show_wizard(body):
        for widget in body.winfo_children():
            widget.destroy()
        tk.Label(
            body,
            text=t("wizard_q"),
            bg="#0b0f14",
            fg="#e6edf3",
            font=("Segoe UI", 12, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 8))
        tk.Label(
            body,
            text=t("wizard_steps"),
            bg="#0b0f14",
            fg="#c9d1d9",
            font=("Segoe UI", 10),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 16))
        style_button(body, t("btn_sim"), choose_simulation, bg="#238636").pack(fill="x")
        tk.Label(
            body,
            text=t("sim_hint"),
            bg="#0b0f14",
            fg="#8b949e",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x", pady=(4, 14))
        style_button(body, t("btn_real"), choose_real, bg="#9e6a03").pack(fill="x")
        tk.Label(
            body,
            text=t("real_hint"),
            bg="#0b0f14",
            fg="#8b949e",
            font=("Segoe UI", 8),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(4, 0))

    def show_status(body, mode: str, port: int):
        gen = state["gen"]
        for widget in body.winfo_children():
            widget.destroy()
        is_sim = mode == "simulation"
        badge_bg = "#0f5132" if is_sim else "#7c2d12"
        badge_fg = "#7ee787" if is_sim else "#ffa657"
        tk.Label(
            body,
            text=t("badge_sim" if is_sim else "badge_real"),
            bg=badge_bg,
            fg=badge_fg,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=6,
        ).pack(anchor="w")
        status_label = tk.Label(body, text=t("starting"), bg="#0b0f14", fg="#e6edf3", font=("Segoe UI", 12, "bold"), anchor="w")
        status_label.pack(fill="x", pady=(16, 4))
        detail = tk.Label(
            body,
            text=t("status_detail"),
            bg="#0b0f14",
            fg="#8b949e",
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
        )
        detail.pack(fill="x")
        url = dashboard_url(port, str(state["lang"]))
        tk.Label(body, text=url, bg="#0b0f14", fg="#58a6ff", font=("Consolas", 10), anchor="w").pack(fill="x", pady=(12, 14))
        buttons = tk.Frame(body, bg="#0b0f14")
        buttons.pack(fill="x", pady=(4, 0))

        def open_dashboard():
            webbrowser.open(dashboard_url(port, str(state["lang"])))

        def change_mode():
            if not messagebox.askyesno(APP_NAME, t("confirm_change_mode")):
                return
            stop_server()
            state["running_mode"] = None
            show_wizard(body)

        def quit_app():
            stop_server()
            root.destroy()

        style_button(buttons, t("btn_open"), open_dashboard, bg="#238636").pack(side="left")
        style_button(buttons, t("btn_change_mode"), change_mode, bg="#30363d").pack(side="left", padx=(10, 0))
        style_button(buttons, t("btn_quit"), quit_app, bg="#8b2c2c").pack(side="right")

        def poll_ready():
            if state["gen"] != gen or stop_event.is_set():
                return
            if health_ok(port):
                status_label.config(text=t("ready"), fg="#7ee787")
                detail.config(text=t("ready_detail"))
                if not args.no_browser and not state.get("browser_opened"):
                    state["browser_opened"] = True
                    webbrowser.open(dashboard_url(port, str(state["lang"])))
                return
            started_at = float(state.get("_started_at") or time.time())
            if time.time() - started_at > HEALTH_TIMEOUT_S:
                status_label.config(text=t("timeout"), fg="#ff7b72")
                detail.config(text=t("timeout_detail", log=str(data_dir / "logs" / "bot.log")))
                return
            root.after(500, poll_ready)

        root.after(300, poll_ready)

    def render():
        """(Re)construit toute la fenetre dans la langue courante."""
        state["gen"] = int(state["gen"]) + 1
        for child in root.winfo_children():
            child.destroy()
        root.title(f"{APP_NAME} {APP_VERSION}")
        container = tk.Frame(root, bg="#0b0f14", padx=26, pady=22)
        container.pack(fill="both", expand=True)

        header = tk.Frame(container, bg="#0b0f14")
        header.pack(fill="x")
        tk.Label(header, text=APP_NAME, bg="#0b0f14", fg="#e6edf3", font=("Segoe UI", 20, "bold"), anchor="w").pack(side="left")
        lang_box = tk.Frame(header, bg="#0b0f14")
        lang_box.pack(side="right", pady=(6, 0))
        for code in SUPPORTED_LANGS:
            active = state["lang"] == code
            tk.Button(
                lang_box,
                text=code.upper(),
                command=lambda c=code: choose_language(c),
                bg="#1f6feb" if active else "#161b22",
                fg="#ffffff" if active else "#8b949e",
                activebackground="#2f81f7",
                activeforeground="#ffffff",
                relief="flat",
                bd=0,
                padx=9,
                pady=3,
                font=("Consolas", 9, "bold"),
                cursor="hand2",
            ).pack(side="left", padx=(4, 0))

        tk.Label(container, text=t("subtitle"), bg="#0b0f14", fg="#8b949e", font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(2, 14))
        body = tk.Frame(container, bg="#0b0f14")
        body.pack(fill="both", expand=True)
        running_mode = state.get("running_mode")
        port = state.get("port")
        if running_mode in ("simulation", "real") and port:
            show_status(body, str(running_mode), int(port))
        else:
            show_wizard(body)

    def choose_language(code: str):
        norm = normalize_lang(code) or DEFAULT_LANG
        if norm == state["lang"]:
            return
        write_language_file(data_dir, norm)
        state["lang"] = norm
        log.info("Langue interface basculee sur %s", norm)
        render()

    def start_mode(mode: str):
        if mode == "real":
            mt5_path = detect_mt5_path()
            if not mt5_path:
                if not messagebox.askyesno(APP_NAME, t("mt5_missing")):
                    mt5_path = DEFAULT_MT5_PATH
                else:
                    chosen = filedialog.askopenfilename(
                        title=t("dlg_mt5_title"),
                        filetypes=[("MetaTrader 5", "terminal64.exe"), (t("dlg_mt5_type"), "*.exe"), (t("dlg_all"), "*.*")],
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
            messagebox.showerror(APP_NAME, t("err_config", err=str(exc)))
            return
        _setup_logging(data_dir)
        log.info("Demarrage mode=%s port=%s data_dir=%s mt5=%s lang=%s", mode, port, data_dir, mt5_path, state["lang"])
        state["mode"] = mode
        state["port"] = port
        state["running_mode"] = mode
        state["_started_at"] = time.time()
        stop_event.clear()
        server = BotServer(port)
        try:
            server.start()
        except Exception as exc:  # pragma: no cover - dialogue d'erreur
            log.exception("Echec demarrage serveur")
            state["running_mode"] = None
            messagebox.showerror(APP_NAME, t("err_start", err=str(exc)))
            return
        state["server"] = server
        render()

    def choose_simulation():
        start_mode("simulation")

    def choose_real():
        confirmed = messagebox.askyesno(t("real_confirm_title"), t("real_confirm_body"), icon="warning", default="no")
        if confirmed:
            start_mode("real")

    def on_close():
        if messagebox.askokcancel(APP_NAME, t("confirm_close")):
            stop_server()
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    render()
    root.mainloop()
    return 0


# --------------------------------------------------------------------------- CLI / headless
def _run_check(data_dir: Path, output: Path | None, lang: str | None = None) -> int:
    frontend = find_frontend_dir()
    result: dict[str, object] = {
        "app": APP_NAME,
        "version": APP_VERSION,
        "ui_language": lang or resolve_ui_language(None, data_dir),
        "assets_ok": (resource_dir() / "assets" / "logo.ico").is_file(),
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
    mode = resolve_headless_mode(getattr(args, "mode", None))
    mt5_path = detect_mt5_path() or DEFAULT_MT5_PATH
    port = args.port or DEFAULT_PORT
    if not port_is_free(port):
        port = pick_port(port)
    _configure_environment(data_dir, mode, port, mt5_path)
    _setup_logging(data_dir)
    log.info("Demarrage headless mode=%s port=%s data_dir=%s lang=%s", mode, port, data_dir, resolve_ui_language(getattr(args, "lang", None), data_dir))
    server = BotServer(port)
    server.start()
    try:
        if not wait_health(port):
            log.error("Le serveur n'a pas repondu sur le port %s", port)
            _safe_print("ERROR: health timeout")
            return 1
        lang = resolve_ui_language(getattr(args, "lang", None), data_dir)
        url = dashboard_url(port, lang)
        _safe_print(f"{APP_NAME} ready: {url} (mode={mode}, lang={lang})")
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
    parser.add_argument("--lang", choices=SUPPORTED_LANGS, default=None, help="langue de l'interface (fr|en), prioritaire sur language.txt")
    parser.add_argument("--check", action="store_true", help="vérifier le bundle puis quitter")
    parser.add_argument("--check-json", default=None, help="écrire le résultat de --check dans un fichier")
    return parser


def startup_error_text(lang: str | None, error: str, log_path: str) -> str:
    """Message affiche si la fenetre Tk n'a pas pu demarrer (FR/EN)."""
    if normalize_lang(lang) == "en":
        return (
            "The MarketSuperBot window could not start.\n\n"
            f"{error}\n\n"
            f"Log file: {log_path}\n\n"
            "You can still start the bot without its window:\n"
            "  MarketSuperBot.exe --no-gui --mode simulation"
        )
    return (
        "La fenetre MarketSuperBot n'a pas pu demarrer.\n\n"
        f"{error}\n\n"
        f"Journal : {log_path}\n\n"
        "Vous pouvez quand meme demarrer le bot sans sa fenetre :\n"
        "  MarketSuperBot.exe --no-gui --mode simulation"
    )


def _show_startup_error(data_dir: Path, exc: BaseException) -> None:
    """Affiche une erreur explicite quand l'interface ne demarre pas (pas de bascule silencieuse)."""
    try:
        _setup_logging(data_dir)
    except Exception:
        pass
    log.error("Echec de l'interface graphique : %s: %s", type(exc).__name__, exc)
    message = startup_error_text(
        resolve_ui_language(None, data_dir),
        f"{type(exc).__name__}: {exc}",
        str(data_dir / "logs" / "launcher.log"),
    )
    _safe_print(message)
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    data_dir = resolve_data_dir(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    if args.check:
        lang = resolve_ui_language(args.lang, data_dir)
        return _run_check(data_dir, Path(args.check_json) if args.check_json else None, lang)
    if args.no_gui or not _has_display():
        return _run_headless(data_dir, args)
    try:
        return _run_gui(data_dir, args)
    except Exception as exc:
        _show_startup_error(data_dir, exc)
        return 1


def _has_display() -> bool:
    if sys.platform.startswith("win"):
        return True
    return bool(os.environ.get("DISPLAY"))


if __name__ == "__main__":
    sys.exit(main())
