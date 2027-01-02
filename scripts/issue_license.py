"""Emetteur de cles de licence MarketSuperBot (outil proprietaire, hors application).

La cle privee Ed25519 n'est JAMAIS dans le depot : elle vit dans
``%USERPROFILE%\\MarketSuperBot_Licence\\issuer_private.key`` (ou le chemin
indique par la variable d'environnement ``MSB_LICENSE_KEY_FILE``).

Usage :
    python scripts/issue_license.py init
    python scripts/issue_license.py public-key
    python scripts/issue_license.py trial --email client@exemple.fr [--days 14] [--hwid ABCDEF0123456789] [--grace-days 30]
    python scripts/issue_license.py full  --email client@exemple.fr [--hwid ABCDEF0123456789] [--updates-months 12]

La cle emise est imprimee sur la sortie standard (a envoyer par e-mail) ; la cle
privee n'est jamais affichee.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.core import licensing  # noqa: E402

DEFAULT_KEY_DIR = Path(os.environ.get("USERPROFILE") or Path.home()) / "MarketSuperBot_Licence"
DEFAULT_KEY_FILE = DEFAULT_KEY_DIR / "issuer_private.key"


def key_file_path() -> Path:
    override = os.environ.get("MSB_LICENSE_KEY_FILE")
    return Path(override) if override else DEFAULT_KEY_FILE


def read_private_seed() -> bytes:
    path = key_file_path()
    if not path.is_file():
        raise SystemExit(
            f"Cle privee introuvable : {path}\nLancez d'abord : python scripts/issue_license.py init"
        )
    raw = path.read_text(encoding="ascii").strip()
    seed = bytes.fromhex(raw)
    if len(seed) != 32:
        raise SystemExit("Cle privee invalide (32 octets hex attendus).")
    return seed


def cmd_init(args: argparse.Namespace) -> int:
    path = key_file_path()
    if path.is_file() and not args.force:
        seed = read_private_seed()
        print(f"Cle privee deja presente : {path}")
        print(f"Cle publique (a coller dans src/core/licensing.py PUBLIC_KEY_HEX) :\n{licensing.ed25519_public_key(seed).hex()}")
        return 0
    seed = os.urandom(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(seed.hex(), encoding="ascii")
    public_hex = licensing.ed25519_public_key(seed).hex()
    print(f"Cle privee ecrite (hors depot) : {path}")
    print(f"Cle publique (a coller dans src/core/licensing.py PUBLIC_KEY_HEX) :\n{public_hex}")
    return 0


def cmd_public_key(_args: argparse.Namespace) -> int:
    print(licensing.ed25519_public_key(read_private_seed()).hex())
    return 0


def _emit(kind: str, args: argparse.Namespace) -> int:
    seed = read_private_seed()
    key = licensing.issue_key(
        seed,
        kind,
        args.email,
        hwid=args.hwid,
        days=getattr(args, "days", None),
        now=args.now,
        grace_days=getattr(args, "grace_days", licensing.TRIAL_GRACE_DAYS_DEFAULT),
        updates_months=getattr(args, "updates_months", None),
    )
    payload = licensing.parse_signed_key(key, public_key=licensing.ed25519_public_key(seed))
    print(key)
    print("", file=sys.stderr)
    print(f"type          : {payload['t']}", file=sys.stderr)
    print(f"email         : {payload['e']}", file=sys.stderr)
    print(f"hwid          : {payload['h'] or '(libre, lie au premier poste qui active)'}", file=sys.stderr)
    print(f"emis le (iat) : {payload['i']}", file=sys.stderr)
    if payload["t"] == "trial":
        print(f"jours d'essai : {payload['d']} (plafond absolu x={payload['x']})", file=sys.stderr)
    else:
        print(f"mises a jour jusqu'au (u) : {payload['u'] or 'sans limite'}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Emetteur de cles de licence MarketSuperBot")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_init = sub.add_parser("init", help="generer la cle privee editeur (hors depot)")
    p_init.add_argument("--force", action="store_true", help="ecraser une cle existante (ATTENTION)")
    p_init.set_defaults(func=cmd_init)
    p_pub = sub.add_parser("public-key", help="afficher la cle publique editeur")
    p_pub.set_defaults(func=cmd_public_key)

    for name, kind in (("trial", "trial"), ("full", "full")):
        p = sub.add_parser(name, help=f"emettre une cle {kind}")
        p.add_argument("--email", required=True)
        p.add_argument("--hwid", default=None, help="lier a un poste precis (sinon lie au premier poste)")
        p.add_argument("--now", type=int, default=None, help="horodatage d'emission (tests)")
        if kind == "trial":
            p.add_argument("--days", type=int, default=licensing.TRIAL_DAYS_DEFAULT)
            p.add_argument("--grace-days", type=int, default=licensing.TRIAL_GRACE_DAYS_DEFAULT)
        else:
            p.add_argument("--updates-months", type=int, default=licensing.UPDATES_MONTHS_DEFAULT)
        p.set_defaults(func=lambda a, k=kind: _emit(k, a))
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
