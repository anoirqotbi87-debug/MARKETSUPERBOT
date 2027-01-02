"""Lanceur Windows de MarketSuperBot — widget vertical 420x720 sans cadre, coins arrondis (concept A).

Ce script est l'entrypoint de l'application packagée (PyInstaller). Il :
1. choisit le dossier de données utilisateur (%LOCALAPPDATA%\\MarketSuperBot) ;
2. a chaque lancement, affiche le widget : Simulation ou Compte réel MT5
   (aucun demarrage automatique : le mode est toujours choisi par l'utilisateur) ;
3. génère un fichier .env sans secret (jeton API aléatoire, garde-fous actifs) ;
4. démarre le serveur local sur 127.0.0.1 uniquement et ouvre le dashboard ;
5. affiche en temps réel les KPI du bot (GET /api/kpi, lecture seule, jeton Bearer
   lu dans .env) : winrate, Sharpe 30 j, drawdown max, positions ouvertes et courbe
   d'équité — plus les actions Ouvrir le dashboard / Changer de mode / Quitter ;
6. vérifie en arrière-plan (non bloquant, timeout court) la dernière release publiée
   et, si une version plus récente existe, affiche un bandeau cliquable « Mise à jour
   disponible » qui ouvre la page de téléchargement dans le navigateur (aucune
   installation automatique ; silencieux hors-ligne).

Options utiles (tests / support) :
  --check                 vérifie le bundle (dashboard présent, imports OK) puis quitte
  --check-update          interroge la dernière version publiée, affiche le résultat puis quitte
  --mode simulation|real  mode du lanceur sans interface (--no-gui) ; sans cette option : simulation
  --data-dir PATH         dossier de données utilisateur (défaut %LOCALAPPDATA%\\MarketSuperBot)
  --port N                port HTTP local (défaut 8000, sinon premier port libre)
  --no-browser            n'ouvre pas le navigateur
  --no-gui                démarre sans fenêtre Tk et reste au premier plan (console/CI)
  --no-update-check       ne pas vérifier les mises à jour (aussi : MSB_NO_UPDATE_CHECK=1)
  --setup                 (compatibilite) l'assistant est de toute facon toujours affiche
  --lang fr|en            force la langue de l'interface (prioritaire sur language.txt)
  --hwid                  affiche l'identifiant machine (HWID) puis quitte
  --license-status        affiche l'etat de licence local (JSON) puis quitte
  --activate-key KEY      active une cle d'essai ou de licence dans --data-dir
  --offline               avec --license-status/--activate-key : sans appel Internet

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
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "MarketSuperBot"
APP_VERSION = "1.6.0"
DEFAULT_PORT = 8000
HEALTH_TIMEOUT_S = 180.0
KPI_POLL_S = 1.2
ENV_FILE_NAME = ".env"
LANG_FILE_NAME = "language.txt"
LAUNCH_MODE_KEY = "MSB_LAUNCH_MODE"
LICENSE_EMAIL = "anoirqotbi87@gmail.com"
LICENSE_PRICE_EUR = 59

# Verification de mise a jour au lancement (lecture seule, non bloquante) :
# derniere release publique GitHub -> bandeau cliquable dans le widget si une
# version plus recente que APP_VERSION est publiee. Aucun telechargement ni
# installation automatique : le clic ouvre seulement la page dans le navigateur.
UPDATE_REPO = "anoirqotbi87-debug/marketsuperbot-site"
UPDATE_API_URL = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"
UPDATE_RELEASES_PAGE = f"https://github.com/{UPDATE_REPO}/releases/latest"
UPDATE_ASSET_NAME = "MarketSuperBot-Setup.exe"
UPDATE_CHECK_TIMEOUT_S = 3.0
UPDATE_RECHECK_S = 6 * 3600.0
UPDATE_DISABLE_ENV = "MSB_NO_UPDATE_CHECK"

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
        # --- widget KPI v1.3 (concept A)
        "hdr_sub": "Widget v1.5 · local",
        "pin_tip": "Épingler au premier plan",
        "kpi_kicker_idle": "AUCUNE SESSION ACTIVE",
        "idle_sub": "Choisissez un mode ci-dessous pour démarrer le bot.",
        "kpi_kicker_real": "COMPTE RÉEL MT5",
        "kpi_kicker_sim": "SIMULATION · AUCUN ORDRE RÉEL",
        "kpi_status_online": "En ligne · MT5 connecté",
        "kpi_status_online_sim": "En ligne · simulation",
        "kpi_status_mt5_off": "En ligne · MT5 non connecté",
        "kpi_status_paused": "Bot en pause",
        "kpi_status_degraded": "MT5 non connecté · bot en attente",
        "kpi_status_killed": "Kill-switch actif · trading arrêté",
        "kpi_day_pnl": "P&L du jour {pnl}",
        "kpi_cent_prefix": "Compte cent · ",
        "kpi_reading": "Lecture des KPI…",
        "kpi_ago": "il y a {s} s",
        "kpi_ago_wait": "—",
        "tile_winrate": "WINRATE",
        "tile_sharpe": "SHARPE (30 J)",
        "tile_drawdown": "DRAWDOWN MAX",
        "tile_positions": "POSITIONS OUVERTES",
        "tile_waiting": "en attente de session",
        "kpi_no_deals": "pas encore de clôture",
        "kpi_winrate_sub": "{w} W · {l} L · bot",
        "kpi_sharpe_sub": "ratio · {n} j actifs",
        "kpi_sharpe_min": "min. 5 jours actifs",
        "kpi_dd_sub": "jour {day} % · lim. {limit} %",
        "kpi_pos_sub": "bot {bot} · manuel {manual}",
        "kpi_equity_label": "ÉQUITÉ · 30 DERNIÈRES MINUTES",
        "kpi_live": "● temps réel",
        "kpi_range": "plage {a} → {b} {cur}",
        "kpi_last": "dernier relevé il y a {s} s",
        "kpi_empty_equity": "Le graphique d'équité et les KPI s'animeront dès le démarrage.",
        "kpi_no_data": "—",
        "mode_sim_title": "Simulation",
        "mode_sim_sub": "Argent fictif · sans MT5",
        "mode_real_title": "Compte réel",
        "mode_real_sub": "MT5 connecté · ordres réels",
        "close_note": "Fermer cette fenêtre arrête le bot.",
        "starting_sub": "Le dashboard va s'ouvrir dans votre navigateur.",
        "timeout_sub": "Vérifiez {log} puis relancez.",
        # --- verification de mise a jour au lancement (v1.4)
        "update_available": "Mise à jour v{version} disponible — Télécharger",
        "update_tip": "Ouvre la page de téléchargement dans votre navigateur — aucune installation automatique.",
        "update_title": "Mise à jour v{version} disponible",
        # --- fenetre sans cadre (v1.5) : controles compacts reduire / fermer
        "btn_minimize": "Réduire",
        "btn_close_window": "Fermer",
        # --- essai & licence (v1.6)
        "lic_title": "MarketSuperBot — Essai & licence",
        "lic_head": "Essai réel 14 jours ou licence 59 €",
        "lic_intro": (
            "La simulation reste gratuite et illimitée. Le mode réel MT5 nécessite une clé : "
            "essai complet de 14 jours (gratuit, sur demande) ou licence 59 € à vie pour la "
            "version majeure achetée, mises à jour incluses 12 mois."
        ),
        "lic_hwid_label": "Identifiant machine (HWID) : {hwid}",
        "lic_key_label": "Clé d'activation (essai MSBT1…, licence MSBL1… ou clé Lemon Squeezy)",
        "lic_btn_activate": "Activer la clé",
        "lic_btn_trial": "Demander mon essai 14 jours",
        "lic_btn_buy": "Acheter — 59 €",
        "lic_btn_close": "Fermer",
        "lic_activating": "Vérification de la clé…",
        "lic_activated_title": "Licence activée",
        "lic_activated_ok": "Clé activée — le mode réel MT5 est débloqué.",
        "lic_mail_opened": "Votre messagerie s'ouvre avec le message pré-rempli : envoyez-le pour recevoir votre clé par e-mail.",
        "lic_mail_failed": "Impossible d'ouvrir la messagerie. Écrivez à anoirqotbi87@gmail.com en indiquant votre HWID.",
        "lic_err_empty": "Collez d'abord votre clé d'activation.",
        "lic_err_invalid_signature": "Clé invalide ou altérée. Vérifiez qu'elle a été copiée en entier.",
        "lic_err_invalid_format": "Format de clé non reconnu.",
        "lic_err_wrong_machine": "Cette clé est liée à une autre machine (HWID différent).",
        "lic_err_not_active": "Clé inactive ou expirée. Contactez anoirqotbi87@gmail.com.",
        "lic_err_already_activated": "Un essai a déjà été activé sur ce poste. Choisissez l'achat d'une licence.",
        "lic_err_network": "Connexion impossible. Vérifiez votre accès Internet puis réessayez.",
        "lic_err_generic": "Activation impossible. Vérifiez la clé et réessayez.",
        "lic_state_none": "Essai 14 jours ou licence 59 € — activer une clé",
        "lic_state_trial": "Essai actif · {days} j restants — gérer",
        "lic_state_trial_expired": "Essai terminé — acheter la licence 59 €",
        "lic_state_full": "Licence active · MAJ jusqu'au {date} — détails",
        "lic_state_full_unlimited": "Licence active · mises à jour illimitées — détails",
        "lic_state_paid": "Licence active (Lemon Squeezy) — détails",
        "lic_state_paid_unverified": "Licence à revalider (connexion requise) — détails",
        "lic_state_invalid": "Licence invalide — réactiver une clé",
        "lic_tip": "Cliquez pour activer une clé d'essai 14 jours ou une licence 59 €. Simulation gratuite et illimitée, sans clé.",
        "mode_real_sub_locked": "Essai 14 j ou licence",
        "chip_trial": "ESSAI 14 J",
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
        # --- KPI widget v1.3 (concept A)
        "hdr_sub": "v1.5 widget · local",
        "pin_tip": "Pin on top",
        "kpi_kicker_idle": "NO ACTIVE SESSION",
        "idle_sub": "Choose a mode below to start the bot.",
        "kpi_kicker_real": "LIVE MT5 ACCOUNT",
        "kpi_kicker_sim": "SIMULATION · NO REAL ORDER",
        "kpi_status_online": "Online · MT5 connected",
        "kpi_status_online_sim": "Online · simulation",
        "kpi_status_mt5_off": "Online · MT5 not connected",
        "kpi_status_paused": "Bot paused",
        "kpi_status_degraded": "MT5 not connected · bot waiting",
        "kpi_status_killed": "Kill-switch active · trading stopped",
        "kpi_day_pnl": "Today's P&L {pnl}",
        "kpi_cent_prefix": "Cent account · ",
        "kpi_reading": "Reading KPIs…",
        "kpi_ago": "{s}s ago",
        "kpi_ago_wait": "—",
        "tile_winrate": "WINRATE",
        "tile_sharpe": "SHARPE (30D)",
        "tile_drawdown": "MAX DRAWDOWN",
        "tile_positions": "OPEN POSITIONS",
        "tile_waiting": "waiting for session",
        "kpi_no_deals": "no close yet",
        "kpi_winrate_sub": "{w} W · {l} L · bot",
        "kpi_sharpe_sub": "ratio · {n} active d",
        "kpi_sharpe_min": "min. 5 active days",
        "kpi_dd_sub": "day {day}% · lim. {limit}%",
        "kpi_pos_sub": "bot {bot} · manual {manual}",
        "kpi_equity_label": "EQUITY · LAST 30 MINUTES",
        "kpi_live": "● live",
        "kpi_range": "range {a} → {b} {cur}",
        "kpi_last": "last reading {s}s ago",
        "kpi_empty_equity": "The equity chart and KPIs will animate once started.",
        "kpi_no_data": "—",
        "mode_sim_title": "Simulation",
        "mode_sim_sub": "Fake money · no MT5",
        "mode_real_title": "Live account",
        "mode_real_sub": "MT5 connected · real orders",
        "close_note": "Closing this window stops the bot.",
        "starting_sub": "The dashboard will open in your browser.",
        "timeout_sub": "Check {log} and restart.",
        # --- launch-time update check (v1.4)
        "update_available": "Update v{version} available — Download",
        "update_tip": "Opens the download page in your browser — no automatic installation.",
        "update_title": "Update v{version} available",
        # --- frameless window (v1.5): compact minimize / close controls
        "btn_minimize": "Minimize",
        "btn_close_window": "Close",
        # --- trial & license (v1.6)
        "lic_title": "MarketSuperBot — Trial & license",
        "lic_head": "14-day live trial or €59 license",
        "lic_intro": (
            "Simulation stays free and unlimited. Live MT5 mode requires a key: "
            "a full 14-day trial (free, on request) or a €59 lifetime license for the "
            "purchased major version, with 12 months of updates included."
        ),
        "lic_hwid_label": "Machine ID (HWID): {hwid}",
        "lic_key_label": "Activation key (trial MSBT1…, license MSBL1… or Lemon Squeezy key)",
        "lic_btn_activate": "Activate key",
        "lic_btn_trial": "Request my 14-day trial",
        "lic_btn_buy": "Buy — €59",
        "lic_btn_close": "Close",
        "lic_activating": "Checking the key…",
        "lic_activated_title": "License activated",
        "lic_activated_ok": "Key activated — live MT5 mode is unlocked.",
        "lic_mail_opened": "Your mail app opens with a pre-filled message: send it to receive your key by e-mail.",
        "lic_mail_failed": "Could not open the mail app. Write to anoirqotbi87@gmail.com with your HWID.",
        "lic_err_empty": "Paste your activation key first.",
        "lic_err_invalid_signature": "Invalid or altered key. Check it was copied entirely.",
        "lic_err_invalid_format": "Unrecognized key format.",
        "lic_err_wrong_machine": "This key is bound to another machine (different HWID).",
        "lic_err_not_active": "Inactive or expired key. Contact anoirqotbi87@gmail.com.",
        "lic_err_already_activated": "A trial was already activated on this PC. Choose to buy a license.",
        "lic_err_network": "Connection failed. Check your Internet access and try again.",
        "lic_err_generic": "Activation failed. Check the key and try again.",
        "lic_state_none": "14-day trial or €59 license — activate a key",
        "lic_state_trial": "Trial active · {days} d left — manage",
        "lic_state_trial_expired": "Trial ended — buy the €59 license",
        "lic_state_full": "License active · updates until {date} — details",
        "lic_state_full_unlimited": "License active · unlimited updates — details",
        "lic_state_paid": "License active (Lemon Squeezy) — details",
        "lic_state_paid_unverified": "License needs revalidation (connection required) — details",
        "lic_state_invalid": "Invalid license — activate a key again",
        "lic_tip": "Click to activate a 14-day trial key or a €59 license. Simulation is free and unlimited, no key required.",
        "mode_real_sub_locked": "Trial or license required",
        "chip_trial": "TRIAL 14 D",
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


# --------------------------------------------------------------------------- essai & licence (v1.6)
def license_hwid() -> str:
    """Identifiant materiel stable du poste (HWID), '' si indisponible."""
    try:
        from src.core import licensing

        return licensing.machine_id()
    except Exception:
        return ""


def license_state(data_dir, *, online: bool = True, now=None, hwid: str | None = None, post=None) -> dict:
    """Etat de licence local (ne leve jamais) : dict license_status ou etat 'invalid' de repli."""
    try:
        from src.core import licensing

        return licensing.license_status(Path(data_dir), now=now, hwid=hwid, online=online, post=post)
    except Exception:
        return {
            "state": "invalid", "valid": False, "type": None, "email": None,
            "activated_at": None, "expires_at": None, "days_left": None,
            "updates_until": None, "updates_active": None, "verified": None,
            "reason": "unavailable", "hwid": "",
        }


def activate_license_key(
    data_dir, raw_key: str, *, online: bool = True, now=None, hwid: str | None = None, post=None
) -> dict:
    """Active une cle d'essai / licence / Lemon Squeezy (ne leve jamais)."""
    try:
        from src.core import licensing

        return licensing.activate_key(Path(data_dir), raw_key, now=now, hwid=hwid, online=online, post=post)
    except Exception as exc:
        return {"ok": False, "error": "unavailable", "state": "invalid", "valid": False, "reason": str(exc)}


