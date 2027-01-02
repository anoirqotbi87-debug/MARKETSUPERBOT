"""Licences hors-ligne signees (Ed25519 pur Python) + essai Lemon Squeezy.

Deux familles de cles :

- ``MSBT1.<payload_b64url>.<sig_b64url>`` : essai (13-14 jours + tolerance de
  depassement), signe par la cle privee de l'editeur (hors depot) ;
- ``MSBL1.<payload_b64url>.<sig_b64url>`` : licence perenne de la version
  majeure achetee, mises a jour incluses jusqu'a ``u`` (12 mois) ;
- cle Lemon Squeezy (UUID) : validee en ligne via l'API licences, avec une
  tolerance hors-ligne de quelques jours apres une derniere validation OK.

Le fichier d'etat est ``<data_dir>/license.json``. Aucune donnee n'est envoyee
a l'editeur : seule la validation Lemon Squeezy (si cle LS) sort du poste.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

TRIAL_PREFIX = "MSBT1."
LICENSE_PREFIX = "MSBL1."
LICENSE_FILE_NAME = "license.json"
LICENSE_EMAIL = "anoirqotbi87@gmail.com"
TRIAL_DAYS_DEFAULT = 14
TRIAL_GRACE_DAYS_DEFAULT = 30
UPDATES_MONTHS_DEFAULT = 12
LS_API_BASE = "https://api.lemonsqueezy.com/v1/licenses"
LS_OFFLINE_GRACE_DAYS = 5
LS_HTTP_TIMEOUT_S = 8.0

# Cle publique Ed25519 de l'editeur (32 octets, hex). La cle privee reste hors depot.
PUBLIC_KEY_HEX = "b532933f2b20f207dee85223316c05be187d033264a801b3412dae5918fe60de"


class LicenseKeyError(ValueError):
    """Erreur de cle signee ; ``reason`` est un code stable pour l'interface."""

    def __init__(self, reason: str, message: str = "") -> None:
        super().__init__(message or reason)
        self.reason = reason


class LicenseNetworkError(OSError):
    """Echec reseau / reponse illisible lors d'un appel Lemon Squeezy."""


