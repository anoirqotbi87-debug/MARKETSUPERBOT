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
import math
import os
import random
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
APP_VERSION = "1.2.0"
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


def assets_dir() -> Path:
    """Assets du lanceur (logo, fond) : assets du bundle, sinon desktop/assets en execution source."""
    candidates = [resource_dir() / "assets", repo_root() / "desktop" / "assets"]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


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
        "card_sim_title": "Démarrer en simulation",
        "card_real_title": "Démarrer avec mon compte MT5 connecté",
        "chip_recommended": "RECOMMANDÉ",
        "chip_live": "RÉEL",
        "no_autostart_note": "Le mode est toujours demandé à chaque lancement — rien ne démarre automatiquement.",
        "footer_local": "100 % local · 127.0.0.1 · aucun mot de passe stocké",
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
        "card_sim_title": "Start in simulation",
        "card_real_title": "Start with my connected MT5 account",
        "chip_recommended": "RECOMMENDED",
        "chip_live": "LIVE",
        "no_autostart_note": "The mode is always requested at every launch — nothing starts automatically.",
        "footer_local": "100% local · 127.0.0.1 · no password stored",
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


# --------------------------------------------------------------------------- assistant Tk (Canvas)
# Memes jetons de couleur que le dashboard (frontend/src/index.css).
THEME = {
    "bg": "#090C10",
    "card": "#11161F",
    "panel": "#0D1219",
    "line": "#1A2230",
    "line_strong": "#263243",
    "txt": "#E6EDF3",
    "mut": "#8B98A9",
    "dim": "#5B6676",
    "ok": "#10B981",
    "bad": "#EF4444",
    "warn": "#F59E0B",
    "acc": "#3B82F6",
}
LAUNCHER_W, LAUNCHER_H = 740, 540
ANIM_MS = 50


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    """Convertit une couleur hex (#rgb ou #rrggbb) en composantes 0..255."""
    value = str(color).strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    r, g, b = (max(0, min(255, int(round(v)))) for v in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def blend_color(color_a: str, color_b: str, t: float) -> str:
    """Melange lineaire de deux couleurs hex (t=0 -> color_a, t=1 -> color_b)."""
    t = max(0.0, min(1.0, float(t)))
    ra, ga, ba = hex_to_rgb(color_a)
    rb, gb, bb = hex_to_rgb(color_b)
    return rgb_to_hex((ra + (rb - ra) * t, ga + (gb - ga) * t, ba + (bb - ba) * t))


def rounded_rect_points(x1: float, y1: float, x2: float, y2: float, radius: float, steps: int = 6) -> list[float]:
    """Points d'un polygone Tk approchant un rectangle aux coins arrondis."""
    x1, x2 = min(float(x1), float(x2)), max(float(x1), float(x2))
    y1, y2 = min(float(y1), float(y2)), max(float(y1), float(y2))
    r = max(0.0, min(float(radius), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    if r <= 0.0:
        return [x1, y1, x2, y1, x2, y2, x1, y2]
    points: list[float] = []
    corners = (
        (x1 + r, y1 + r, 180.0, 270.0),
        (x2 - r, y1 + r, 270.0, 360.0),
        (x2 - r, y2 - r, 0.0, 90.0),
        (x1 + r, y2 - r, 90.0, 180.0),
    )
    for cx, cy, start, end in corners:
        for i in range(steps + 1):
            angle = math.radians(start + (end - start) * i / steps)
            points += [cx + r * math.cos(angle), cy + r * math.sin(angle)]
    return points


def _button_style(**overrides: str) -> dict[str, str]:
    """Palette d'un bouton/carte du lanceur (surchargeable par variante)."""
    style = {
        "fill": THEME["card"],
        "hover": "#1A2230",
        "press": THEME["panel"],
        "outline": THEME["line"],
        "outline_hover": THEME["line_strong"],
        "text": THEME["txt"],
        "text_hover": "#FFFFFF",
        "title": THEME["txt"],
        "title_hover": "#FFFFFF",
        "hint": THEME["mut"],
        "hint_hover": "#C7D2DE",
        "accent": THEME["acc"],
        "accent_hover": THEME["acc"],
        "icon_bg": THEME["panel"],
        "icon_line": THEME["line_strong"],
        "chevron": THEME["dim"],
        "chevron_hover": THEME["acc"],
    }
    style.update(overrides)
    return style


def _gen_candles(seed: int = 7, count: int = 72) -> list[tuple[float, float, float, float]]:
    """Serie de bougies normalisees (open, high, low, close dans 0..1), deterministe."""
    rng = random.Random(seed)
    price = 0.0
    raw: list[tuple[float, float, float, float]] = []
    for _ in range(count):
        drift = rng.uniform(-0.55, 0.62)
        open_ = price
        close = price + drift
        high = max(open_, close) + rng.uniform(0.0, 0.35)
        low = min(open_, close) - rng.uniform(0.0, 0.35)
        raw.append((open_, high, low, close))
        price = close
    lo = min(c[2] for c in raw)
    hi = max(c[1] for c in raw)
    span = max(hi - lo, 1e-6)
    return [((o - lo) / span, (h - lo) / span, (l - lo) / span, (cl - lo) / span) for o, h, l, cl in raw]


class _LauncherFx:
    """Animation « trading » du fond : bougies qui defilent, ligne de prix, particules."""

    STEP_PX = 13
    SPEED = 0.45
    BODY_W = 7

    def __init__(self, canvas, x1: float, x2: float, base_y: float, height: float, *, seed: int = 7):
        self.canvas = canvas
        self.x1, self.x2 = float(x1), float(x2)
        self.base_y = float(base_y)
        self.height = float(height)
        self.offset = 0.0
        self.tick_count = 0
        self.candles = _gen_candles(seed=seed, count=72)
        self.count = max(4, int((self.x2 - self.x1) // self.STEP_PX) + 2)
        self.body_up, self.wick_up = "#16564A", "#1F6E5E"
        self.body_down, self.wick_down = "#55262D", "#70343E"
        self.line_color, self.dot_color, self.halo_color = "#1F4B85", "#3B82F6", "#173459"
        tags = ("fx",)
        c = canvas
        rng = random.Random(seed + 101)
        self.particles: list[list[float | int]] = []
        for _ in range(16):
            x = self.x1 + rng.random() * (self.x2 - self.x1)
            y = base_y - rng.random() * (height + 26)
            r = rng.choice((1.0, 1.0, 1.5, 2.0))
            color = rng.choice(("#182A44", "#16332E", "#1B2334"))
            item = c.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="", tags=tags)
            self.particles.append([x, y, -0.06 - rng.random() * 0.16, r, item])
        self.wicks: list[int] = []
        self.bodies: list[int] = []
        for _ in range(self.count):
            self.wicks.append(c.create_line(0, 0, 0, 0, width=1, fill=self.wick_up, tags=tags, state="hidden"))
            self.bodies.append(c.create_rectangle(0, 0, 0, 0, width=0, fill=self.body_up, outline="", tags=tags, state="hidden"))
        self.line = c.create_line(0, 0, 0, 0, fill=self.line_color, width=2, tags=tags, state="hidden")
        self.halo = c.create_oval(0, 0, 0, 0, fill=self.halo_color, outline="", tags=tags, state="hidden")
        self.dot = c.create_oval(0, 0, 0, 0, fill=self.dot_color, outline="", tags=tags, state="hidden")

    def step(self) -> None:
        self.tick_count += 1
        self.offset = (self.offset + self.SPEED) % self.STEP_PX
        c = self.canvas
        n = len(self.candles)
        line_points: list[float] = []
        dot_xy: tuple[float, float] | None = None
        for idx in range(self.count):
            wick = self.wicks[idx]
            body = self.bodies[idx]
            x = self.x1 + idx * self.STEP_PX - self.offset
            cx = x + self.STEP_PX / 2.0
            if x + self.STEP_PX < self.x1 or cx > self.x2:
                c.itemconfigure(wick, state="hidden")
                c.itemconfigure(body, state="hidden")
                continue
            o, h, l, cl = self.candles[idx % n]
            up = cl >= o
            top = self.base_y - h * self.height
            bot = self.base_y - l * self.height
            c.coords(wick, cx, top, cx, bot)
            c.itemconfigure(wick, fill=self.wick_up if up else self.wick_down, state="normal")
            yo = self.base_y - o * self.height
            yc = self.base_y - cl * self.height
            y_top, y_bot = (yo, yc) if yo <= yc else (yc, yo)
            if y_bot - y_top < 2.0:
                y_bot = y_top + 2.0
            c.coords(body, cx - self.BODY_W / 2.0, y_top, cx + self.BODY_W / 2.0, y_bot)
            c.itemconfigure(body, fill=self.body_up if up else self.body_down, state="normal")
            if cx >= self.x1:
                line_points += [cx, yc]
                dot_xy = (cx, yc)
        if len(line_points) >= 4:
            c.coords(self.line, *line_points)
            c.itemconfigure(self.line, state="normal")
        else:
            c.itemconfigure(self.line, state="hidden")
        if dot_xy is not None:
            dx, dy = dot_xy
            dx = min(dx, self.x2 - 10.0)
            c.coords(self.dot, dx - 3, dy - 3, dx + 3, dy + 3)
            c.coords(self.halo, dx - 7, dy - 7, dx + 7, dy + 7)
            c.itemconfigure(self.dot, state="normal")
            c.itemconfigure(self.halo, state="normal")
        span = max(1.0, self.x2 - self.x1)
        top_limit = self.base_y - self.height - 30.0
        for p in self.particles:
            p[0] = float(p[0]) - 0.12
            p[1] = float(p[1]) + float(p[2])
            if p[1] < top_limit:
                p[1] = self.base_y + 4.0
                p[0] = self.x1 + (float(p[0]) * 7.3 % span)
            if p[0] < self.x1:
                p[0] = self.x2
            r = float(p[3])
            c.coords(int(p[4]), float(p[0]) - r, float(p[1]) - r, float(p[0]) + r, float(p[1]) + r)


class _CanvasButton:
    """Bouton ou carte moderne dessine sur un Canvas Tk (coins arrondis, survol anime)."""

    def __init__(self, canvas, box, command, style, *, radius: float = 12, content: dict | None = None):
        self.canvas = canvas
        self.x1, self.y1, self.x2, self.y2 = (float(v) for v in box)
        self.command = command
        self.style = style
        self.radius = radius
        self.content = content or {}
        self.kind = str(self.content.get("kind", "button"))
        self.level = 0.0
        self.target = 0.0
        self.pressed = False
        self.enabled = True
        self._tag = f"btn{id(self)}"
        self.items: dict[str, int] = {}
        self._accent_parts: list[int] = []
        self._build()
        self._bind()
        self.apply()

    # -- construction -------------------------------------------------------
    def _build(self) -> None:
        c = self.canvas
        tags = ("ui", self._tag)
        self.items["body"] = c.create_polygon(
            rounded_rect_points(self.x1, self.y1, self.x2, self.y2, self.radius),
            fill=self.style["fill"], outline=self.style["outline"], width=1, tags=tags,
        )
        if self.kind == "card":
            self._build_card(tags)
        else:
            self.items["text"] = c.create_text(
                (self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0,
                text=str(self.content.get("text", "")), fill=self.style["text"],
                font=self.content.get("font", ("Segoe UI", 10, "bold")), tags=tags,
            )

    def _build_card(self, tags: tuple[str, ...]) -> None:
        c = self.canvas
        style = self.style
        content = self.content
        x1, y1, x2, y2 = self.x1, self.y1, self.x2, self.y2
        cy = (y1 + y2) / 2.0
        strip = c.create_polygon(
            rounded_rect_points(x1 + 1, y1 + 14, x1 + 6, y2 - 14, 2),
            fill=style["accent"], outline="", tags=tags,
        )
        self.items["strip"] = strip
        self._accent_parts.append(strip)
        ib = (x1 + 22, cy - 22, x1 + 66, cy + 22)
        self.items["icon_box"] = c.create_polygon(
            rounded_rect_points(*ib, 12), fill=style["icon_bg"], outline=style["icon_line"], width=1, tags=tags,
        )
        icx, icy = (ib[0] + ib[2]) / 2.0, cy
        icon = str(content.get("icon", "play"))
        if icon == "play":
            self._accent_parts.append(c.create_polygon(
                icx - 5, icy - 8, icx + 9, icy, icx - 5, icy + 8,
                fill=style["accent"], outline="", tags=tags,
            ))
        else:  # trois mini-bougies
            for dx, top, bottom in ((-10, icy + 1, icy + 10), (-1, icy - 10, icy + 9), (8, icy - 2, icy + 10)):
                self._accent_parts.append(c.create_line(icx + dx, top - 4, icx + dx, bottom + 3, width=1, fill=style["accent"], tags=tags))
                self._accent_parts.append(c.create_rectangle(icx + dx - 3, top, icx + dx + 3, bottom, width=0, fill=style["accent"], outline="", tags=tags))
        tx = x1 + 84
        self.items["title"] = c.create_text(
            tx, cy - 15, text=str(content.get("title", "")), anchor="w",
            fill=style["title"], font=("Segoe UI", 13, "bold"), tags=tags,
        )
        hint_w = max(120.0, x2 - tx - 150.0)
        self.items["hint"] = c.create_text(
            tx, cy + 3, text=str(content.get("hint", "")), anchor="nw", justify="left",
            fill=style["hint"], font=("Segoe UI", 9), width=hint_w, tags=tags,
        )
        chip = str(content.get("chip", ""))
        if chip:
            try:
                from tkinter import font as tkfont

                chip_w = tkfont.Font(family="Segoe UI", size=8, weight="bold").measure(chip) + 20
            except Exception:
                chip_w = len(chip) * 7 + 20
            cw = float(max(54, chip_w))
            cx2 = x2 - 20.0
            cx1 = cx2 - cw
            self.items["chip_box"] = c.create_polygon(
                rounded_rect_points(cx1, y1 + 14, cx2, y1 + 36, 11),
                fill=str(content.get("chip_fill", "#0C2B22")),
                outline=str(content.get("chip_line", "#1D6B55")), width=1, tags=tags,
            )
            self.items["chip_text"] = c.create_text(
                (cx1 + cx2) / 2.0, y1 + 25, text=chip,
                fill=str(content.get("chip_text", "#34D399")), font=("Segoe UI", 8, "bold"), tags=tags,
            )
        chevron = content.get("chevron")
        if chevron is not None:
            chx, chy = float(chevron[0]), float(chevron[1])
            self.items["chevron"] = c.create_line(
                chx - 4, chy - 8, chx + 4, chy, chx - 4, chy + 8,
                fill=style["chevron"], width=2, capstyle="round", joinstyle="round", tags=tags,
            )

    # -- evenements ---------------------------------------------------------
    def _bind(self) -> None:
        c = self.canvas
        c.tag_bind(self._tag, "<Enter>", self._on_enter)
        c.tag_bind(self._tag, "<Leave>", self._on_leave)
        c.tag_bind(self._tag, "<Button-1>", self._on_press)
        c.tag_bind(self._tag, "<ButtonRelease-1>", self._on_release)

    def _contains(self, event) -> bool:
        if event is None:
            return True
        return self.x1 <= float(event.x) <= self.x2 and self.y1 <= float(event.y) <= self.y2

    def _on_enter(self, _event=None) -> None:
        if not self.enabled:
            return
        self.target = 1.0
        try:
            self.canvas.configure(cursor="hand2")
        except Exception:
            pass

    def _on_leave(self, _event=None) -> None:
        self.target = 0.0
        self.pressed = False
        try:
            self.canvas.configure(cursor="")
            self.apply()
        except Exception:
            pass

    def _on_press(self, _event=None) -> None:
        if not self.enabled:
            return
        self.pressed = True
        self.apply()

    def _on_release(self, event=None) -> None:
        was = self.pressed
        self.pressed = False
        try:
            self.apply()
        except Exception:
            pass
        if was and self.enabled and self._contains(event):
            self.command()

    # -- rendu --------------------------------------------------------------
    def apply(self) -> None:
        c = self.canvas
        style = self.style
        lvl = self.level
        accent = blend_color(style["accent"], style.get("accent_hover", style["accent"]), lvl)
        if self.pressed:
            body_fill, body_outline = style["press"], style["outline_hover"]
        else:
            body_fill = blend_color(style["fill"], style["hover"], lvl)
            body_outline = blend_color(style["outline"], style["outline_hover"], lvl)
        c.itemconfigure(self.items["body"], fill=body_fill, outline=body_outline, width=2 if self.pressed else 1)
        for part in self._accent_parts:
            c.itemconfigure(part, fill=accent)
        if "text" in self.items:
            c.itemconfigure(self.items["text"], fill=blend_color(style["text"], style["text_hover"], lvl))
            return
        c.itemconfigure(self.items["icon_box"], outline=blend_color(style["icon_line"], accent, lvl),
                        fill=blend_color(style["icon_bg"], accent, 0.10 * lvl))
        c.itemconfigure(self.items["title"], fill=blend_color(style["title"], style["title_hover"], lvl))
        c.itemconfigure(self.items["hint"], fill=blend_color(style["hint"], style["hint_hover"], lvl))
        if "chevron" in self.items:
            c.itemconfigure(self.items["chevron"], fill=blend_color(style["chevron"], style["chevron_hover"], lvl))

    def step(self) -> None:
        if self.level == self.target:
            return
        delta = self.target - self.level
        if abs(delta) < 0.03:
            self.level = self.target
        else:
            self.level += delta * 0.38
        self.apply()

    def dispose(self) -> None:
        try:
            self.canvas.delete(self._tag)
        except Exception:
            pass


def _apply_window_icon(root, state: dict[str, object]) -> None:
    """Applique le logo MarketSuperBot comme icone de fenetre / barre des taches."""
    assets = assets_dir()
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
        "server": None, "port": None,
        "running_mode": None,
        "lang": resolve_ui_language(getattr(args, "lang", None), data_dir),
        "gen": 0,
        "browser_opened": False,
        "_images": {},
        "_buttons": [],
        "_fx": None,
        "_status": None,
        "_closed": False,
        "_tick_id": None,
    }
    stop_event = threading.Event()

    root = tk.Tk()
    root.title(f"{APP_NAME} {APP_VERSION}")
    root.configure(bg=THEME["bg"])
    root.resizable(False, False)
    try:
        root.update_idletasks()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        px = max(0, (sw - LAUNCHER_W) // 2)
        py = max(0, (sh - LAUNCHER_H) // 3)
        root.geometry(f"{LAUNCHER_W}x{LAUNCHER_H}+{px}+{py}")
    except tk.TclError:
        root.geometry(f"{LAUNCHER_W}x{LAUNCHER_H}")
    _apply_window_icon(root, state)

    canvas = tk.Canvas(root, width=LAUNCHER_W, height=LAUNCHER_H, bg=THEME["bg"], highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)

    def t(key: str, **fmt: object) -> str:
        return ui_text(str(state["lang"]), key, **fmt)

    def load_image(name: str):
        images = state["_images"]
        assert isinstance(images, dict)
        if name in images:
            return images[name]
        img = None
        try:
            path = assets_dir() / name
            if path.is_file():
                img = tk.PhotoImage(file=str(path))
        except Exception:
            img = None
        images[name] = img
        return img

    def add_button(box, command, style, *, radius: float = 12, content: dict | None = None) -> _CanvasButton:
        button = _CanvasButton(canvas, box, command, style, radius=radius, content=content)
        buttons = state["_buttons"]
        assert isinstance(buttons, list)
        buttons.append(button)
        return button

    def stop_server():
        server = state.get("server")
        if isinstance(server, BotServer):
            server.stop()
        state["server"] = None
        stop_event.clear()

    def draw_header() -> None:
        canvas.create_rectangle(28, 74, LAUNCHER_W - 28, 75, fill=THEME["line"], outline="", tags=("ui",))
        logo = load_image("logo-64.png")
        if logo is not None:
            try:
                small = logo.subsample(2, 2)
                state["_logo_small"] = small
                canvas.create_image(28, 20, anchor="nw", image=small, tags=("ui",))
            except Exception:
                pass
        canvas.create_text(68, 21, text=APP_NAME.upper(), anchor="nw", fill=THEME["txt"], font=("Segoe UI", 15, "bold"), tags=("ui",))
        canvas.create_text(68, 44, text=t("subtitle"), anchor="nw", fill=THEME["mut"], font=("Segoe UI", 9), tags=("ui",))
        # selecteur de langue segmente FR / EN
        lx2 = LAUNCHER_W - 28
        lx1 = lx2 - 108
        canvas.create_polygon(rounded_rect_points(lx1, 20, lx2, 48, 10), fill=THEME["panel"], outline=THEME["line"], width=1, tags=("ui",))
        for i, code in enumerate(SUPPORTED_LANGS):
            active = state["lang"] == code
            bx1 = lx1 + 4 + i * 52
            if active:
                palette = {
                    "fill": THEME["acc"], "hover": "#4A8DF8", "press": "#2563EB",
                    "outline": THEME["acc"], "outline_hover": "#60A5FA",
                    "text": "#FFFFFF", "text_hover": "#FFFFFF",
                }
            else:
                palette = {
                    "fill": THEME["panel"], "hover": "#1A2230", "press": THEME["panel"],
                    "outline": THEME["panel"], "outline_hover": "#263243",
                    "text": THEME["mut"], "text_hover": THEME["txt"],
                }
            add_button(
                (bx1, 23, bx1 + 48, 45), lambda c=code: choose_language(c), _button_style(**palette), radius=8,
                content={"text": code.upper(), "font": ("Consolas", 9, "bold")},
            )

    def draw_footer() -> None:
        canvas.create_text(28, 520, text=t("footer_local"), anchor="nw", fill=THEME["dim"], font=("Segoe UI", 8), tags=("ui",))
        canvas.create_text(LAUNCHER_W - 28, 520, text=f"{APP_NAME} v{APP_VERSION}", anchor="ne", fill=THEME["dim"], font=("Consolas", 8), tags=("ui",))

    def draw_wizard() -> None:
        canvas.create_text(28, 92, text=t("wizard_q"), anchor="nw", fill=THEME["txt"], font=("Segoe UI", 17, "bold"), tags=("ui",))
        canvas.create_text(28, 124, text=t("wizard_steps"), anchor="nw", fill=THEME["mut"], font=("Segoe UI", 9), width=684, tags=("ui",))
        sim_style = _button_style(
            fill="#0F1E1B", hover="#12291F", press="#0C1A17",
            outline="#1D4A3F", outline_hover=THEME["ok"],
            accent=THEME["ok"], accent_hover="#34D399",
            icon_bg="#0A1513", icon_line="#1D4A3F",
            chevron=THEME["dim"], chevron_hover=THEME["ok"],
        )
        add_button((28, 170, LAUNCHER_W - 28, 282), choose_simulation, sim_style, radius=14, content={
            "kind": "card", "icon": "play", "title": t("card_sim_title"), "hint": t("sim_hint"),
            "chip": t("chip_recommended"), "chip_fill": "#0C2B22", "chip_line": "#1D6B55", "chip_text": "#34D399",
            "chevron": (LAUNCHER_W - 28 - 30, 226),
        })
        real_style = _button_style(
            fill="#1D1810", hover="#282012", press="#15110B",
            outline="#5A4218", outline_hover=THEME["warn"],
            accent=THEME["warn"], accent_hover="#FBBF24",
            icon_bg="#140F08", icon_line="#5A4218",
            chevron=THEME["dim"], chevron_hover=THEME["warn"],
        )
        add_button((28, 294, LAUNCHER_W - 28, 422), choose_real, real_style, radius=14, content={
            "kind": "card", "icon": "candles", "title": t("card_real_title"), "hint": t("real_hint"),
            "chip": t("chip_live"), "chip_fill": "#2B1D0B", "chip_line": "#7A5316", "chip_text": "#FBBF24",
            "chevron": (LAUNCHER_W - 28 - 30, 358),
        })
        canvas.create_text(28, 434, text=t("no_autostart_note"), anchor="nw", fill=THEME["dim"], font=("Segoe UI", 8), tags=("ui",))

    def draw_status(mode: str, port: int) -> None:
        gen = int(state["gen"])
        is_sim = mode == "simulation"
        badge = t("badge_sim" if is_sim else "badge_real")
        try:
            from tkinter import font as tkfont

            badge_w = float(tkfont.Font(family="Segoe UI", size=9, weight="bold").measure(badge) + 28)
        except Exception:
            badge_w = float(len(badge) * 7 + 28)
        canvas.create_polygon(
            rounded_rect_points(28, 90, 28 + badge_w, 116, 13),
            fill="#0B2A21" if is_sim else "#2A1D0B",
            outline="#155E4B" if is_sim else "#7A5316", width=1, tags=("ui",),
        )
        canvas.create_text(
            28 + badge_w / 2.0, 103, text=badge, fill="#34D399" if is_sim else "#FBBF24",
            font=("Segoe UI", 9, "bold"), tags=("ui",),
        )
        dot = canvas.create_oval(29, 141, 39, 151, fill=THEME["acc"], outline="", tags=("ui",))
        title = canvas.create_text(48, 146, text=t("starting"), anchor="w", fill=THEME["txt"], font=("Segoe UI", 18, "bold"), tags=("ui",))
        detail = canvas.create_text(
            28, 174, text=t("status_detail"), anchor="nw", justify="left",
            fill=THEME["mut"], font=("Segoe UI", 9), width=684, tags=("ui",),
        )
        canvas.create_polygon(
            rounded_rect_points(28, 232, LAUNCHER_W - 28, 272, 12),
            fill=THEME["panel"], outline="#1E293B", width=1, tags=("ui",),
        )
        canvas.create_text(44, 252, text=dashboard_url(port, str(state["lang"])), anchor="w", fill="#60A5FA", font=("Consolas", 10), tags=("ui",))
        canvas.create_polygon(rounded_rect_points(28, 292, LAUNCHER_W - 28, 298, 3), fill=THEME["card"], outline="", tags=("ui",))
        bar_fill = canvas.create_polygon(rounded_rect_points(28, 292, LAUNCHER_W - 28, 298, 3), fill=THEME["acc"], outline="", tags=("ui",))

        def open_dashboard():
            webbrowser.open(dashboard_url(port, str(state["lang"])))

        def change_mode():
            if not messagebox.askyesno(APP_NAME, t("confirm_change_mode")):
                return
            stop_server()
            state["running_mode"] = None
            render()

        def quit_app():
            stop_server()
            shutdown()

        add_button((28, 330, 262, 382), open_dashboard, _button_style(
            fill="#059669", hover="#10B981", press="#047857", outline="#059669", outline_hover="#34D399",
            text="#FFFFFF", text_hover="#FFFFFF",
        ), radius=12, content={"text": t("btn_open"), "font": ("Segoe UI", 10, "bold")})
        add_button((274, 330, 452, 382), change_mode, _button_style(), radius=12, content={
            "text": t("btn_change_mode"), "font": ("Segoe UI", 10, "bold"),
        })
        add_button((464, 330, LAUNCHER_W - 28, 382), quit_app, _button_style(
            fill=THEME["card"], hover="#2A1416", press="#1A0D0F", outline="#3A1D20", outline_hover=THEME["bad"],
            text="#F87171", text_hover="#FCA5A5",
        ), radius=12, content={"text": t("btn_quit"), "font": ("Segoe UI", 10, "bold")})

        state["_status"] = {
            "gen": gen, "port": port, "phase": "starting", "t": 0,
            "items": {"dot": dot, "title": title, "detail": detail, "bar": bar_fill},
        }

        def set_phase(phase: str, **fmt: object) -> None:
            st = state.get("_status")
            if not isinstance(st, dict) or st.get("gen") != gen or state["gen"] != gen:
                return
            st["phase"] = phase
            items = st["items"]
            assert isinstance(items, dict)
            if phase == "ready":
                canvas.itemconfigure(items["title"], text=t("ready"), fill=THEME["ok"])
                canvas.itemconfigure(items["detail"], text=t("ready_detail"))
                canvas.coords(items["bar"], *rounded_rect_points(28, 292, LAUNCHER_W - 28, 298, 3))
                canvas.itemconfigure(items["bar"], fill=THEME["ok"], state="normal")
            elif phase == "timeout":
                canvas.itemconfigure(items["title"], text=t("timeout"), fill=THEME["bad"])
                canvas.itemconfigure(items["detail"], text=t("timeout_detail", **fmt))
                canvas.coords(items["bar"], *rounded_rect_points(28, 292, LAUNCHER_W - 28, 298, 3))
                canvas.itemconfigure(items["bar"], fill=THEME["bad"], state="normal")

        def poll_ready():
            if state["gen"] != gen or stop_event.is_set():
                return
            if health_ok(port):
                set_phase("ready")
                if not args.no_browser and not state.get("browser_opened"):
                    state["browser_opened"] = True
                    webbrowser.open(dashboard_url(port, str(state["lang"])))
                return
            started_at = float(state.get("_started_at") or time.time())
            if time.time() - started_at > HEALTH_TIMEOUT_S:
                set_phase("timeout", log=str(data_dir / "logs" / "bot.log"))
                return
            root.after(500, poll_ready)

        root.after(300, poll_ready)

    def animate_status() -> None:
        st = state.get("_status")
        if not isinstance(st, dict):
            return
        items = st.get("items")
        if not isinstance(items, dict):
            return
        phase = st.get("phase")
        st["t"] = int(st.get("t", 0)) + 1
        tsec = int(st["t"]) * ANIM_MS / 1000.0
        if phase == "starting":
            wave = 0.5 + 0.5 * math.sin(tsec * 6.0)
            r = 4.0 + 1.8 * wave
            canvas.coords(items["dot"], 34 - r, 146 - r, 34 + r, 146 + r)
            canvas.itemconfigure(items["dot"], fill=blend_color(THEME["acc"], "#93C5FD", wave))
            frac = (tsec * 0.42) % 1.0
            left, right, seg = 28.0, float(LAUNCHER_W - 28), 170.0
            x = left + frac * (right - left + seg) - seg
            a, b = max(left, x), min(right, x + seg)
            if b - a > 6.0:
                canvas.coords(items["bar"], *rounded_rect_points(a, 292, b, 298, 3))
                canvas.itemconfigure(items["bar"], fill=THEME["acc"], state="normal")
            else:
                canvas.itemconfigure(items["bar"], state="hidden")
        elif phase == "ready":
            canvas.coords(items["dot"], 30, 142, 38, 150)
            canvas.itemconfigure(items["dot"], fill=THEME["ok"])
        elif phase == "timeout":
            canvas.coords(items["dot"], 30, 142, 38, 150)
            canvas.itemconfigure(items["dot"], fill=THEME["bad"])

    def shutdown() -> None:
        if state.get("_closed"):
            return
        state["_closed"] = True
        tick_id = state.get("_tick_id")
        if tick_id:
            try:
                root.after_cancel(tick_id)
            except Exception:
                pass
        # La destruction est differee au tour d'inactivite de Tk : detruire la racine depuis
        # un callback tag_bind (<ButtonRelease-1>) est un cas limite qui peut corrompre Tcl.
        def destroy_root() -> None:
            try:
                root.destroy()
            except Exception:
                pass

        try:
            root.after_idle(destroy_root)
        except Exception:
            destroy_root()

    def tick() -> None:
        if state.get("_closed"):
            return
        try:
            fx = state.get("_fx")
            if isinstance(fx, _LauncherFx):
                fx.step()
            buttons = state.get("_buttons")
            if isinstance(buttons, list):
                for button in buttons:
                    button.step()
            animate_status()
            state["_tick_id"] = root.after(ANIM_MS, tick)
        except tk.TclError:
            return

    def render():
        """(Re)construit toute la fenetre dans la langue courante."""
        state["gen"] = int(state["gen"]) + 1
        state["_buttons"] = []
        state["_status"] = None
        canvas.delete("all")
        canvas.configure(cursor="")
        image = load_image("launcher_bg.png")
        if image is not None:
            canvas.create_image(0, 0, anchor="nw", image=image, tags=("bg",))
        else:
            canvas.create_rectangle(0, 0, LAUNCHER_W, LAUNCHER_H, fill=THEME["bg"], outline="", tags=("bg",))
        state["_fx"] = _LauncherFx(canvas, 28, LAUNCHER_W - 28, 494, 32)
        draw_header()
        running_mode = state.get("running_mode")
        port = state.get("port")
        if running_mode in ("simulation", "real") and port:
            draw_status(str(running_mode), int(port))
        else:
            draw_wizard()
        draw_footer()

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
        if state.get("_closed"):
            return
        if messagebox.askokcancel(APP_NAME, t("confirm_close")):
            stop_server()
            shutdown()

    root.protocol("WM_DELETE_WINDOW", on_close)
    render()
    state["_tick_id"] = root.after(ANIM_MS, tick)
    root.mainloop()
    return 0


# --------------------------------------------------------------------------- CLI / headless
def _run_check(data_dir: Path, output: Path | None, lang: str | None = None) -> int:
    frontend = find_frontend_dir()
    result: dict[str, object] = {
        "app": APP_NAME,
        "version": APP_VERSION,
        "ui_language": lang or resolve_ui_language(None, data_dir),
        "assets_ok": (assets_dir() / "logo.ico").is_file(),
        "background_ok": (assets_dir() / "launcher_bg.png").is_file(),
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