def format_license_date(ts, lang: str) -> str:
    fmt = "%d/%m/%Y" if normalize_lang(lang) == "fr" else "%Y-%m-%d"
    try:
        return time.strftime(fmt, time.localtime(float(ts)))
    except Exception:
        return "—"


def license_state_text(status: object, lang: str) -> str:
    """Libelle court FR/EN de l'etat de licence (barre du widget, dialogue)."""
    st = status if isinstance(status, dict) else {}
    state = str(st.get("state") or "none")
    if state == "trial":
        try:
            days = max(1, int(st.get("days_left") or 0))
        except Exception:
            days = 1
        return ui_text(lang, "lic_state_trial", days=days)
    if state == "full":
        until = st.get("updates_until")
        if isinstance(until, (int, float)):
            return ui_text(lang, "lic_state_full", date=format_license_date(until, lang))
        return ui_text(lang, "lic_state_full_unlimited")
    if state == "paid":
        return ui_text(lang, "lic_state_paid")
    if state == "paid_unverified":
        return ui_text(lang, "lic_state_paid_unverified")
    if state == "trial_expired":
        return ui_text(lang, "lic_state_trial_expired")
    if state == "invalid":
        return ui_text(lang, "lic_state_invalid")
    return ui_text(lang, "lic_state_none")


LICENSE_ERROR_KEYS = {
    "empty": "lic_err_empty",
    "format": "lic_err_invalid_format",
    "invalid_signature": "lic_err_invalid_signature",
    "wrong_machine": "lic_err_wrong_machine",
    "not_active": "lic_err_not_active",
    "already_activated": "lic_err_already_activated",
    "network": "lic_err_network",
}


def license_error_text(lang: str, code: str) -> str:
    return ui_text(lang, LICENSE_ERROR_KEYS.get(code or "", "lic_err_generic"))


def _license_mailto(subject: str, body: str) -> str:
    return (
        f"mailto:{LICENSE_EMAIL}?subject={urllib.parse.quote(subject)}"
        f"&body={urllib.parse.quote(body)}"
    )


def build_trial_mailto(hwid: str, lang: str, version: str = APP_VERSION) -> str:
    """Lien mailto pre-rempli pour demander une cle d'essai 14 jours."""
    machine = str(hwid or "").strip() or "(non disponible)"
    if normalize_lang(lang) == "en":
        subject = "14-day trial request — MarketSuperBot"
        body = (
            "Hello,\n\n"
            "I would like a 14-day trial key for MarketSuperBot (live MT5 mode).\n\n"
            f"Machine ID (HWID): {machine}\n"
            f"Version: {version}\n"
            "Language: EN\n\n"
            "Name:\n"
            "MT5 account (broker, account type):\n\n"
            "Thank you!"
        )
    else:
        subject = "Demande d'essai 14 jours — MarketSuperBot"
        body = (
            "Bonjour,\n\n"
            "Je souhaite recevoir une clé d'essai de 14 jours pour MarketSuperBot (mode réel MT5).\n\n"
            f"Identifiant machine (HWID) : {machine}\n"
            f"Version : {version}\n"
            "Langue : FR\n\n"
            "Nom / prénom :\n"
            "Compte MT5 (broker, type de compte) :\n\n"
            "Merci !"
        )
    return _license_mailto(subject, body)


def build_buy_mailto(hwid: str, lang: str, version: str = APP_VERSION) -> str:
    """Lien mailto pre-rempli pour acheter la licence (59 EUR, achat unique)."""
    machine = str(hwid or "").strip() or "(non disponible)"
    if normalize_lang(lang) == "en":
        subject = f"MarketSuperBot license purchase — €{LICENSE_PRICE_EUR}"
        body = (
            "Hello,\n\n"
            f"I would like to buy the MarketSuperBot license (€{LICENSE_PRICE_EUR}, one-time payment, "
            "lifetime for the purchased major version, 12 months of updates included).\n\n"
            f"Machine ID (HWID): {machine}\n"
            f"Version: {version}\n"
            "Language: EN\n\n"
            "Please send me the payment link and my license key.\n\n"
            "Thank you!"
        )
    else:
        subject = f"Achat licence MarketSuperBot — {LICENSE_PRICE_EUR} €"
        body = (
            "Bonjour,\n\n"
            f"Je souhaite acheter la licence MarketSuperBot ({LICENSE_PRICE_EUR} €, achat unique, "
            "à vie pour la version majeure achetée, mises à jour incluses 12 mois).\n\n"
            f"Identifiant machine (HWID) : {machine}\n"
            f"Version : {version}\n"
            "Langue : FR\n\n"
            "Merci de m'envoyer le lien de paiement et ma clé de licence.\n\n"
            "Merci !"
        )
    return _license_mailto(subject, body)


def headless_real_blocked_message(lang: str, status: object) -> str:
    """Message affiche par --no-gui --mode real quand aucune licence valide n'est active."""
    st = status if isinstance(status, dict) else {}
    state = str(st.get("state") or "none")
    reason = str(st.get("reason") or "")
    if normalize_lang(lang) == "en":
        return (
            "LICENSE REQUIRED: live mode is locked on this PC "
            f"(state: {state}, reason: {reason}).\n"
            "Open the MarketSuperBot launcher to activate a 14-day trial key or a license (€59). "
            "Simulation remains free: --no-gui --mode simulation"
        )
    return (
        "LICENCE REQUISE : le mode réel est verrouillé sur ce poste "
        f"(état : {state}, raison : {reason}).\n"
        "Ouvrez le lanceur MarketSuperBot pour activer une clé d'essai 14 jours ou une licence (59 €). "
        "La simulation reste gratuite : --no-gui --mode simulation"
    )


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
        "MAX_POSITIONS_PER_SYMBOL=1",
        "MAX_TOTAL_LOTS=0.75",
        "MAX_MARGIN_USAGE_PCT=30.0",
        "MAX_SPREAD_POINTS=20",
        "MAX_SPREAD_POINTS_METALS=300",
        "MAX_SPREAD_POINTS_CRYPTO=650",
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
        "SIGNAL_ADX_MIN=20",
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
    os.environ["MSB_DATA_DIR"] = str(data_dir)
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
LAUNCHER_W, LAUNCHER_H = 420, 720     # tient dans la zone de travail (1366x728 : barre des taches comprise)
WIN_KEY = "#010203"                   # couleur-cle transparente : coins arrondis de la fenetre sans cadre
WIN_RADIUS = 18
TOPBAR_H = 44                         # barre superieure personnalisee (glisser / reduire / fermer)
ANIM_MS = 50
PAD = 16
RIGHT = LAUNCHER_W - PAD
STATUS_Y1, STATUS_Y2 = 48, 114
TILE_H = 84
TILE_Y1 = 122
TILE_Y2 = TILE_Y1 + TILE_H          # 206
ROW2_Y = TILE_Y2 + 8                 # 214
EQ_Y1, EQ_Y2 = 306, 596
EQ_HDR_Y = EQ_Y1 + 13                 # libelle "EQUITE ..."
EQ_AMT_Y = EQ_Y1 + 30                 # montant / devise / pourcentage
CH = (28.0, 354.0, 392.0, 554.0)      # carte equite : zone du graphique (x1, y1, x2, y2)
ACTION_Y1, ACTION_Y2 = 620, 664       # boutons de la vue "en marche"
CARD_Y1, CARD_Y2 = 608, 664           # cartes Simulation / Compte reel (vue accueil)
NOTE_Y1, NOTE_Y2 = 668, 692           # bandeau de mise a jour / note de bas de page
FOOTER_LINE_Y, FOOTER_TEXT_Y = 698, 708
COL1 = (16.0, 205.5)
COL2 = (214.5, 404.0)

# Palettes de la carte statut (bord, fond, barre/pulse, kicker, halo).
# "live" = compte reel MT5 connecte et bot en marche (vert, comme la simulation) ;
# "real" (ambre) = etat a surveiller : connexion en cours, MT5 non connecte, bot en pause.
_STATUS_STYLES = {
    "live": {"border": "#1D4A3F", "fill": "#0D1A17", "accent": "#34D399", "kicker": "#34D399", "ring": "#1F5A4C"},
    "real": {"border": "#5A4218", "fill": "#1A150E", "accent": "#FBBF24", "kicker": "#FBBF24", "ring": "#6B5120"},
    "sim": {"border": "#1D4A3F", "fill": "#0D1A17", "accent": "#34D399", "kicker": "#34D399", "ring": "#1F5A4C"},
    "idle": {"border": "#1A2230", "fill": "#10151D", "accent": "#5B6676", "kicker": "#8B98A9", "ring": "#2B3545"},
    "killed": {"border": "#5B2330", "fill": "#1A1013", "accent": "#F87171", "kicker": "#F87171", "ring": "#6B2A36"},
}
_TILE_COLORS = {"winrate": "#34D399", "sharpe": "#60A5FA", "dd": "#FBBF24", "pos": "#60A5FA"}

# Icones vectorielles 24x24 (memes traces que les maquettes du concept A).
_ICONS: dict[str, dict[str, list]] = {
    "open": {"strokes": [
        [(14, 4), (20, 4), (20, 10)],
        [(20, 4), (11, 13)],
        [(10, 4), (5, 4), (4, 5), (4, 19), (5, 20), (19, 20), (20, 19), (20, 14)],
    ]},
    "swap": {"strokes": [
        [(4, 8), (19, 8)],
        [(16, 5), (19, 8), (16, 11)],
        [(20, 16), (5, 16)],
        [(8, 13), (5, 16), (8, 19)],
    ]},
    "power": {"strokes": [[(12, 3), (12, 12)]], "arcs": [((4, 5, 20, 21), 135, 270)]},
    "pin": {"strokes": [
        [(12, 17), (12, 22)],
        [(8, 3), (16, 3), (14.5, 10), (17.5, 13), (17.5, 15), (6.5, 15), (6.5, 13), (9.5, 10), (8, 3)],
    ]},
    "play": {"fills": [[(7, 4), (20, 12), (7, 20)]]},
    "minimize": {"strokes": [[(6, 12), (18, 12)]]},
    "close": {"strokes": [[(6, 6), (18, 18)], [(18, 6), (6, 18)]]},
    "download": {"strokes": [
        [(12, 3), (12, 14)],
        [(7, 9), (12, 14), (17, 9)],
        [(4, 16), (4, 20), (20, 20), (20, 16)],
    ]},
    "candles": {
        "strokes": [[(7, 4), (7, 9)], [(7, 15), (7, 20)], [(17, 3), (17, 8)], [(17, 14), (17, 20)]],
        "fills": [[(5, 9), (9, 9), (9, 15), (5, 15)], [(15, 8), (19, 8), (19, 14), (15, 14)]],
    },
    "key": {
        "strokes": [[(12, 12), (20, 12)], [(17, 12), (17, 15.5)], [(20, 12), (20, 15.5)]],
        "arcs": [((4, 8, 12, 16), 0, 359)],
    },
}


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