# --------------------------------------------------------------------------- Ed25519 (RFC 8032)
_Q = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _Q - 2, _Q) % _Q
_I = pow(2, (_Q - 1) // 4, _Q)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, _Q - 2, _Q) % _Q
    x = pow(xx, (_Q + 3) // 8, _Q)
    if (x * x - xx) % _Q != 0:
        x = (x * _I) % _Q
    if x % 2 != 0:
        x = _Q - x
    return x


_BY = 4 * pow(5, _Q - 2, _Q) % _Q
_BX = _xrecover(_BY)
_B = (_BX % _Q, _BY % _Q, 1, (_BX * _BY) % _Q)
_IDENTITY = (0, 1, 1, 0)


def _edwards_add(P, Q):
    x1, y1, z1, t1 = P
    x2, y2, z2, t2 = Q
    a = (y1 - x1) * (y2 - x2) % _Q
    b = (y1 + x1) * (y2 + x2) % _Q
    c = 2 * t1 * t2 * _D % _Q
    d = 2 * z1 * z2 % _Q
    e = (b - a) % _Q
    f = (d - c) % _Q
    g = (d + c) % _Q
    h = (b + a) % _Q
    return (e * f % _Q, g * h % _Q, f * g % _Q, e * h % _Q)


def _scalarmult(P, e: int):
    R = _IDENTITY
    while e > 0:
        if e & 1:
            R = _edwards_add(R, P)
        P = _edwards_add(P, P)
        e >>= 1
    return R


def _encodepoint(P) -> bytes:
    x, y, z, _t = P
    zi = pow(z, _Q - 2, _Q)
    x = x * zi % _Q
    y = y * zi % _Q
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _decodepoint(s: bytes):
    if len(s) != 32:
        raise ValueError("point length")
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= _Q:
        raise ValueError("y >= Q")
    x = _xrecover(y)
    if (x & 1) != sign:
        x = _Q - x
    if (-x * x + y * y - 1 - _D * x * x * y * y) % _Q != 0:
        raise ValueError("point not on curve")
    return (x, y, 1, x * y % _Q)


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _secret_scalar(seed: bytes) -> tuple[int, bytes]:
    if len(seed) != 32:
        raise ValueError("seed must be 32 bytes")
    h = _sha512(seed)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def ed25519_public_key(seed: bytes) -> bytes:
    a, _prefix = _secret_scalar(seed)
    return _encodepoint(_scalarmult(_B, a))


def ed25519_sign(seed: bytes, msg: bytes) -> bytes:
    a, prefix = _secret_scalar(seed)
    public = _encodepoint(_scalarmult(_B, a))
    r = int.from_bytes(_sha512(prefix + msg), "little") % _L
    R = _encodepoint(_scalarmult(_B, r))
    k = int.from_bytes(_sha512(R + public + msg), "little") % _L
    S = (r + k * a) % _L
    return R + S.to_bytes(32, "little")


def ed25519_verify(public_key: bytes, msg: bytes, signature: bytes) -> bool:
    if len(public_key) != 32 or len(signature) != 64:
        return False
    try:
        A = _decodepoint(public_key)
    except ValueError:
        return False
    R_bytes = signature[:32]
    S = int.from_bytes(signature[32:], "little")
    if S >= _L:
        return False
    try:
        R = _decodepoint(R_bytes)
    except ValueError:
        return False
    k = int.from_bytes(_sha512(R_bytes + public_key + msg), "little") % _L
    lhs = _scalarmult(_B, S)
    rhs = _edwards_add(R, _scalarmult(A, k))
    return _encodepoint(lhs) == _encodepoint(rhs)


def public_key_bytes() -> bytes:
    try:
        key = bytes.fromhex(PUBLIC_KEY_HEX.strip())
    except ValueError as exc:  # cle mal configuree
        raise LicenseKeyError("no_public_key", "Cle publique editeur invalide") from exc
    if len(key) != 32:
        raise LicenseKeyError("no_public_key", "Cle publique editeur absente")
    return key


# --------------------------------------------------------------------------- base64url / HWID
def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(text: str) -> bytes:
    if not text or any(ch in text for ch in "+/="):
        raise ValueError("base64url invalide")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except Exception as exc:
        raise ValueError("base64url invalide") from exc


def _windows_machine_guid() -> str:
    try:
        import winreg  # type: ignore

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
            value, _kind = winreg.QueryValueEx(key, "MachineGuid")
            if value:
                return str(value)
    except Exception:
        return ""
    return ""


def machine_id() -> str:
    """Identifiant materiel stable (16 caracteres hex majuscules), non reversible."""
    guid = _windows_machine_guid()
    if guid:
        raw = "MSB-HWID|" + guid.strip().lower()
    else:
        raw = "MSB-HWID|" + socket.gethostname().lower() + "|" + str(uuid.getnode())
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16].upper()


# --------------------------------------------------------------------------- cles signees
def normalize_key(raw: str | None) -> str:
    return "".join((raw or "").split())


def _signed_payload_bytes(payload_b64: str, sig_b64: str, public_key: bytes) -> dict:
    try:
        sig = b64u_decode(sig_b64)
        envelope = b64u_decode(payload_b64)
    except ValueError as exc:
        raise LicenseKeyError("invalid_signature") from exc
    if len(sig) != 64 or not ed25519_verify(public_key, payload_b64.encode("ascii"), sig):
        raise LicenseKeyError("invalid_signature")
    try:
        payload = json.loads(envelope.decode("utf-8"))
    except Exception as exc:
        raise LicenseKeyError("invalid_signature") from exc
    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise LicenseKeyError("invalid_signature")
    if not isinstance(payload.get("e"), str) or "@" not in payload["e"]:
        raise LicenseKeyError("invalid_signature")
    if not isinstance(payload.get("i"), int):
        raise LicenseKeyError("invalid_signature")
    return payload


def issue_key(
    private_seed: bytes,
    kind: str,
    email: str,
    *,
    hwid: str | None = None,
    days: int | None = None,
    now: int | None = None,
    grace_days: int = TRIAL_GRACE_DAYS_DEFAULT,
    updates_months: int | None = None,
) -> str:
    """Fabrique une cle signee (usage editeur uniquement ; ``private_seed`` = 32 octets)."""
    if kind not in ("trial", "full"):
        raise ValueError("kind doit etre 'trial' ou 'full'")
    if not email or "@" not in email:
        raise ValueError("email requis")
    if len(private_seed) != 32:
        raise ValueError("cle privee invalide (32 octets attendus)")
    iat = int(time.time() if now is None else now)
    payload: dict[str, object] = {
        "v": 1,
        "t": kind,
        "e": email.strip().lower(),
        "h": (normalize_key(hwid).upper() or None) if hwid else None,
        "i": iat,
    }
    if kind == "trial":
        d = int(TRIAL_DAYS_DEFAULT if days is None else days)
        if d <= 0:
            raise ValueError("days doit etre positif")
        payload["d"] = d
        payload["x"] = iat + (d + max(0, int(grace_days))) * 86400
        payload["u"] = None
    else:
        months = UPDATES_MONTHS_DEFAULT if updates_months is None else int(updates_months)
        payload["d"] = None
        payload["x"] = None
        payload["u"] = iat + int(round(months * 30.4375 * 86400)) if months > 0 else None
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = b64u_encode(payload_bytes)
    sig = ed25519_sign(private_seed, payload_b64.encode("ascii"))
    prefix = TRIAL_PREFIX if kind == "trial" else LICENSE_PREFIX
    return prefix + payload_b64 + "." + b64u_encode(sig)


def parse_signed_key(raw: str | None, public_key: bytes | None = None) -> dict:
    """Verifie une cle signee et renvoie son payload. Leve ``LicenseKeyError``."""
    key = normalize_key(raw)
    if not key:
        raise LicenseKeyError("empty")
    prefix_kind = None
    body = ""
    if key.startswith(TRIAL_PREFIX):
        prefix_kind, body = "trial", key[len(TRIAL_PREFIX):]
    elif key.startswith(LICENSE_PREFIX):
        prefix_kind, body = "full", key[len(LICENSE_PREFIX):]
    else:
        raise LicenseKeyError("format")
    if body.count(".") != 1:
        raise LicenseKeyError("format")
    payload_b64, sig_b64 = body.split(".")
    pub = public_key if public_key is not None else public_key_bytes()
    payload = _signed_payload_bytes(payload_b64, sig_b64, pub)
    if payload.get("t") != prefix_kind:
        raise LicenseKeyError("invalid_signature")
    if prefix_kind == "trial":
        if not isinstance(payload.get("d"), int) or payload["d"] <= 0:
            raise LicenseKeyError("invalid_signature")
        if not isinstance(payload.get("x"), int):
            raise LicenseKeyError("invalid_signature")
    return payload


# --------------------------------------------------------------------------- etat local
def license_data_dir() -> Path:
    override = os.environ.get("MSB_LICENSE_DATA_DIR")
    if override:
        return Path(override)
    base = os.environ.get("MSB_DATA_DIR")
    if base:
        return Path(base)
    return Path.cwd()


def license_file(data_dir) -> Path:
    return Path(data_dir) / LICENSE_FILE_NAME


def load_license(data_dir) -> dict | None:
    """Lit license.json ; None si absent, leve ValueError si corrompu."""
    path = license_file(data_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError("license.json illisible") from exc
    if not isinstance(data, dict) or data.get("version") != 1 or data.get("type") not in (
        "trial",
        "full",
        "lemonsqueezy",
    ):
        raise ValueError("license.json invalide")
    return data


def save_license(data_dir, record: dict) -> Path:
    path = license_file(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return path


def clear_license(data_dir) -> None:
    try:
        license_file(data_dir).unlink()
    except FileNotFoundError:
        pass


def _http_post_json(url: str, payload: dict, timeout: float = LS_HTTP_TIMEOUT_S) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "MarketSuperBot-Launcher",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200))
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "replace")
            return int(exc.code), json.loads(body or "{}")
        except Exception as inner:
            raise LicenseNetworkError(f"HTTP {exc.code}") from inner
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
        raise LicenseNetworkError(str(exc)) from exc
    try:
        parsed = json.loads(body or "{}")
    except Exception as exc:
        raise LicenseNetworkError("reponse JSON invalide") from exc
    if not isinstance(parsed, dict):
        raise LicenseNetworkError("reponse JSON invalide")
    return status, parsed