def _enable_dpi_awareness() -> None:
    """Rend le rendu net sur les ecrans Windows mis a l'echelle (DPI) — a appeler avant tk.Tk()."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_SYSTEM_DPI_AWARE
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _get_work_area() -> tuple[int, int, int, int] | None:
    """Zone de travail de l'ecran principal (hors barre des taches) : (left, top, right, bottom)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _Rect(ctypes.Structure):
            _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                        ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

        rect = _Rect()
        spi_getworkarea = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(spi_getworkarea, 0, ctypes.byref(rect), 0):
            if rect.right > rect.left and rect.bottom > rect.top:
                return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    except Exception:
        pass
    return None


def compute_window_position(screen_w: int, screen_h: int, win_w: int, win_h: int,
                            work_area: tuple[int, int, int, int] | None = None) -> tuple[int, int]:
    """Position (x, y) de la fenetre : centree dans la zone de travail, jamais sous la barre des taches."""
    left, top, right, bottom = work_area if work_area else (0, 0, int(screen_w), int(screen_h))
    avail_w = max(1, int(right) - int(left))
    avail_h = max(1, int(bottom) - int(top))
    px = int(left) + max(0, (avail_w - int(win_w)) // 2)
    py = int(top) + max(0, (avail_h - int(win_h)) // 2)
    return px, py


def _apply_frameless_style(root, state: dict[str, object]) -> None:
    """Fenetre sans cadre : la rend visible dans la barre des taches (WS_EX_APPWINDOW) et retient son handle."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        root.update_idletasks()
        hwnd = int(root.winfo_id())
        user32 = ctypes.windll.user32
        parent = int(user32.GetParent(hwnd) or 0)
        if parent:
            hwnd = parent
        gwl_exstyle, ws_ex_appwindow, ws_ex_toolwindow = -20, 0x00040000, 0x00000080
        style = int(user32.GetWindowLongW(hwnd, gwl_exstyle))
        new_style = (style & ~ws_ex_toolwindow) | ws_ex_appwindow
        if new_style != style:
            user32.SetWindowLongW(hwnd, gwl_exstyle, new_style)
        # Reaffiche sans cadre : la barre des taches prend en compte le style applique.
        root.withdraw()
        root.update_idletasks()
        root.deiconify()
        root.update_idletasks()
        state["_hwnd"] = hwnd
    except Exception:
        pass


def _minimize_window(root, state: dict[str, object]) -> None:
    """Reduit la fenetre sans cadre dans la barre des taches (Win32 ShowWindow SW_MINIMIZE)."""
    hwnd = state.get("_hwnd")
    if sys.platform == "win32" and hwnd:
        try:
            import ctypes

            ctypes.windll.user32.ShowWindow(int(hwnd), 6)  # SW_MINIMIZE
            return
        except Exception:
            pass
    try:
        root.iconify()
    except Exception:
        pass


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
        "sub": THEME["mut"],
        "sub_hover": "#C7D2DE",
        "accent": THEME["acc"],
        "accent_hover": THEME["acc"],
        "icon_bg": THEME["panel"],
        "icon_line": THEME["line_strong"],
        "chevron": THEME["dim"],
        "chevron_hover": THEME["acc"],
    }
    style.update(overrides)
    return style


def _font(family: str, px: int, weight: str | None = None) -> tuple:
    """Police Tk en pixels (taille negative = pixels, independante du DPI)."""
    base: tuple = (family, -abs(int(px)))
    return base + (weight,) if weight else base


def _measure_text(font: tuple, text: str) -> float:
    """Largeur du texte pour une police Tk (heuristique de repli hors Tk)."""
    try:
        from tkinter import font as tkfont

        weight = font[2] if len(font) > 2 else "normal"
        return float(tkfont.Font(family=font[0], size=font[1], weight=weight).measure(str(text)))
    except Exception:
        size = abs(int(font[1])) if len(font) > 1 else 10
        return len(str(text)) * size * 0.62


def _fit_text(font: tuple, text: str, max_width: float) -> str:
    """Tronque un texte avec « … » s'il depasse max_width."""
    text = str(text)
    if _measure_text(font, text) <= max_width or len(text) <= 1:
        return text
    cut = text
    while len(cut) > 1 and _measure_text(font, cut + "…") > max_width:
        cut = cut[:-1]
    return cut.rstrip() + "…"


def format_number(value, decimals: int = 2) -> str:
    """Format francais : virgule decimale, espace fine insecable pour les milliers (« 1 048,92 »)."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(num):
        return "—"
    sign = "−" if num < 0 else ""
    s = f"{abs(num):,.{max(0, int(decimals))}f}"
    return sign + s.replace(",", "\u202f").replace(".", ",")


def _status_colors(key: str) -> dict[str, str]:
    return _STATUS_STYLES.get(str(key), _STATUS_STYLES["idle"])


def _status_palette(mode: str, phase: str, data: dict | None) -> str:
    """Palette de la carte statut (voir _STATUS_STYLES).

    - idle : aucun mode lance ;
    - sim (vert) : simulation en ligne ;
    - live (vert) : compte reel MT5 connecte et bot en marche ;
    - real (ambre) : etat a surveiller (connexion en cours, MT5 non connecte, pause, attente) ;
    - killed (rouge) : kill-switch actif ou demarrage expire.
    """
    if mode not in ("simulation", "real"):
        return "idle"
    base = "sim" if mode == "simulation" else "real"
    if str(phase or "") == "timeout":
        return "killed"
    if not isinstance(data, dict) or str(phase or "") == "starting":
        return base
    if data.get("kill_switch"):
        return "killed"
    bot_state = str(data.get("bot_state") or "").upper()
    if bot_state == "RUNNING":
        if base == "sim":
            return "sim"
        return "live" if data.get("mt5_connected") else "real"
    return "real"


def _draw_icon(canvas, name: str, cx: float, cy: float, size: float, color: str, tags, width: float = 1.8) -> list[int]:
    """Dessine une icone vectorielle _ICONS centree sur (cx, cy) ; retourne les ids Tk crees."""
    spec = _ICONS.get(str(name))
    items: list[int] = []
    if not spec:
        return items
    scale = float(size) / 24.0

    def pt(x: float, y: float) -> tuple[float, float]:
        return (cx + (float(x) - 12.0) * scale, cy + (float(y) - 12.0) * scale)

    for stroke in spec.get("strokes", []):
        coords: list[float] = []
        for x, y in stroke:
            px_, py_ = pt(x, y)
            coords += [px_, py_]
        items.append(canvas.create_line(*coords, fill=color, width=width, capstyle="round", joinstyle="round", tags=tags))
    for fill_pts in spec.get("fills", []):
        coords = []
        for x, y in fill_pts:
            px_, py_ = pt(x, y)
            coords += [px_, py_]
        items.append(canvas.create_polygon(*coords, fill=color, outline="", tags=tags))
    for bbox, start, extent in spec.get("arcs", []):
        bx1, by1 = pt(bbox[0], bbox[1])
        bx2, by2 = pt(bbox[2], bbox[3])
        items.append(canvas.create_arc(bx1, by1, bx2, by2, start=start, extent=extent, style="arc", outline=color, width=width, tags=tags))
    return items


def _fetch_kpi(port: int, token: str, timeout: float = 2.0) -> dict | None:
    """GET http://127.0.0.1:<port>/api/kpi (Bearer). Retourne le dict JSON ou None. Ne leve jamais."""
    if not token:
        return None
    request = urllib.request.Request(
        f"http://127.0.0.1:{int(port)}/api/kpi",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _read_api_token(data_dir: Path) -> str | None:
    """Lit API_ACCESS_TOKEN dans data_dir/.env (jamais journalise, jamais affiche)."""
    try:
        text = (Path(data_dir) / ENV_FILE_NAME).read_text(encoding="utf-8")
    except OSError:
        return None
    token = _read_env_value(text, "API_ACCESS_TOKEN")
    return token if valid_token(token) else None


# --------------------------------------------------------------------------- verification de mise a jour
def parse_version(text: object) -> tuple[int, ...] | None:
    """« v1.4.0 » -> (1, 4, 0). None si la chaine n'est pas une version lisible."""
    if not isinstance(text, str):
        return None
    raw = text.strip().lstrip("vV").split("+", 1)[0].split("-", 1)[0].strip()
    if not raw:
        return None
    parts: list[int] = []
    for chunk in raw.split("."):
        digits = ""
        for ch in chunk.strip():
            if not ch.isdigit():
                break
            digits += ch
        if not digits:
            return None
        parts.append(int(digits))
    return tuple(parts)


def is_newer_version(latest: object, current: object) -> bool:
    """True si `latest` est strictement plus recente que `current` (comparaison numerique par composante)."""
    new = parse_version(latest)
    cur = parse_version(current)
    if new is None or cur is None:
        return False
    width = max(len(new), len(cur))
    return new + (0,) * (width - len(new)) > cur + (0,) * (width - len(cur))


def _update_download_url() -> str:
    return f"{UPDATE_RELEASES_PAGE}/download/{UPDATE_ASSET_NAME}"


def _fetch_latest_release(timeout: float = UPDATE_CHECK_TIMEOUT_S) -> dict | None:
    """Derniere release publique GitHub -> {version, tag, download_url, release_url} ou None.

    Lecture seule, ne leve jamais. Source principale : API GitHub (JSON) ; si l'API
    echoue (quota, 403...), repli sur la redirection de .../releases/latest (HEAD, sans API).
    """
    headers = {"User-Agent": f"{APP_NAME}/{APP_VERSION}", "Accept": "application/vnd.github+json"}
    version = ""
    release_url = ""
    download_url = ""
    payload = None
    try:
        request = urllib.request.Request(UPDATE_API_URL, headers=headers, method="GET")
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError:
        payload = None  # quota / erreur HTTP : on tente le repli sans API
    except Exception:
        return None
    if isinstance(payload, dict):
        tag = str(payload.get("tag_name") or "").strip()
        candidate = tag[1:] if tag[:1] in ("v", "V") else tag
        if parse_version(candidate) is not None:
            version = candidate
        release_url = str(payload.get("html_url") or "")
        assets = payload.get("assets")
        if isinstance(assets, list):
            for asset in assets:
                if isinstance(asset, dict) and str(asset.get("name") or "").lower() == UPDATE_ASSET_NAME.lower():
                    download_url = str(asset.get("browser_download_url") or "")
                    break
    if not version:
        try:
            request = urllib.request.Request(UPDATE_RELEASES_PAGE, headers=headers, method="HEAD")
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                final_url = str(resp.geturl() or "")
        except Exception:
            return None
        marker = "/releases/tag/"
        if marker in final_url:
            tag = final_url.split(marker, 1)[1].split("?", 1)[0].split("#", 1)[0].strip("/")
            candidate = tag[1:] if tag[:1] in ("v", "V") else tag
            if parse_version(candidate) is not None:
                version = candidate
                release_url = release_url or final_url
    if not version:
        return None
    return {
        "version": version,
        "tag": f"v{version}",
        "download_url": download_url or _update_download_url(),
        "release_url": release_url or UPDATE_RELEASES_PAGE,
    }


def check_for_update(current: str = APP_VERSION, timeout: float = UPDATE_CHECK_TIMEOUT_S) -> dict | None:
    """Infos de mise a jour si une release plus recente que `current` est publiee, sinon None. Ne leve jamais."""
    try:
        latest = _fetch_latest_release(timeout=timeout)
    except Exception:
        return None
    if not isinstance(latest, dict):
        return None
    version = str(latest.get("version") or "")
    if not is_newer_version(version, current):
        return None
    return {
        "version": version,
        "tag": str(latest.get("tag") or f"v{version}"),
        "download_url": str(latest.get("download_url") or _update_download_url()),
        "release_url": str(latest.get("release_url") or UPDATE_RELEASES_PAGE),
    }


def update_check_disabled(args: object | None = None) -> bool:
    """True si la verification de mise a jour est desactivee (--no-update-check ou MSB_NO_UPDATE_CHECK)."""
    if bool(getattr(args, "no_update_check", False)):
        return True
    return str(os.environ.get(UPDATE_DISABLE_ENV, "")).strip().lower() in ("1", "true", "yes", "on")


class _CanvasButton:
    """Bouton moderne dessine sur un Canvas Tk (coins arrondis, survol anime, icone vectorielle)."""

    def __init__(self, canvas, box, command, style, *, radius: float = 12, content: dict | None = None):
        self.canvas = canvas
        self.x1, self.y1, self.x2, self.y2 = (float(v) for v in box)
        self.command = command
        self.style = style
        self.radius = radius
        self.content = content or {}
        self.kind = str(self.content.get("kind", "text"))
        self.level = 0.0
        self.target = 0.0
        self.pressed = False
        self.enabled = True
        self._tag = f"btn{id(self)}"
        self._tip_tag = f"tip{id(self)}"
        self._tip_visible = False
        self.items: dict[str, int] = {}
        self._icon_items: list[int] = []
        self._icon_box_bounds: tuple[float, float, float, float] | None = None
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
        if self.kind == "mode":
            self._build_mode(tags)
        elif self.kind == "primary":
            self._build_primary(tags)
        elif self.kind == "icon":
            self._build_icon(tags)
        else:
            self.items["text"] = c.create_text(
                (self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0,
                text=str(self.content.get("text", "")), fill=self.style["text"],
                font=self.content.get("font", ("Segoe UI", 10, "bold")), tags=tags,
            )

    def _build_icon(self, tags: tuple[str, ...]) -> None:
        size = float(self.content.get("size", 14))
        cx, cy = (self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0
        self._icon_items = _draw_icon(
            self.canvas, str(self.content.get("icon", "pin")), cx, cy, size, self.style["text"], tags, width=1.7,
        )

    def _build_primary(self, tags: tuple[str, ...]) -> None:
        c = self.canvas
        size = float(self.content.get("size", 14))
        text = str(self.content.get("text", ""))
        font = self.content.get("font", ("Segoe UI", 10, "bold"))
        cx, cy = (self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0
        icon_name = str(self.content.get("icon", ""))
        label_w = _measure_text(font, text)
        gap = 9.0
        total = (size + gap if icon_name else 0.0) + label_w
        left = cx - total / 2.0
        if icon_name:
            icx = left + size / 2.0
            self._icon_items = _draw_icon(c, icon_name, icx, cy, size, self.style["text"], tags, width=1.9)
            left += size + gap
        self.items["text"] = c.create_text(
            left, cy, text=text, anchor="w", fill=self.style["text"], font=font, tags=tags,
        )

    def _build_mode(self, tags: tuple[str, ...]) -> None:
        c = self.canvas
        style = self.style
        x1, y1, x2, y2 = self.x1, self.y1, self.x2, self.y2
        cy = (y1 + y2) / 2.0
        bx1, by1, bx2, by2 = x1 + 10.0, cy - 15.0, x1 + 40.0, cy + 15.0
        self._icon_box_bounds = (bx1, by1, bx2, by2)
        self.items["icon_box"] = c.create_polygon(
            rounded_rect_points(bx1, by1, bx2, by2, 9),
            fill=style["icon_bg"], outline=style["icon_line"], width=1, tags=tags,
        )
        self._icon_items = _draw_icon(
            c, str(self.content.get("icon", "play")), (bx1 + bx2) / 2.0, cy,
            float(self.content.get("size", 14)), style["accent"], tags, width=1.8,
        )
        tx = x1 + 49.0
        self.items["title"] = c.create_text(
            tx, cy - 9, text=str(self.content.get("title", "")), anchor="w",
            fill=style["title"], font=self.content.get("font", ("Segoe UI", -12, "bold")), tags=tags,
        )
        self.items["sub"] = c.create_text(
            tx, cy + 8, text=str(self.content.get("sub", "")), anchor="w",
            fill=style.get("sub", THEME["mut"]), font=self.content.get("sub_font", ("Segoe UI", -9)), tags=tags,
        )
        chip = str(self.content.get("chip", ""))
        if chip:
            chip_font = ("Segoe UI", -8, "bold")
            cw = _measure_text(chip_font, chip) + 16.0
            cx2 = x2 - 9.0
            cx1 = cx2 - cw
            self.items["chip_box"] = c.create_polygon(
                rounded_rect_points(cx1, y1 - 8, cx2, y1 + 8, 8),
                fill=str(self.content.get("chip_fill", "#0C2B22")),
                outline=str(self.content.get("chip_line", "#1D6B55")), width=1, tags=tags,
            )
            self.items["chip_text"] = c.create_text(
                (cx1 + cx2) / 2.0, y1, text=chip,
                fill=str(self.content.get("chip_text", "#34D399")), font=chip_font, tags=tags,
            )

    # -- infobulle ----------------------------------------------------------
    def _show_tip(self) -> None:
        tip = str(self.content.get("tip", ""))
        if not tip or self._tip_visible:
            return
        c = self.canvas
        font = ("Segoe UI", -9)
        w = _measure_text(font, tip) + 16.0
        h = 24.0
        cx = (self.x1 + self.x2) / 2.0
        if self.content.get("tip_below"):
            y1 = self.y2 + 6.0
            y2 = y1 + h
        else:
            y2 = self.y1 - 8.0
            y1 = y2 - h
        x1 = max(6.0, min(cx - w / 2.0, LAUNCHER_W - 6.0 - w))
        x2 = x1 + w
        try:
            c.create_polygon(
                rounded_rect_points(x1, y1, x2, y2, 7), fill="#1B2433", outline="#2B3648", width=1,
                tags=("ui", self._tip_tag),
            )
            c.create_text(
                (x1 + x2) / 2.0, (y1 + y2) / 2.0, text=tip, fill="#E6EDF3", font=font,
                tags=("ui", self._tip_tag),
            )
            c.tag_raise(self._tip_tag)
            self._tip_visible = True
        except Exception:
            self._tip_visible = False

    def _hide_tip(self) -> None:
        if not self._tip_visible:
            return
        self._tip_visible = False
        try:
            self.canvas.delete(self._tip_tag)
        except Exception:
            pass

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
        self._show_tip()

    def _on_leave(self, _event=None) -> None:
        self.target = 0.0
        self.pressed = False
        self._hide_tip()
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
    def _recolor_icon(self, color: str) -> None:
        c = self.canvas
        for item in self._icon_items:
            try:
                if c.type(item) == "arc":
                    c.itemconfigure(item, outline=color)
                else:
                    c.itemconfigure(item, fill=color)
            except Exception:
                pass

    def apply(self) -> None:
        c = self.canvas
        style = self.style
        lvl = self.level
        if self.pressed:
            body_fill, body_outline = style["press"], style["outline_hover"]
        else:
            body_fill = blend_color(style["fill"], style["hover"], lvl)
            body_outline = blend_color(style["outline"], style["outline_hover"], lvl)
        c.itemconfigure(self.items["body"], fill=body_fill, outline=body_outline, width=2 if self.pressed else 1)
        text_color = blend_color(style["text"], style["text_hover"], lvl)
        if self._icon_items:
            self._recolor_icon(text_color)
        if "text" in self.items:
            c.itemconfigure(self.items["text"], fill=text_color)
            return
        if "icon_box" in self.items and self._icon_box_bounds is not None:
            c.itemconfigure(
                self.items["icon_box"],
                fill=blend_color(style["icon_bg"], text_color, 0.10 * lvl),
                outline=blend_color(style["icon_line"], text_color, lvl),
            )
        if "title" in self.items:
            c.itemconfigure(self.items["title"], fill=blend_color(style["title"], style["title_hover"], lvl))
        if "sub" in self.items:
            c.itemconfigure(
                self.items["sub"],
                fill=blend_color(style.get("sub", THEME["mut"]), style.get("sub_hover", "#C7D2DE"), lvl),
            )

    def set_style(self, style: dict[str, str]) -> None:
        self.style = style
        self.apply()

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
        self._hide_tip()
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
    # le widget KPI (concept A, 420x720) demande toujours Simulation ou Compte reel MT5.
    state: dict[str, object] = {
        "mode": None,
        "server": None, "port": None,
        "running_mode": None,
        "lang": resolve_ui_language(getattr(args, "lang", None), data_dir),
        "gen": 0,
        "session": 0,
        "browser_opened": False,
        "pinned": False,
        "_images": {},
        "_buttons": [],
        "_ui": None,
        "_closed": False,
        "_tick_id": None,
        "_kpi": None,
        "_kpi_ts": None,
        "_kpi_seen_ts": None,
        "_kpi_box": None,
        "_kpi_stop": None,
        "_anim": None,
        "_phase": "idle",
        "_started_at": None,
        "_pin_btn": None,
        "update": None,            # infos de mise a jour a proposer (dict) ou None
        "_update_box": None,       # dernier resultat du worker de verification
        "_update_seen": None,      # derniere boite "update" deja appliquee
        "_update_checking": False,  # une verification est en cours (thread)
        "_update_checked_at": None,  # horodatage de la derniere verification
        "_update_disabled": update_check_disabled(args),
        "license": None,          # dernier etat de licence local (dict license_status)
    }
    stop_event = threading.Event()
    MONO = "Consolas"

    _enable_dpi_awareness()
    root = tk.Tk()
    root.title(f"{APP_NAME} {APP_VERSION}")
    root.overrideredirect(True)  # fenetre sans cadre : barre superieure personnalisee + coins arrondis
    root.configure(bg=WIN_KEY)
    root.resizable(False, False)
    try:
        root.wm_attributes("-transparentcolor", WIN_KEY)
    except Exception:
        pass
    try:
        root.update_idletasks()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        px, py = compute_window_position(sw, sh, LAUNCHER_W, LAUNCHER_H, _get_work_area())
        root.geometry(f"{LAUNCHER_W}x{LAUNCHER_H}+{px}+{py}")
    except tk.TclError:
        root.geometry(f"{LAUNCHER_W}x{LAUNCHER_H}")
    _apply_window_icon(root, state)
    _apply_frameless_style(root, state)

    canvas = tk.Canvas(root, width=LAUNCHER_W, height=LAUNCHER_H, bg=WIN_KEY, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)

    drag_state = {"active": False, "dx": 0, "dy": 0}

    def over_button(x: float, y: float) -> bool:
        for button in state.get("_buttons") or []:
            if button.x1 <= x <= button.x2 and button.y1 <= y <= button.y2:
                return True
        return False

    def on_drag_start(event) -> None:
        # Deplacement de la fenetre sans cadre : uniquement par la barre superieure, hors boutons.
        if float(event.y) > TOPBAR_H or over_button(float(event.x), float(event.y)):
            return
        drag_state["active"] = True
        drag_state["dx"] = int(event.x_root) - int(root.winfo_x())
        drag_state["dy"] = int(event.y_root) - int(root.winfo_y())

    def on_drag_move(event) -> None:
        if not drag_state["active"]:
            return
        try:
            nx = int(event.x_root) - int(drag_state["dx"])
            ny = int(event.y_root) - int(drag_state["dy"])
            root.geometry(f"+{nx}+{ny}")
        except tk.TclError:
            pass

    def on_drag_end(_event=None) -> None:
        drag_state["active"] = False

    canvas.bind("<Button-1>", on_drag_start)
    canvas.bind("<B1-Motion>", on_drag_move)
    canvas.bind("<ButtonRelease-1>", on_drag_end)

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

    # -- session / KPI worker ------------------------------------------------
    def stop_server():
        server = state.get("server")
        if isinstance(server, BotServer):
            server.stop()
        state["server"] = None
        state["session"] = int(state.get("session", 0)) + 1
        ev = state.get("_kpi_stop")
        if isinstance(ev, threading.Event):
            ev.set()
        state["_kpi_stop"] = None
        state["_kpi_box"] = None
        state["_kpi"] = None
        state["_kpi_ts"] = None
        state["_kpi_seen_ts"] = None
        stop_event.clear()

    def start_kpi_worker(session: int, port: int, token: str) -> None:
        ev = threading.Event()
        state["_kpi_stop"] = ev

        def loop() -> None:
            while not ev.is_set() and state.get("session") == session:
                payload = _fetch_kpi(port, token)
                state["_kpi_box"] = {"session": session, "data": payload, "ts": time.time()}
                ev.wait(KPI_POLL_S)

        threading.Thread(target=loop, name="msb-kpi", daemon=True).start()

    def toggle_pin() -> None:
        pinned = not bool(state.get("pinned"))
        state["pinned"] = pinned
        try:
            root.attributes("-topmost", pinned)
        except Exception:
            pass
        btn = state.get("_pin_btn")
        if isinstance(btn, _CanvasButton):
            if pinned:
                btn.set_style(_button_style(
                    fill="#14243F", hover="#1B3154", press=THEME["panel"], outline=THEME["acc"],
                    outline_hover="#60A5FA", text="#93C5FD", text_hover="#FFFFFF",
                ))
            else:
                btn.set_style(_button_style(
                    fill=THEME["panel"], hover="#141B26", press=THEME["panel"], outline=THEME["line"],
                    outline_hover=THEME["line_strong"], text=THEME["mut"], text_hover="#FFFFFF",
                ))

    def minimize_window() -> None:
        _minimize_window(root, state)

    # -- verification de mise a jour (non bloquante) ---------------------------
    def pending_update() -> dict | None:
        info = state.get("update")
        if isinstance(info, dict) and is_newer_version(str(info.get("version") or ""), APP_VERSION):
            return info
        return None

    def open_update(info: dict) -> None:
        url = str(info.get("download_url") or info.get("release_url") or UPDATE_RELEASES_PAGE)
        try:
            webbrowser.open(url)
        except Exception:
            pass
        log.info("Page de telechargement de la mise a jour v%s ouverte dans le navigateur", info.get("version"))

    def draw_update_banner(info: dict) -> None:
        """Bandeau cliquable en bas du widget : ouvre la page de telechargement (aucune installation automatique)."""
        version = str(info.get("version") or "")
        add_button((16.0, NOTE_Y1, 404.0, NOTE_Y2), lambda: open_update(info), _button_style(
            fill="#12294D", hover="#173766", press="#0D1F3A", outline="#2E5FA8", outline_hover="#60A5FA",
            text="#BFDBFE", text_hover="#FFFFFF",
        ), radius=11, content={
            "kind": "primary", "icon": "download", "size": 12,
            "text": t("update_available", version=version),
            "font": _font("Segoe UI", 10, "bold"), "tip": t("update_tip"),
        })

    def start_update_check(*, force: bool = False) -> None:
        if state.get("_closed") or state.get("_update_disabled"):
            return
        if state.get("update") is not None or state.get("_update_checking"):
            return
        now = time.time()
        last = state.get("_update_checked_at")
        if not force and isinstance(last, (int, float)) and now - float(last) < UPDATE_RECHECK_S:
            return
        state["_update_checking"] = True
        state["_update_checked_at"] = now

        def worker() -> None:
            info = check_for_update(APP_VERSION)
            state["_update_box"] = {"info": info, "ts": time.time()}
            state["_update_checking"] = False
            if info:
                log.info("Mise a jour disponible : v%s (version locale v%s)", info.get("version"), APP_VERSION)

        try:
            threading.Thread(target=worker, name="msb-update", daemon=True).start()
        except Exception:  # pragma: no cover - environnement sans threads
            state["_update_checking"] = False

    # -- en-tete / pied de page ---------------------------------------------
    def draw_header() -> None:
        # Barre superieure personnalisee (fenetre sans cadre) : logo, titre, langue, epingle, reduire / fermer.
        logo = load_image("logo-64.png")
        if logo is not None:
            try:
                small = logo.subsample(2, 2)
                state["_logo_small"] = small
                canvas.create_image(14, 6, anchor="nw", image=small, tags=("ui",))
            except Exception:
                pass
        canvas.create_text(52, 6, text=APP_NAME.upper(), anchor="nw", fill=THEME["txt"],
                           font=_font("Segoe UI", 13, "bold"), tags=("ui",))
        canvas.create_text(52, 24, text=t("hdr_sub"), anchor="nw", fill=THEME["mut"],
                           font=_font("Segoe UI", 9), tags=("ui",))
        # selecteur de langue segmente FR / EN (boite 234..298)
        lx1, lx2, ly1, ly2 = 234.0, 298.0, 10.0, 34.0
        canvas.create_polygon(rounded_rect_points(lx1, ly1, lx2, ly2, 8),
                              fill=THEME["panel"], outline=THEME["line"], width=1, tags=("ui",))
        for i, code in enumerate(SUPPORTED_LANGS):
            active = state["lang"] == code
            bx1 = 236.0 + i * 31.0
            if active:
                palette = {
                    "fill": THEME["acc"], "hover": "#4A8DF8", "press": "#2563EB",
                    "outline": THEME["acc"], "outline_hover": "#60A5FA",
                    "text": "#FFFFFF", "text_hover": "#FFFFFF",
                }
            else:
                palette = {
                    "fill": THEME["panel"], "hover": "#141B26", "press": THEME["panel"],
                    "outline": THEME["panel"], "outline_hover": "#263243",
                    "text": THEME["mut"], "text_hover": THEME["txt"],
                }
            add_button(
                (bx1, 12.0, bx1 + 29.0, 32.0), lambda c=code: choose_language(c), _button_style(**palette),
                radius=5, content={"text": code.upper(), "font": (MONO, -10, "bold")},
            )
        # bouton epingle (28x24 a 304..332)
        pinned = bool(state.get("pinned"))
        pin_palette = {
            "fill": "#14243F" if pinned else THEME["panel"],
            "hover": "#1B3154" if pinned else "#141B26",
            "press": THEME["panel"],
            "outline": THEME["acc"] if pinned else THEME["line"],
            "outline_hover": "#60A5FA" if pinned else THEME["line_strong"],
            "text": "#93C5FD" if pinned else THEME["mut"],
            "text_hover": "#FFFFFF",
        }
        state["_pin_btn"] = add_button(
            (304.0, 10.0, 332.0, 34.0), toggle_pin, _button_style(**pin_palette), radius=8,
            content={"kind": "icon", "icon": "pin", "size": 13, "tip": t("pin_tip"), "tip_below": True},
        )
        # controles de fenetre compacts : reduire / fermer (remplacent la barre de titre Windows)
        ctrl_palette = {
            "fill": THEME["panel"], "hover": "#141B26", "press": "#0B1017",
            "outline": THEME["line"], "outline_hover": THEME["line_strong"],
            "text": THEME["mut"], "text_hover": THEME["txt"],
        }
        add_button((340.0, 10.0, 370.0, 34.0), minimize_window, _button_style(**ctrl_palette), radius=8,
                   content={"kind": "icon", "icon": "minimize", "size": 12, "tip": t("btn_minimize"),
                            "tip_below": True})
        close_palette = {
            "fill": THEME["panel"], "hover": "#3A1518", "press": "#1A0D0F",
            "outline": THEME["line"], "outline_hover": THEME["bad"],
            "text": THEME["mut"], "text_hover": "#FCA5A5",
        }
        add_button((374.0, 10.0, 404.0, 34.0), on_close, _button_style(**close_palette), radius=8,
                   content={"kind": "icon", "icon": "close", "size": 13, "tip": t("btn_close_window"),
                            "tip_below": True})

    def draw_footer() -> None:
        canvas.create_line(PAD, FOOTER_LINE_Y, RIGHT, FOOTER_LINE_Y, fill=THEME["line"], tags=("ui",))
        canvas.create_text(PAD, FOOTER_TEXT_Y, text=t("footer_local"), anchor="w", fill=THEME["mut"],
                           font=_font("Segoe UI", 9), tags=("ui",))
        canvas.create_text(RIGHT, FOOTER_TEXT_Y, text=f"{APP_NAME} v{APP_VERSION}", anchor="e", fill=THEME["mut"],
                           font=(MONO, -9), tags=("ui",))

    # -- cartes (statut, tuiles, equite) ------------------------------------
    def draw_status_card(ui: dict) -> None:
        x1, y1, x2, y2 = float(PAD), float(STATUS_Y1), float(RIGHT), float(STATUS_Y2)
        body = canvas.create_polygon(rounded_rect_points(x1, y1, x2, y2, 13), fill=THEME["card"],
                                     outline=THEME["line"], width=1, tags=("ui",))
        strip = canvas.create_polygon(rounded_rect_points(x1 + 2, y1 + 11, x1 + 5, y2 - 11, 1.5),
                                      fill=THEME["line_strong"], outline="", tags=("ui",))
        ring = canvas.create_oval(x1 + 14, y1 + 26, x1 + 30, y1 + 42, outline=THEME["line_strong"],
                                  width=2.5, tags=("ui",))
        dot = canvas.create_oval(x1 + 17, y1 + 29, x1 + 27, y1 + 39, fill=THEME["dim"], outline="", tags=("ui",))
        kicker = canvas.create_text(52, y1 + 12, text="", anchor="w", fill=THEME["mut"],
                                    font=_font("Segoe UI", 9, "bold"), tags=("ui",))
        value = canvas.create_text(52, y1 + 27, text="", anchor="w", fill=THEME["txt"],
                                   font=_font("Segoe UI", 14, "bold"), tags=("ui",))
        sub = canvas.create_text(52, y1 + 47, text="", anchor="w", fill=THEME["mut"],
                                 font=_font("Segoe UI", 10), tags=("ui",))
        clock = canvas.create_text(x2 - 12, y1 + 10, text="", anchor="ne", fill=THEME["mut"],
                                   font=(MONO, -10), tags=("ui",))
        age = canvas.create_text(x2 - 12, y1 + 27, text=t("kpi_ago_wait"), anchor="ne", fill=THEME["mut"],
                                 font=(MONO, -9), tags=("ui",))
        ui["status"] = {
            "body": body, "strip": strip, "ring": ring, "dot": dot, "kicker": kicker,
            "value": value, "sub": sub, "clock": clock, "age": age, "palette": None,
        }

    def draw_tiles(ui: dict) -> None:
        specs = (
            ("winrate", COL1, TILE_Y1, t("tile_winrate")),
            ("sharpe", COL2, TILE_Y1, t("tile_sharpe")),
            ("dd", COL1, ROW2_Y, t("tile_drawdown")),
            ("pos", COL2, ROW2_Y, t("tile_positions")),
        )
        tiles: dict[str, dict] = {}
        for key, (x1, x2), y1, label in specs:
            y2 = y1 + TILE_H
            canvas.create_polygon(rounded_rect_points(x1, y1, x2, y2, 12), fill="#101620",
                                  outline=THEME["line"], width=1, tags=("ui",))
            canvas.create_text(x1 + 11, y1 + 12, text=label, anchor="w", fill=THEME["mut"],
                               font=_font("Segoe UI", 9, "bold"), tags=("ui",))
            value = canvas.create_text(x1 + 11, y1 + 33, text=t("kpi_no_data"), anchor="w",
                                       fill=THEME["dim"], font=(MONO, -22, "bold"), tags=("ui",))
            sub_b = canvas.create_text(x1 + 11, y1 + 65, text="", anchor="w", fill=THEME["txt"],
                                       font=_font("Segoe UI", 10, "bold"), tags=("ui",))
            sub_r = canvas.create_text(x1 + 11, y1 + 65, text="", anchor="w", fill=THEME["mut"],
                                       font=_font("Segoe UI", 10), tags=("ui",))
            entry: dict = {"value": value, "sub_b": sub_b, "sub_r": sub_r,
                           "x1": float(x1), "x2": float(x2), "y1": float(y1), "y2": float(y2)}
            if key == "winrate":
                cy = y1 + 27.0
                cx = x2 - 27.0
                entry["ring_bg"] = canvas.create_oval(cx - 14, cy - 14, cx + 14, cy + 14, outline=THEME["line"],
                                                      width=3.5, tags=("ui",))
                entry["ring_fg"] = canvas.create_arc(cx - 14, cy - 14, cx + 14, cy + 14, start=90, extent=0,
                                                     style="arc", outline="#10B981", width=3.5,
                                                     tags=("ui",), state="hidden")
            elif key == "sharpe":
                entry["spark_fill"] = canvas.create_polygon(0, 0, 0, 0, 0, 0, fill="#12233F", outline="",
                                                            tags=("ui",), state="hidden")
                entry["spark"] = canvas.create_line(0, 0, 0, 0, fill=THEME["acc"], width=1.6,
                                                    tags=("ui",), state="hidden")
            else:
                bx1, bx2 = x2 - 74.0, x2 - 10.0
                by = y2 - 16.0
                canvas.create_polygon(rounded_rect_points(bx1, by, bx2, by + 4.0, 2), fill="#1A2230",
                                      outline="", tags=("ui",))
                entry["bar"] = canvas.create_polygon(rounded_rect_points(bx1, by, bx1 + 2.0, by + 4.0, 2),
                                                     fill=_TILE_COLORS[key], outline="", tags=("ui",), state="hidden")
            tiles[key] = entry
        ui["tiles"] = tiles

    def draw_equity_card(ui: dict) -> None:
        x1, y1, x2, y2 = float(PAD), float(EQ_Y1), float(RIGHT), float(EQ_Y2)
        canvas.create_polygon(rounded_rect_points(x1, y1, x2, y2, 13), fill="#0F141E",
                              outline=THEME["line"], width=1, tags=("ui",))
        canvas.create_text(28, EQ_HDR_Y, text=t("kpi_equity_label"), anchor="w", fill=THEME["mut"],
                           font=_font("Segoe UI", 9, "bold"), tags=("ui",))
        live = canvas.create_text(392, EQ_HDR_Y, text=t("kpi_live"), anchor="e", fill="#34D399",
                                  font=_font("Segoe UI", 9, "bold"), tags=("ui",))
        amount = canvas.create_text(28, EQ_AMT_Y, text=t("kpi_no_data"), anchor="w", fill=THEME["txt"],
                                    font=(MONO, -16, "bold"), tags=("ui",))
        currency = canvas.create_text(28, EQ_AMT_Y, text="", anchor="w", fill=THEME["mut"],
                                      font=(MONO, -10), tags=("ui",))
        pct = canvas.create_text(392, EQ_AMT_Y + 3, text="", anchor="e", fill=THEME["mut"],
                                 font=(MONO, -11, "bold"), tags=("ui",))
        cx1, cy1, cx2, cy2 = CH
        area = canvas.create_polygon(0, 0, 0, 0, 0, 0, fill="#12233F", outline="", tags=("ui",), state="hidden")
        line = canvas.create_line(0, 0, 0, 0, fill=THEME["acc"], width=2, tags=("ui",), state="hidden")
        halo = canvas.create_oval(0, 0, 0, 0, fill="#173459", outline="", tags=("ui",), state="hidden")
        dot = canvas.create_oval(0, 0, 0, 0, fill="#60A5FA", outline="", tags=("ui",), state="hidden")
        scan = canvas.create_rectangle(0, 0, 0, 0, fill="#60A5FA", outline="", stipple="gray12",
                                       tags=("ui",), state="hidden")
        ph_line = canvas.create_line(cx1, cy2 - 2, cx2, cy2 - 2, fill=THEME["line"], dash=(4, 5), tags=("ui",))
        ph_curve = canvas.create_line(cx1, cy1 + 100, cx1 + 110, cy1 + 82, cx1 + 210, cy1 + 104,
                                      cx1 + 300, cy1 + 74, cx1 + 364, cy1 + 90, fill=THEME["line_strong"],
                                      width=2, dash=(3, 4), tags=("ui",))
        ph_text = canvas.create_text((cx1 + cx2) / 2.0, (cy1 + cy2) / 2.0 + 50, text=t("kpi_empty_equity"),
                                     fill=THEME["mut"], font=_font("Segoe UI", 10),
                                     width=int(cx2 - cx1 - 80), justify="center", tags=("ui",))
        foot_l = canvas.create_text(28, y2 - 14, text="", anchor="w", fill=THEME["mut"],
                                    font=_font("Segoe UI", 9), tags=("ui",))
        foot_r = canvas.create_text(392, y2 - 14, text="", anchor="e", fill=THEME["mut"],
                                    font=(MONO, -9), tags=("ui",))
        ui["equity"] = {
            "live": live, "amount": amount, "currency": currency, "pct": pct,
            "area": area, "line": line, "halo": halo, "dot": dot, "scan": scan,
            "ph_line": ph_line, "ph_curve": ph_curve, "ph_text": ph_text,
            "foot_l": foot_l, "foot_r": foot_r, "has_curve": False,
        }

    # -- animations / application des KPI -----------------------------------
    def reset_anim() -> None:
        state["_anim"] = {
            "t": 0.0,
            "targets": {"winrate": None, "sharpe": None, "dd": None, "pos": None},
            "shown": {"winrate": None, "sharpe": None, "dd": None, "pos": None},
            "flash": {"winrate": 0.0, "sharpe": 0.0, "dd": 0.0, "pos": 0.0},
            "ring": 0.0,
            "ring_target": 0.0,
            "bar_dd": 0.0,
            "bar_pos": 0.0,
            "shown_dd": 0.0,
            "shown_pos": 0.0,
            "snap": True,
        }

    def set_tile_sub(tile: dict, bold: str, normal: str) -> None:
        x0 = float(tile["x1"]) + 11.0
        y0 = float(tile["y1"]) + 65.0
        canvas.itemconfigure(tile["sub_b"], text=bold)
        canvas.coords(tile["sub_b"], x0, y0)
        x = x0
        if bold:
            x += _measure_text(_font("Segoe UI", 10, "bold"), bold) + (3.0 if normal else 0.0)
        canvas.itemconfigure(tile["sub_r"], text=normal)
        canvas.coords(tile["sub_r"], x, y0)

    def draw_sparkline(tile: dict, series: list[float]) -> None:
        spark = tile.get("spark")
        spark_fill = tile.get("spark_fill")
        if spark is None:
            return
        x2 = float(tile["x2"])
        y2 = float(tile["y2"])
        bx1, bx2 = x2 - 80.0, x2 - 8.0
        by1, by2 = y2 - 35.0, y2 - 9.0
        if len(series) < 2:
            canvas.itemconfigure(spark, state="hidden")
            if spark_fill is not None:
                canvas.itemconfigure(spark_fill, state="hidden")
            return
        lo, hi = min(series), max(series)
        n = len(series)
        points: list[float] = []
        for i, value in enumerate(series):
            x = bx1 + (bx2 - bx1) * i / (n - 1)
            if hi > lo:
                y = by2 - ((value - lo) / (hi - lo)) * (by2 - by1)
            else:
                y = (by1 + by2) / 2.0
            points += [x, y]
        canvas.coords(spark, *points)
        canvas.itemconfigure(spark, state="normal")
        if spark_fill is not None:
            poly = [points[0], by2] + points + [points[-2], by2]
            canvas.coords(spark_fill, *poly)
            canvas.itemconfigure(spark_fill, state="normal")

    def draw_curve(eq: dict, curve: list) -> None:
        cx1, cy1, cx2, cy2 = CH
        clean: list[float] = []
        for item in curve or []:
            try:
                v = float(item)
            except (TypeError, ValueError):
                continue
            if math.isfinite(v):
                clean.append(v)
        if len(clean) < 2:
            eq["has_curve"] = False
            for name in ("area", "line", "halo", "dot", "scan"):
                canvas.itemconfigure(eq[name], state="hidden")
            for name in ("ph_line", "ph_curve", "ph_text"):
                canvas.itemconfigure(eq[name], state="normal")
            return
        eq["has_curve"] = True
        lo, hi = min(clean), max(clean)
        pad = (hi - lo) * 0.12 if hi > lo else max(abs(hi) * 0.001, 0.5)
        lo -= pad
        hi += pad
        span = hi - lo
        n = len(clean)
        pts: list[float] = []
        for i, value in enumerate(clean):
            x = cx1 + (cx2 - cx1) * i / (n - 1)
            y = cy2 - (value - lo) / span * (cy2 - cy1)
            pts += [x, y]
        area_pts = [pts[0], cy2] + pts + [pts[-2], cy2]
        canvas.coords(eq["area"], *area_pts)
        canvas.coords(eq["line"], *pts)
        lx, ly = pts[-2], pts[-1]
        canvas.coords(eq["halo"], lx - 5, ly - 5, lx + 5, ly + 5)
        canvas.coords(eq["dot"], lx - 2.6, ly - 2.6, lx + 2.6, ly + 2.6)
        for name in ("area", "line", "halo", "dot"):
            canvas.itemconfigure(eq[name], state="normal")
        for name in ("ph_line", "ph_curve", "ph_text"):
            canvas.itemconfigure(eq[name], state="hidden")

    def apply_kpi(data: dict, *, snap: bool = False, flash: bool = False) -> None:
        anim = state.get("_anim")
        ui = state.get("_ui")
        if not isinstance(anim, dict) or not isinstance(ui, dict):
            return
        tiles = ui.get("tiles") or {}
        eq = ui.get("equity")

        def as_number(key: str):
            try:
                val = float(data.get(key))
            except (TypeError, ValueError):
                return None
            return val if math.isfinite(val) else None

        winrate = as_number("winrate_pct") if data.get("winrate_available") else None
        sharpe = as_number("sharpe_30d") if data.get("sharpe_available") else None
        dd = as_number("max_drawdown_pct")
        pos_val = as_number("positions_open")
        new_targets = {"winrate": winrate, "sharpe": sharpe, "dd": dd, "pos": pos_val}
        targets = anim["targets"]
        shown = anim["shown"]
        flashes = anim["flash"]
        for key, value in new_targets.items():
            old = targets.get(key)
            changed = (old is None) != (value is None) or (
                old is not None and value is not None and abs(old - value) > 1e-9
            )
            targets[key] = value
            if snap or shown.get(key) is None:
                shown[key] = value
            if flash and changed and value is not None:
                flashes[key] = 1.0
        anim["ring_target"] = (winrate / 100.0) if winrate is not None else 0.0
        limit_dd = as_number("max_drawdown_limit_pct") or 0.0
        dd_frac = 0.0
        if dd is not None and limit_dd > 0:
            dd_frac = max(0.0, min(1.0, dd / limit_dd))
        anim["bar_dd"] = dd_frac
        limit_pos = as_number("max_open_positions") or 0.0
        pos_frac = 0.0
        if pos_val is not None:
            denom = max(limit_pos, pos_val, 1.0)
            pos_frac = max(0.0, min(1.0, pos_val / denom))
        anim["bar_pos"] = pos_frac
        if snap:
            anim["ring"] = anim["ring_target"]
            anim["shown_dd"] = dd_frac
            anim["shown_pos"] = pos_frac
            anim["snap"] = True

        # sous-titres des tuiles
        winrate_tile = tiles.get("winrate")
        if isinstance(winrate_tile, dict):
            if data.get("winrate_available"):
                set_tile_sub(winrate_tile, t("kpi_winrate_sub", w=int(data.get("wins") or 0),
                                             l=int(data.get("losses") or 0)), "")
            else:
                set_tile_sub(winrate_tile, "", t("kpi_no_deals"))
        sharpe_tile = tiles.get("sharpe")
        if isinstance(sharpe_tile, dict):
            if data.get("sharpe_available"):
                set_tile_sub(sharpe_tile, "", t("kpi_sharpe_sub", n=int(data.get("sharpe_observations") or 0)))
            elif data.get("deals_available"):
                set_tile_sub(sharpe_tile, "", t("kpi_sharpe_min"))
            else:
                set_tile_sub(sharpe_tile, "", t("kpi_no_deals"))
            daily = data.get("daily_pnl_30d")
            series: list[float] = []
            if isinstance(daily, list) and len(daily) >= 2:
                acc = 0.0
                for item in daily:
                    try:
                        v = float(item)
                    except (TypeError, ValueError):
                        v = 0.0
                    if not math.isfinite(v):
                        v = 0.0
                    acc += v
                    series.append(acc)
            draw_sparkline(sharpe_tile, series)
        dd_tile = tiles.get("dd")
        if isinstance(dd_tile, dict):
            day_val = as_number("daily_drawdown_pct")
            limit_txt = format_number(limit_dd, 0) if limit_dd > 0 else "—"
            set_tile_sub(dd_tile, "", t("kpi_dd_sub", day=format_number(day_val if day_val is not None else 0.0, 1),
                                        limit=limit_txt))
        pos_tile = tiles.get("pos")
        if isinstance(pos_tile, dict):
            set_tile_sub(pos_tile, "", t("kpi_pos_sub", bot=int(data.get("positions_bot") or 0),
                                         manual=int(data.get("positions_manual") or 0)))

        # carte equite : courbe, montant, variation, pieds
        if isinstance(eq, dict):
            curve = data.get("equity_curve")
            draw_curve(eq, curve if isinstance(curve, list) else [])
            equity_val = as_number("equity_standard")
            cur = str(data.get("currency_standard") or data.get("currency") or "")
            if equity_val is not None:
                txt = format_number(equity_val, 2)
                canvas.itemconfigure(eq["amount"], text=txt)
                canvas.coords(eq["amount"], 28, EQ_AMT_Y)
                amount_w = _measure_text((MONO, -16, "bold"), txt)
                canvas.itemconfigure(eq["currency"], text=cur)
                canvas.coords(eq["currency"], 28 + amount_w + 5, EQ_AMT_Y)
            else:
                canvas.itemconfigure(eq["amount"], text=t("kpi_no_data"))
                canvas.itemconfigure(eq["currency"], text="")
            change = as_number("equity_change_pct")
            if change is not None:
                sign = "+" if change >= 0 else "−"
                canvas.itemconfigure(eq["pct"], text=f"{sign}{format_number(abs(change), 2)} %",
                                     fill="#34D399" if change >= 0 else "#F87171")
            else:
                canvas.itemconfigure(eq["pct"], text="—", fill=THEME["mut"])
            first = as_number("equity_curve_first")
            last = as_number("equity_curve_last")
            if first is not None and last is not None:
                canvas.itemconfigure(eq["foot_l"], text=t("kpi_range", a=format_number(first, 2),
                                                          b=format_number(last, 2), cur=cur))
            else:
                canvas.itemconfigure(eq["foot_l"], text="")

    def day_pnl_sub(data: dict) -> str:
        raw = data.get("daily_pnl_raw") if data.get("is_cent") else data.get("daily_pnl_standard")
        if raw is None:
            raw = data.get("daily_pnl_standard")
        try:
            pnl_num = float(raw)
        except (TypeError, ValueError):
            pnl_num = 0.0
        if not math.isfinite(pnl_num):
            pnl_num = 0.0
        currency = str(data.get("currency") or data.get("currency_standard") or "")
        sign = "+" if pnl_num >= 0 else "−"
        pnl_txt = f"{sign}{format_number(abs(pnl_num), 2)} {currency}".strip()
        prefix = t("kpi_cent_prefix") if data.get("is_cent") else ""
        return prefix + t("kpi_day_pnl", pnl=pnl_txt)

    def refresh_status() -> None:
        ui = state.get("_ui")
        if not isinstance(ui, dict):
            return
        st = ui.get("status")
        if not isinstance(st, dict):
            return
        mode = str(state.get("running_mode") or "")
        phase = str(state.get("_phase") or "idle")
        raw = state.get("_kpi")
        data = raw if isinstance(raw, dict) else None
        kicker, value, sub = t("kpi_kicker_idle"), t("wizard_q"), t("idle_sub")
        sub_bad = False
        if mode in ("simulation", "real"):
            base = "sim" if mode == "simulation" else "real"
            kicker = t("kpi_kicker_sim" if base == "sim" else "kpi_kicker_real")
            if phase == "starting":
                value, sub = t("starting"), t("starting_sub")
            elif phase == "timeout":
                value, sub, sub_bad = t("timeout"), t("timeout_sub", log=str(data_dir / "logs" / "bot.log")), True
            elif data is None:
                value, sub = t("kpi_reading"), t("ready_detail").split("\n")[0]
            else:
                sub = day_pnl_sub(data)
                bot_state = str(data.get("bot_state") or "").upper()
                if data.get("kill_switch"):
                    value = t("kpi_status_killed")
                elif bot_state == "RUNNING":
                    if base == "sim":
                        value = t("kpi_status_online_sim")
                    elif data.get("mt5_connected"):
                        value = t("kpi_status_online")
                    else:
                        value = t("kpi_status_mt5_off")
                elif bot_state == "PAUSED":
                    value = t("kpi_status_paused")
                else:
                    value = t("kpi_status_degraded")
        palette = _status_palette(mode, phase, data)
        if st.get("palette") != palette:
            st["palette"] = palette
            colors = _status_colors(palette)
            canvas.itemconfigure(st["body"], fill=colors["fill"], outline=colors["border"])
            canvas.itemconfigure(st["strip"], fill=colors["accent"])
            canvas.itemconfigure(st["dot"], fill=colors["accent"])
            canvas.itemconfigure(st["ring"], outline=colors["ring"])
            canvas.itemconfigure(st["kicker"], fill=colors["kicker"])
        value_color = "#FCA5A5" if palette == "killed" else THEME["txt"]
        canvas.itemconfigure(st["kicker"], text=_fit_text(_font("Segoe UI", 9, "bold"), kicker, 250.0))
        canvas.itemconfigure(st["value"], text=_fit_text(_font("Segoe UI", 13, "bold"), value, 300.0),
                             fill=value_color)
        canvas.itemconfigure(st["sub"], text=_fit_text(_font("Segoe UI", 9), sub, 340.0),
                             fill=THEME["bad"] if sub_bad else THEME["mut"])

    def animate_kpi() -> None:
        ui = state.get("_ui")
        anim = state.get("_anim")
        if not isinstance(ui, dict) or not isinstance(anim, dict):
            return
        st = ui.get("status")
        tiles = ui.get("tiles") or {}
        eq = ui.get("equity")
        snap = bool(anim.get("snap"))
        anim["t"] = float(anim.get("t", 0.0)) + ANIM_MS / 1000.0
        tsec = float(anim["t"])
        now = time.time()
        # carte statut : anneau pulse, horloge, age
        if isinstance(st, dict):
            palette = str(st.get("palette") or "idle")
            cx, cy = 16.0 + 22.0, float(STATUS_Y1) + 34.0
            if palette == "killed":
                r_ring = 9.0
            else:
                wave = 0.5 + 0.5 * math.sin(tsec * 3.6)
                r_ring = 8.0 + 3.0 * wave
            canvas.coords(st["ring"], cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring)
            canvas.itemconfigure(st["clock"], text=time.strftime("%H:%M", time.localtime(now)))
            ts = state.get("_kpi_ts")
            if isinstance(ts, (int, float)):
                secs = max(0, int(now - float(ts)))
                canvas.itemconfigure(st["age"], text=t("kpi_ago", s=secs))
                if isinstance(eq, dict):
                    canvas.itemconfigure(eq["foot_r"], text=t("kpi_last", s=secs))
            else:
                canvas.itemconfigure(st["age"], text=t("kpi_ago_wait"))
                if isinstance(eq, dict):
                    canvas.itemconfigure(eq["foot_r"], text="")
        # valeurs des tuiles (count-up + flash)
        targets = anim["targets"]
        shown = anim["shown"]
        flashes = anim["flash"]
        specs = (
            ("winrate", _TILE_COLORS["winrate"], lambda v: format_number(v, 1) + " %"),
            ("sharpe", _TILE_COLORS["sharpe"], lambda v: format_number(v, 2)),
            ("dd", _TILE_COLORS["dd"], lambda v: format_number(v, 1) + " %"),
            ("pos", _TILE_COLORS["pos"], lambda v: str(int(round(v)))),
        )
        for key, base_color, fmt in specs:
            tile = tiles.get(key)
            if not isinstance(tile, dict):
                continue
            tgt = targets.get(key)
            cur = shown.get(key)
            if tgt is None:
                shown[key] = None
                canvas.itemconfigure(tile["value"], text=t("kpi_no_data"), fill=THEME["dim"])
                continue
            if cur is None:
                cur = tgt
            if not snap:
                diff = tgt - cur
                if abs(diff) <= max(0.004, abs(tgt) * 0.002):
                    cur = tgt
                else:
                    cur = cur + diff * 0.16
            shown[key] = cur
            fl = float(flashes.get(key, 0.0) or 0.0)
            color = blend_color(base_color, "#FFFFFF", min(0.75, fl * 0.75))
            canvas.itemconfigure(tile["value"], text=fmt(cur), fill=color)
            if fl > 0.0:
                flashes[key] = max(0.0, fl - 0.08)
        # anneau winrate
        ring_target = float(anim.get("ring_target") or 0.0)
        ring = float(anim.get("ring") or 0.0)
        if snap:
            ring = ring_target
        else:
            ring += (ring_target - ring) * 0.15
            if abs(ring_target - ring) < 0.002:
                ring = ring_target
        anim["ring"] = ring
        tile_wr = tiles.get("winrate")
        if isinstance(tile_wr, dict) and "ring_fg" in tile_wr:
            if ring <= 0.004:
                canvas.itemconfigure(tile_wr["ring_fg"], state="hidden")
            else:
                canvas.itemconfigure(tile_wr["ring_fg"], state="normal",
                                     extent=-359.99 * max(0.0, min(1.0, ring)))
        # barres drawdown / positions
        for key, shown_key, target_key in (("dd", "shown_dd", "bar_dd"), ("pos", "shown_pos", "bar_pos")):
            tile = tiles.get(key)
            if not isinstance(tile, dict) or "bar" not in tile:
                continue
            tgt = float(anim.get(target_key) or 0.0)
            cur = float(anim.get(shown_key) or 0.0)
            if snap:
                cur = tgt
            else:
                cur += (tgt - cur) * 0.18
                if abs(tgt - cur) < 0.002:
                    cur = tgt
            anim[shown_key] = cur
            if cur <= 0.01:
                canvas.itemconfigure(tile["bar"], state="hidden")
            else:
                x2 = float(tile["x2"])
                y2 = float(tile["y2"])
                x1 = x2 - 74.0
                yb = y2 - 16.0
                w = max(1.5, 64.0 * min(1.0, cur))
                canvas.coords(tile["bar"], *rounded_rect_points(x1, yb, x1 + w, yb + 4.0, 2))
                canvas.itemconfigure(tile["bar"], state="normal")
        # bande de balayage du graphique d'equite
        if isinstance(eq, dict) and eq.get("has_curve"):
            cx1, cy1, cx2, cy2 = CH
            frac = (tsec % 3.4) / 3.4
            band = 34.0
            bx = cx1 + frac * (cx2 - cx1 + band) - band
            a, b = max(cx1, bx), min(cx2, bx + band)
            if b - a >= 4.0:
                canvas.coords(eq["scan"], a, cy1, b, cy2)
                canvas.itemconfigure(eq["scan"], state="normal")
            else:
                canvas.itemconfigure(eq["scan"], state="hidden")
        anim["snap"] = False

    # -- vues (en ligne / accueil) ------------------------------------------
    def draw_running(mode: str, port: int, ui: dict) -> None:
        gen = int(state["gen"])
        phase = str(state.get("_phase") or "starting")
        if phase not in ("starting", "ready", "timeout"):
            phase = "starting"
        state["_phase"] = phase
        reset_anim()

        def open_dashboard():
            webbrowser.open(dashboard_url(port, str(state["lang"])))

        def change_mode():
            if not messagebox.askyesno(APP_NAME, t("confirm_change_mode")):
                return
            stop_server()
            state["running_mode"] = None
            state["_phase"] = "idle"
            state["_kpi"] = None
            state["_kpi_ts"] = None
            state["_kpi_seen_ts"] = None
            render()

        def quit_app():
            stop_server()
            shutdown()

        add_button((16.0, ACTION_Y1, 300.0, ACTION_Y2), open_dashboard, _button_style(
            fill="#0E9E74", hover="#12C48A", press="#047857", outline="#1D8A67", outline_hover="#34D399",
            text="#FFFFFF", text_hover="#FFFFFF",
        ), radius=12, content={"kind": "primary", "icon": "open", "text": t("btn_open"),
                               "font": _font("Segoe UI", 11, "bold"), "size": 15})
        add_button((308.0, ACTION_Y1, 352.0, ACTION_Y2), change_mode, _button_style(), radius=10, content={
            "kind": "icon", "icon": "swap", "size": 15, "tip": t("btn_change_mode"),
        })
        add_button((360.0, ACTION_Y1, 404.0, ACTION_Y2), quit_app, _button_style(
            fill=THEME["card"], hover="#2A1416", press="#1A0D0F", outline="#3A1D20", outline_hover=THEME["bad"],
            text="#F87171", text_hover="#FCA5A5",
        ), radius=10, content={"kind": "icon", "icon": "power", "size": 15, "tip": t("btn_quit")})
        update_info = pending_update()
        if update_info is not None:
            draw_update_banner(update_info)
        else:
            canvas.create_text(210.0, NOTE_Y2, text=t("close_note"), anchor="s", fill=THEME["mut"],
                               font=_font("Segoe UI", 9), tags=("ui",))

        def set_phase(new_phase: str) -> None:
            if state["gen"] != gen:
                return
            state["_phase"] = new_phase
            refresh_status()

        def poll_ready() -> None:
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
                set_phase("timeout")
                return
            root.after(500, poll_ready)

        refresh_status()
        kpi = state.get("_kpi")
        if isinstance(kpi, dict):
            apply_kpi(kpi, snap=True)
        refresh_status()
        if phase == "starting":
            root.after(300, poll_ready)

    def draw_license_bar(lic: object, licensed: bool) -> None:
        if licensed:
            style = _button_style(
                fill="#0E1B18", hover="#12271F", press="#0A1513",
                outline="#1D4A3F", outline_hover="#10B981",
                text="#34D399", text_hover="#6EE7B7",
            )
        else:
            style = _button_style(
                fill="#1A150E", hover="#241C11", press="#140F08",
                outline="#5A4218", outline_hover="#F59E0B",
                text="#FBBF24", text_hover="#FDE68A",
            )
        add_button((16.0, NOTE_Y1, 404.0, NOTE_Y2), open_license_dialog, style, radius=11, content={
            "kind": "primary", "icon": "key", "size": 12,
            "text": license_state_text(lic, str(state["lang"])),
            "font": _font("Segoe UI", 10, "bold"), "tip": t("lic_tip"),
        })

    def draw_idle(ui: dict) -> None:
        reset_anim()
        lic = state.get("license")
        licensed = isinstance(lic, dict) and bool(lic.get("valid"))
        sim_style = _button_style(
            fill="#0E1B18", hover="#12271F", press="#0A1513",
            outline="#1D4A3F", outline_hover="#10B981",
            text="#10B981", text_hover="#34D399",
            title="#10B981", title_hover="#34D399",
            sub=THEME["mut"], sub_hover="#C7D2DE",
            accent="#10B981", accent_hover="#34D399",
            icon_bg="#0A1513", icon_line="#1D4A3F",
        )
        add_button((COL1[0], CARD_Y1, COL1[1], CARD_Y2), choose_simulation, sim_style, radius=13, content={
            "kind": "mode", "icon": "play", "size": 15,
            "title": t("mode_sim_title"), "sub": t("mode_sim_sub"),
            "font": _font("Segoe UI", 12, "bold"), "sub_font": _font("Segoe UI", 9),
            "chip": t("chip_recommended"),
            "chip_fill": "#0C2B22", "chip_line": "#1D6B55", "chip_text": "#34D399",
        })
        real_style = _button_style(
            fill="#1A150E", hover="#241C11", press="#140F08",
            outline="#5A4218", outline_hover="#F59E0B",
            text="#F59E0B", text_hover="#FBBF24",
            title="#F59E0B", title_hover="#FBBF24",
            sub=THEME["mut"], sub_hover="#C7D2DE",
            accent="#F59E0B", accent_hover="#FBBF24",
            icon_bg="#140F08", icon_line="#5A4218",
        )
        add_button((COL2[0], CARD_Y1, COL2[1], CARD_Y2), choose_real, real_style, radius=13, content={
            "kind": "mode", "icon": "candles", "size": 15,
            "title": t("mode_real_title"),
            "sub": t("mode_real_sub") if licensed else t("mode_real_sub_locked"),
            "font": _font("Segoe UI", 12, "bold"), "sub_font": _font("Segoe UI", 9),
            "chip": t("chip_live") if licensed else t("chip_trial"),
            "chip_fill": "#2B1D0B", "chip_line": "#7A5316", "chip_text": "#FBBF24",
        })
        update_info = pending_update()
        if update_info is not None:
            draw_update_banner(update_info)
        else:
            draw_license_bar(lic, licensed)

    # -- boucle et rendu ----------------------------------------------------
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
        ev = state.get("_kpi_stop")
        if isinstance(ev, threading.Event):
            ev.set()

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
            box = state.get("_kpi_box")
            if isinstance(box, dict) and box.get("session") == state.get("session"):
                ts = box.get("ts")
                if ts is not None and ts != state.get("_kpi_seen_ts"):
                    state["_kpi_seen_ts"] = ts
                    payload = box.get("data")
                    if isinstance(payload, dict):
                        state["_kpi"] = payload
                        state["_kpi_ts"] = ts
                        apply_kpi(payload, flash=True)
                        refresh_status()
            ubox = state.get("_update_box")
            if isinstance(ubox, dict) and ubox is not state.get("_update_seen"):
                state["_update_seen"] = ubox
                info = ubox.get("info")
                if isinstance(info, dict) and state.get("update") is None:
                    # nouvelle version publiee : on redessine le widget avec le bandeau cliquable
                    state["update"] = info
                    render()
            if state.get("update") is None:
                start_update_check()
            buttons = state.get("_buttons")
            if isinstance(buttons, list):
                for button in buttons:
                    button.step()
            animate_kpi()
            state["_tick_id"] = root.after(ANIM_MS, tick)
        except tk.TclError:
            return

    def render():
        """(Re)construit tout le widget dans la langue courante."""
        state["gen"] = int(state["gen"]) + 1
        state["_buttons"] = []
        state["_ui"] = None
        state["_pin_btn"] = None
        state["license"] = license_state(data_dir, online=False)
        canvas.delete("all")
        canvas.configure(cursor="")
        image = load_image("launcher_bg.png")
        if image is not None:
            canvas.create_image(0, 0, anchor="nw", image=image, tags=("bg",))
        else:
            canvas.create_polygon(rounded_rect_points(0, 0, LAUNCHER_W, LAUNCHER_H, WIN_RADIUS),
                                  fill=THEME["bg"], outline="", tags=("bg",))
        ui: dict[str, object] = {"gen": int(state["gen"])}
        state["_ui"] = ui
        draw_header()
        draw_status_card(ui)
        draw_tiles(ui)
        draw_equity_card(ui)
        running_mode = state.get("running_mode")
        port = state.get("port")
        if running_mode in ("simulation", "real") and port:
            draw_running(str(running_mode), int(port), ui)
        else:
            state["_phase"] = "idle"
            draw_idle(ui)
            refresh_status()
        draw_footer()
        update_info = pending_update()
        title = f"{APP_NAME} {APP_VERSION}"
        if update_info is not None:
            title += f" — {t('update_title', version=str(update_info.get('version') or ''))}"
        try:
            root.title(title)
        except Exception:
            pass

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
        state["_phase"] = "starting"
        state["_started_at"] = time.time()
        state["_kpi"] = None
        state["_kpi_ts"] = None
        state["_kpi_seen_ts"] = None
        state["_kpi_box"] = None
        ev = state.get("_kpi_stop")
        if isinstance(ev, threading.Event):
            ev.set()
        state["_kpi_stop"] = None
        stop_event.clear()
        server = BotServer(port)
        try:
            server.start()
        except Exception as exc:  # pragma: no cover - dialogue d'erreur
            log.exception("Echec demarrage serveur")
            state["running_mode"] = None
            state["_phase"] = "idle"
            messagebox.showerror(APP_NAME, t("err_start", err=str(exc)))
            return
        state["server"] = server
        session = int(state.get("session", 0)) + 1
        state["session"] = session
        token = _read_api_token(data_dir)
        if token:
            start_kpi_worker(session, port, token)
        else:
            log.warning("Jeton API introuvable : le widget affichera des valeurs degradees")
        render()

    def choose_simulation():
        start_mode("simulation")

    def confirm_real():
        confirmed = messagebox.askyesno(t("real_confirm_title"), t("real_confirm_body"), icon="warning", default="no")
        if confirmed:
            start_mode("real")

    def open_license_dialog(*, on_activated=None):
        lang = str(state.get("lang") or DEFAULT_LANG)
        status = license_state(data_dir, online=False)
        state["license"] = status
        dlg = tk.Toplevel(root)
        dlg.title(t("lic_title"))
        dlg.configure(bg=THEME["bg"])
        dlg.transient(root)
        dlg.resizable(False, False)
        try:
            dlg.attributes("-topmost", bool(state.get("pinned")))
        except Exception:
            pass
        width = 460
        wrap = width - 44
        try:
            px = root.winfo_rootx() + (LAUNCHER_W - width) // 2
            py = root.winfo_rooty() + 60
        except Exception:
            px, py = 200, 120

        tk.Label(dlg, text=t("lic_head"), bg=THEME["bg"], fg=THEME["txt"], font=("Segoe UI", 13, "bold"),
                 anchor="w", justify="left", wraplength=wrap).pack(fill="x", padx=22, pady=(16, 4))
        tk.Label(dlg, text=t("lic_intro"), bg=THEME["bg"], fg=THEME["mut"], font=("Segoe UI", 9),
                 anchor="w", justify="left", wraplength=wrap).pack(fill="x", padx=22, pady=(0, 8))
        state_lbl = tk.Label(dlg, text=license_state_text(status, lang), bg=THEME["bg"],
                             fg=THEME["ok"] if status.get("valid") else THEME["warn"],
                             font=("Segoe UI", 10, "bold"), anchor="w", justify="left", wraplength=wrap)
        state_lbl.pack(fill="x", padx=22, pady=(0, 8))
        hwid = str(status.get("hwid") or license_hwid() or "—")
        tk.Label(dlg, text=t("lic_hwid_label", hwid=hwid), bg=THEME["panel"], fg=THEME["txt"],
                 font=("Consolas", 10), anchor="w", justify="left", padx=10, pady=7).pack(fill="x", padx=22, pady=(0, 10))
        tk.Label(dlg, text=t("lic_key_label"), bg=THEME["bg"], fg=THEME["mut"], font=("Segoe UI", 9),
                 anchor="w", justify="left", wraplength=wrap).pack(fill="x", padx=22, pady=(0, 4))
        key_var = tk.StringVar(value="")
        entry = tk.Entry(dlg, textvariable=key_var, bg=THEME["panel"], fg=THEME["txt"], insertbackground=THEME["txt"],
                         relief="flat", highlightthickness=1, highlightbackground=THEME["line_strong"],
                         highlightcolor=THEME["acc"], font=("Consolas", 9))
        entry.pack(fill="x", padx=22, pady=(0, 6), ipady=6)
        entry.focus_set()
        feedback = tk.Label(dlg, text="", bg=THEME["bg"], fg=THEME["mut"], font=("Segoe UI", 9),
                            anchor="w", justify="left", wraplength=wrap)
        feedback.pack(fill="x", padx=22, pady=(0, 8))

        def link_label(parent, text, command, *, fill, hover, fg, outline):
            lbl = tk.Label(parent, text=text, bg=fill, fg=fg, font=("Segoe UI", 10, "bold"),
                           padx=14, pady=8, cursor="hand2", highlightthickness=1, highlightbackground=outline)
            lbl.bind("<Enter>", lambda _e: lbl.configure(bg=hover))
            lbl.bind("<Leave>", lambda _e: lbl.configure(bg=fill))
            lbl.bind("<Button-1>", lambda _e: command())
            return lbl

        def open_mail(url: str) -> None:
            try:
                opened = webbrowser.open(url)
            except Exception:
                opened = False
            if opened is False:
                feedback.configure(text=t("lic_mail_failed"), fg=THEME["bad"])
            else:
                feedback.configure(text=t("lic_mail_opened"), fg=THEME["mut"])

        def ask_trial() -> None:
            open_mail(build_trial_mailto(license_hwid() or hwid, lang, APP_VERSION))

        def ask_buy() -> None:
            open_mail(build_buy_mailto(license_hwid() or hwid, lang, APP_VERSION))

        def activate() -> None:
            raw = key_var.get().strip()
            if not raw:
                feedback.configure(text=t("lic_err_empty"), fg=THEME["bad"])
                return
            feedback.configure(text=t("lic_activating"), fg=THEME["mut"])
            try:
                dlg.configure(cursor="watch")
                dlg.update_idletasks()
            except Exception:
                pass
            result = activate_license_key(data_dir, raw, online=True)
            try:
                dlg.configure(cursor="")
            except Exception:
                pass
            if result.get("ok"):
                state["license"] = license_state(data_dir, online=False)
                state_lbl.configure(text=license_state_text(result, lang), fg=THEME["ok"])
                feedback.configure(text=t("lic_activated_ok"), fg=THEME["ok"])
                messagebox.showinfo(APP_NAME, t("lic_activated_title") + "\n\n" + license_state_text(result, lang),
                                    parent=dlg)
                try:
                    dlg.destroy()
                except Exception:
                    pass
                render()
                if callable(on_activated):
                    on_activated()
                return
            feedback.configure(text=license_error_text(lang, str(result.get("error") or "")), fg=THEME["bad"])

        link_label(dlg, t("lic_btn_activate"), activate, fill="#0E9E74", hover="#12C48A",
                   fg="#FFFFFF", outline="#1D8A67").pack(fill="x", padx=22, pady=(4, 6))
        link_label(dlg, t("lic_btn_trial"), ask_trial, fill=THEME["panel"], hover="#141B26",
                   fg=THEME["txt"], outline=THEME["line_strong"]).pack(fill="x", padx=22, pady=(0, 6))
        link_label(dlg, t("lic_btn_buy"), ask_buy, fill="#2B1D0B", hover="#3A2810",
                   fg="#FBBF24", outline="#7A5316").pack(fill="x", padx=22, pady=(0, 6))
        link_label(dlg, t("lic_btn_close"), dlg.destroy, fill=THEME["bg"], hover="#141B26",
                   fg=THEME["mut"], outline=THEME["line"]).pack(fill="x", padx=22, pady=(0, 14))
        entry.bind("<Return>", lambda _e: activate())
        try:
            dlg.update_idletasks()
            req_h = max(440, int(dlg.winfo_reqheight()))
            dlg.geometry(f"{width}x{req_h}+{max(0, px)}+{max(0, py)}")
        except Exception:
            dlg.geometry(f"{width}x560+{max(0, px)}+{max(0, py)}")

    def choose_real():
        status = license_state(data_dir, online=True)
        state["license"] = status
        if not status.get("valid"):
            open_license_dialog(on_activated=confirm_real)
            return
        confirm_real()

    def on_close():
        if state.get("_closed"):
            return
        if messagebox.askokcancel(APP_NAME, t("confirm_close")):
            stop_server()
            shutdown()

    root.protocol("WM_DELETE_WINDOW", on_close)
    render()
    state["_tick_id"] = root.after(ANIM_MS, tick)
    start_update_check(force=True)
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
        "hwid": license_hwid(),
        "license": license_state(data_dir, online=False),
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
    if mode == "real":
        status = license_state(data_dir, online=True)
        if not status.get("valid"):
            lang = resolve_ui_language(getattr(args, "lang", None), data_dir)
            _safe_print(headless_real_blocked_message(lang, status))
            try:
                _setup_logging(data_dir)
                log.warning("Mode reel refuse : licence absente ou invalide (state=%s reason=%s)",
                            status.get("state"), status.get("reason"))
            except Exception:
                pass
            return 3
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
    parser.add_argument("--check-update", action="store_true", help="interroger la dernière version publiée puis quitter")
    parser.add_argument("--no-update-check", action="store_true", help="ne pas vérifier les mises à jour au lancement")
    parser.add_argument("--hwid", action="store_true", help="afficher l'identifiant machine (HWID) puis quitter")
    parser.add_argument("--license-status", action="store_true", help="afficher l'état de licence local (JSON) puis quitter")
    parser.add_argument("--activate-key", default=None, metavar="KEY", help="activer une clé d'essai ou de licence puis quitter")
    parser.add_argument("--offline", action="store_true", help="avec --license-status/--activate-key : ne pas interroger Internet")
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
    if args.hwid:
        _safe_print(json.dumps({"app": APP_NAME, "version": APP_VERSION, "hwid": license_hwid()}, ensure_ascii=False))
        return 0
    if args.license_status:
        status = license_state(data_dir, online=not args.offline)
        _safe_print(json.dumps(status, ensure_ascii=False, indent=2))
        return 0
    if args.activate_key:
        result = activate_license_key(data_dir, args.activate_key, online=not args.offline)
        _safe_print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    if args.check:
        lang = resolve_ui_language(args.lang, data_dir)
        return _run_check(data_dir, Path(args.check_json) if args.check_json else None, lang)
    if args.check_update:
        info = check_for_update(APP_VERSION)
        _safe_print(json.dumps({"current": APP_VERSION, "update": info}, ensure_ascii=False))
        return 0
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