def _ls_is_active(response: dict) -> bool:
    if response.get("valid") is not True:
        return False
    key = response.get("license_key")
    if isinstance(key, dict) and key.get("status") not in (None, "active"):
        return False
    return True


def _ls_email(response: dict) -> str | None:
    key = response.get("license_key")
    if isinstance(key, dict):
        email = key.get("customer_email") or key.get("email")
        if isinstance(email, str) and "@" in email:
            return email
    meta = response.get("meta")
    if isinstance(meta, dict):
        email = meta.get("customer_email")
        if isinstance(email, str) and "@" in email:
            return email
    return None


def _base_status(hwid: str, state: str, *, valid: bool, reason: str, **extra) -> dict:
    status = {
        "state": state,
        "valid": bool(valid),
        "type": None,
        "email": None,
        "activated_at": None,
        "expires_at": None,
        "days_left": None,
        "updates_until": None,
        "updates_active": None,
        "verified": None,
        "reason": reason,
        "hwid": hwid,
    }
    status.update(extra)
    return status


def _days_left(expires_at: int, now: float) -> int:
    remaining = expires_at - now
    return max(0, int((remaining + 86399) // 86400))


def _status_signed(record: dict, payload: dict, now: float, hwid: str) -> dict:
    kind = record.get("type")
    if record.get("bound_hwid") != hwid:
        return _base_status(hwid, "invalid", valid=False, reason="wrong_machine", type=kind)
    common = dict(
        type=kind,
        email=payload.get("e"),
        activated_at=record.get("activated_at"),
        updates_until=payload.get("u"),
        verified=True,
    )
    if kind == "full":
        updates_until = payload.get("u")
        common["updates_active"] = True if updates_until is None else now < updates_until
        return _base_status(hwid, "full", valid=True, reason="ok", **common)
    expires_at = record.get("expires_at")
    x_cap = payload.get("x")
    activated_at = record.get("activated_at")
    d = payload.get("d")
    computed = None
    if isinstance(activated_at, int) and isinstance(d, int):
        computed = activated_at + d * 86400
        if isinstance(x_cap, int):
            computed = min(computed, x_cap)
    candidates = [v for v in (expires_at, computed) if isinstance(v, int)]
    effective = min(candidates) if candidates else None
    common["expires_at"] = effective
    if effective is None or now >= effective:
        return _base_status(hwid, "trial_expired", valid=False, reason="expired", **common)
    common["days_left"] = _days_left(effective, now)
    return _base_status(hwid, "trial", valid=True, reason="ok", **common)


def _status_lemonsqueezy(
    data_dir,
    record: dict,
    now: float,
    hwid: str,
    online: bool,
    post,
) -> dict:
    key = normalize_key(record.get("key"))
    ls = record.get("ls") if isinstance(record.get("ls"), dict) else {}
    instance_id = ls.get("instance_id")

    def apply_grace(reason: str) -> dict:
        validated_at = ls.get("validated_at")
        common = dict(
            type="lemonsqueezy",
            email=record.get("email"),
            activated_at=record.get("activated_at"),
            updates_until=record.get("updates_until"),
            updates_active=True,
        )
        if isinstance(validated_at, (int, float)) and (now - validated_at) <= LS_OFFLINE_GRACE_DAYS * 86400:
            return _base_status(hwid, "paid", valid=True, reason=reason, verified=False, **common)
        return _base_status(hwid, "paid_unverified", valid=False, reason=reason, verified=False, **common)

    if not online or not key or not instance_id:
        return apply_grace("offline")
    sender = post or _http_post_json
    try:
        _code, response = sender(
            f"{LS_API_BASE}/validate",
            {"license_key": key, "instance_id": instance_id},
        )
    except Exception:
        return apply_grace("offline")
    if _ls_is_active(response):
        ls["validated_at"] = int(now)
        ls["status"] = "active"
        record["ls"] = ls
        email = _ls_email(response)
        if email:
            record["email"] = email
        try:
            save_license(data_dir, record)
        except OSError:
            pass
        return _base_status(
            hwid,
            "paid",
            valid=True,
            reason="ok",
            verified=True,
            type="lemonsqueezy",
            email=record.get("email"),
            activated_at=record.get("activated_at"),
            updates_until=record.get("updates_until"),
            updates_active=True,
        )
    # Reponse definitive de l'API : cle inactive / expiree / desactivee.
    ls["status"] = "inactive"
    record["ls"] = ls
    try:
        save_license(data_dir, record)
    except OSError:
        pass
    return _base_status(
        hwid,
        "paid_unverified",
        valid=False,
        reason="not_active",
        verified=True,
        type="lemonsqueezy",
        email=record.get("email"),
        activated_at=record.get("activated_at"),
        updates_until=record.get("updates_until"),
    )


def license_status(
    data_dir=None,
    *,
    now: int | float | None = None,
    hwid: str | None = None,
    online: bool = True,
    post=None,
) -> dict:
    """Etat de licence courant pour ce poste. Ne leve jamais pour un etat utilisateur."""
    directory = license_data_dir() if data_dir is None else data_dir
    ts = float(time.time() if now is None else now)
    machine = (normalize_key(hwid).upper() if hwid else "") or machine_id()
    try:
        record = load_license(directory)
    except ValueError:
        return _base_status(machine, "invalid", valid=False, reason="corrupt")
    if record is None:
        return _base_status(machine, "none", valid=False, reason="no_license")
    kind = record.get("type")
    if kind == "lemonsqueezy":
        return _status_lemonsqueezy(directory, record, ts, machine, online, post)
    try:
        payload = parse_signed_key(record.get("key"))
    except LicenseKeyError as exc:
        return _base_status(machine, "invalid", valid=False, reason=exc.reason, type=kind)
    if payload.get("t") != kind:
        return _base_status(machine, "invalid", valid=False, reason="invalid_signature", type=kind)
    return _status_signed(record, payload, ts, machine)


def real_mode_allowed(data_dir=None, **kwargs) -> bool:
    return bool(license_status(data_dir, **kwargs).get("valid"))


# --------------------------------------------------------------------------- activation
def activate_key(
    data_dir,
    raw_key: str,
    *,
    now: int | float | None = None,
    hwid: str | None = None,
    online: bool = True,
    post=None,
) -> dict:
    """Active une cle (essai, licence signee ou cle Lemon Squeezy) et l'enregistre.

    Resultat : dict d'etat (comme ``license_status``) enrichi de ``ok`` et ``error``.
    """
    directory = license_data_dir() if data_dir is None else data_dir
    ts = int(time.time() if now is None else now)
    machine = (normalize_key(hwid).upper() if hwid else "") or machine_id()
    key = normalize_key(raw_key)

    def fail(code: str, state: str = "invalid") -> dict:
        result = _base_status(machine, state, valid=False, reason=code)
        result["ok"] = False
        result["error"] = code
        return result

    if not key:
        return fail("empty", state="none")

    try:
        existing = load_license(directory)
    except ValueError:
        existing = None

    # --- Cles signees (essai / licence perenne) ---
    if key.startswith(TRIAL_PREFIX) or key.startswith(LICENSE_PREFIX):
        try:
            payload = parse_signed_key(key)
        except LicenseKeyError as exc:
            return fail(exc.reason)
        kind = payload.get("t")
        bound = payload.get("h")
        if bound and str(bound).upper() != machine:
            return fail("wrong_machine")
        if existing is not None and normalize_key(existing.get("key")) == key:
            if existing.get("bound_hwid") != machine:
                return fail("wrong_machine")
            if existing.get("type") != kind:
                return fail("invalid_signature")
        if kind == "trial" and existing is not None and existing.get("type") == "trial":
            # Un seul essai par poste : re-activer (meme cle ou une autre) ne relance pas le compteur.
            if existing.get("bound_hwid") == machine:
                same = normalize_key(existing.get("key")) == key
                if same:
                    # Meme cle deja activee ici : on renvoie simplement l'etat courant.
                    status = license_status(directory, now=ts, hwid=machine, online=False)
                    status["ok"] = bool(status.get("valid"))
                    status["error"] = "" if status.get("valid") else status.get("reason", "")
                    return status
                return fail("already_activated")
        replay = (
            existing is not None
            and normalize_key(existing.get("key")) == key
            and existing.get("type") == kind
            and existing.get("bound_hwid") == machine
            and isinstance(existing.get("activated_at"), int)
        )
        activated_at = existing["activated_at"] if replay else ts
        record: dict[str, object] = {
            "version": 1,
            "type": kind,
            "key": key,
            "activated_at": activated_at,
            "bound_hwid": machine,
            "expires_at": None,
            "email": payload.get("e"),
            "issued_at": payload.get("i"),
            "updates_until": payload.get("u"),
            "ls": None,
        }
        if kind == "trial":
            expires_at = activated_at + int(payload["d"]) * 86400
            if isinstance(payload.get("x"), int):
                expires_at = min(expires_at, int(payload["x"]))
            record["expires_at"] = expires_at
        save_license(directory, record)
        status = license_status(directory, now=ts, hwid=machine, online=False)
        status["ok"] = bool(status.get("valid"))
        status["error"] = "" if status.get("valid") else status.get("reason", "")
        return status

    # --- Cle Lemon Squeezy (UUID / chaine libre) ---
    if not online:
        return fail("network")
    sender = post or _http_post_json
    try:
        _code, response = sender(
            f"{LS_API_BASE}/activate",
            {"license_key": key, "instance_name": machine},
        )
    except Exception:
        return fail("network", state="none")
    if not _ls_is_active(response):
        status_code = response.get("license_key", {}).get("status") if isinstance(response.get("license_key"), dict) else None
        if status_code in ("inactive", "expired", "disabled"):
            return fail("not_active", state="none")
        return fail("not_active", state="none")
    instance = response.get("instance") if isinstance(response.get("instance"), dict) else {}
    instance_id = instance.get("id")
    if not instance_id or not isinstance(instance_id, (str, int)):
        return fail("not_active", state="none")
    now_ts = int(ts)
    record = {
        "version": 1,
        "type": "lemonsqueezy",
        "key": key,
        "activated_at": now_ts,
        "bound_hwid": machine,
        "expires_at": None,
        "email": _ls_email(response),
        "issued_at": None,
        "updates_until": None,
        "ls": {"instance_id": str(instance_id), "validated_at": now_ts, "status": "active"},
    }
    save_license(directory, record)
    status = license_status(directory, now=now_ts, hwid=machine, online=False)
    status["ok"] = bool(status.get("valid"))
    status["error"] = "" if status.get("valid") else status.get("reason", "")
    return status
