"""Tests du freemium / licence v1.6.0 : Ed25519 signe, essai 14 jours, HWID, Lemon Squeezy, lanceur, mode reel.

Aucun test ne lance l'interface Tk, le vrai serveur, ni un appel reseau reel : la validation
Lemon Squeezy est simulee par un `post` factice et la cle publique editeur est remplacee par
une cle de test locale (la vraie cle privee n'est jamais dans le depot).
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest

from desktop import launcher
from src.core import licensing

TEST_SEED = bytes.fromhex("0f" * 32)
TEST_PUBLIC_HEX = licensing.ed25519_public_key(TEST_SEED).hex()

T0 = 1_790_000_000  # instant de reference pour les tests (horloge explicite partout)
DAY = 86400


@pytest.fixture()
def test_pub(monkeypatch):
    """Remplace la cle publique editeur par la cle de test (revetee en fin de test)."""
    monkeypatch.setattr(licensing, "PUBLIC_KEY_HEX", TEST_PUBLIC_HEX)
    return TEST_PUBLIC_HEX


@pytest.fixture(autouse=True)
def _clean_license_env(monkeypatch):
    for key in ("MSB_LICENSE_DATA_DIR", "MSB_DATA_DIR", "USE_FAKE_BROKER", "MSB_UI_LANG"):
        monkeypatch.delenv(key, raising=False)


def _trial(email="client@exemple.fr", *, hwid=None, now=T0, days=14, grace_days=30) -> str:
    return licensing.issue_key(TEST_SEED, "trial", email, hwid=hwid, days=days, now=now, grace_days=grace_days)


def _full(email="client@exemple.fr", *, hwid=None, now=T0, updates_months=12) -> str:
    return licensing.issue_key(TEST_SEED, "full", email, hwid=hwid, now=now, updates_months=updates_months)


# --------------------------------------------------------------------------- Ed25519 (RFC 8032)
def test_ed25519_matches_rfc8032_vectors():
    # RFC 8032 section 7.1 TEST 1
    seed1 = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    pub1 = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig1 = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
    )
    assert licensing.ed25519_public_key(seed1) == pub1
    assert licensing.ed25519_sign(seed1, b"") == sig1
    assert licensing.ed25519_verify(pub1, b"", sig1) is True
    assert licensing.ed25519_verify(pub1, b"x", sig1) is False
    # RFC 8032 section 7.1 TEST 2
    seed2 = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
    pub2 = bytes.fromhex("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
    assert licensing.ed25519_public_key(seed2) == pub2
    sig2 = licensing.ed25519_sign(seed2, b"\x72")
    assert licensing.ed25519_verify(pub2, b"\x72", sig2) is True
    # signature de mauvaise longueur / point invalide
    assert licensing.ed25519_verify(pub2, b"\x72", b"\x00" * 63) is False
    assert licensing.ed25519_verify(b"\x00" * 32, b"m", sig2) is False


# --------------------------------------------------------------------------- cles signees
def test_issue_parse_and_tamper_trial_key(test_pub):
    key = _trial("Client@Exemple.FR", days=14, grace_days=30)
    assert key.startswith("MSBT1.")
    payload = licensing.parse_signed_key(key)
    assert payload["v"] == 1 and payload["t"] == "trial"
    assert payload["e"] == "client@exemple.fr"
    assert payload["d"] == 14 and payload["i"] == T0
    assert payload["x"] == T0 + (14 + 30) * DAY
    assert payload["h"] is None and payload["u"] is None
    # normalisation : espaces / retours ligne retires
    wrapped = key[:20] + "\n  " + key[20:]
    assert licensing.normalize_key(wrapped) == key
    assert licensing.parse_signed_key(wrapped)["e"] == "client@exemple.fr"
    # alterations
    with pytest.raises(licensing.LicenseKeyError) as exc:
        licensing.parse_signed_key("")
    assert exc.value.reason == "empty"
    with pytest.raises(licensing.LicenseKeyError) as exc:
        licensing.parse_signed_key("MSBT1.pas.une.cle")
    assert exc.value.reason == "format"
    with pytest.raises(licensing.LicenseKeyError) as exc:
        licensing.parse_signed_key("XXXX1." + key[6:])
    assert exc.value.reason == "format"
    body = key[6:]
    p64, s64 = body.split(".")
    tampered_p64 = ("A" if p64[0] != "A" else "B") + p64[1:]
    with pytest.raises(licensing.LicenseKeyError) as exc:
        licensing.parse_signed_key("MSBT1." + tampered_p64 + "." + s64)
    assert exc.value.reason == "invalid_signature"
    # prefixe d'essai sur une charge signee 'full' refusee
    full = _full()
    with pytest.raises(licensing.LicenseKeyError) as exc:
        licensing.parse_signed_key("MSBT1." + full[6:])
    assert exc.value.reason == "invalid_signature"


def test_full_key_is_hwid_bindable_and_updates_window(test_pub):
    key = _full(hwid="abcdef0123456789", updates_months=12)
    assert key.startswith("MSBL1.")
    payload = licensing.parse_signed_key(key)
    assert payload["t"] == "full" and payload["h"] == "ABCDEF0123456789"
    assert payload["d"] is None and payload["x"] is None
    assert payload["u"] == T0 + int(round(12 * 30.4375 * DAY))
    assert payload["u"] > T0 + 364 * DAY
    # 0 mois => mises a jour illimitees
    unlimited = _full(updates_months=0)
    assert licensing.parse_signed_key(unlimited)["u"] is None


def test_issue_key_validation():
    with pytest.raises(ValueError):
        licensing.issue_key(TEST_SEED, "autre", "a@b.fr")
    with pytest.raises(ValueError):
        licensing.issue_key(TEST_SEED, "trial", "sans-arobase")
    with pytest.raises(ValueError):
        licensing.issue_key(b"\x01" * 31, "trial", "a@b.fr")
    with pytest.raises(ValueError):
        licensing.issue_key(TEST_SEED, "trial", "a@b.fr", days=0)


# --------------------------------------------------------------------------- essai / licence
def test_trial_activation_counts_from_activation_not_issue(tmp_path, test_pub):
    key = _trial(now=T0)
    res = licensing.activate_key(tmp_path, key, now=T0 + 5 * DAY, hwid="MACHINE000000001")
    assert res["ok"] is True and res["state"] == "trial" and res["valid"] is True
    assert res["activated_at"] == T0 + 5 * DAY
    assert res["expires_at"] == T0 + (5 + 14) * DAY  # 14 jours a partir de l'activation
    assert res["days_left"] == 14
    # fichier license.json ecrit et relisible
    rec = licensing.load_license(tmp_path)
    assert rec["type"] == "trial" and rec["bound_hwid"] == "MACHINE000000001"
    assert rec["email"] == "client@exemple.fr"
    # 13 jours plus tard : encore valide 1 jour
    st = licensing.license_status(tmp_path, now=T0 + 18 * DAY, hwid="MACHINE000000001")
    assert st["state"] == "trial" and st["valid"] is True and st["days_left"] == 1
    # J+19 : expire (comparaison >= expires_at)
    st = licensing.license_status(tmp_path, now=T0 + 19 * DAY, hwid="MACHINE000000001")
    assert st["state"] == "trial_expired" and st["valid"] is False and st["reason"] == "expired"
    assert licensing.real_mode_allowed(tmp_path, now=T0 + 19 * DAY, hwid="MACHINE000000001") is False


def test_trial_absolute_cap_limits_late_activation(tmp_path, test_pub):
    # essai emis a T0 avec 14 j + grace 30 j => plafond absolu x = T0 + 44 j
    key = _trial(now=T0, days=14, grace_days=30)
    late = T0 + 40 * DAY
    res = licensing.activate_key(tmp_path, key, now=late, hwid="MACHINE000000001")
    assert res["ok"] is True
    assert res["expires_at"] == T0 + 44 * DAY  # borne par x, pas late+14j
    assert res["days_left"] == 4
    st = licensing.license_status(tmp_path, now=T0 + 44 * DAY, hwid="MACHINE000000001")
    assert st["state"] == "trial_expired" and st["valid"] is False


def test_trial_hwid_binding_and_wrong_machine(tmp_path, test_pub):
    key = _trial()
    res = licensing.activate_key(tmp_path, key, now=T0, hwid="AAAAAAAAAAAAAAAA")
    assert res["ok"] is True and res["valid"] is True
    st = licensing.license_status(tmp_path, now=T0 + DAY, hwid="BBBBBBBBBBBBBBBB")
    assert st["state"] == "invalid" and st["valid"] is False and st["reason"] == "wrong_machine"
    # cle pre-liee a un autre poste refusee a l'activation
    bound = _trial(hwid="CCCCCCCCCCCCCCCC")
    res = licensing.activate_key(tmp_path, bound, now=T0, hwid="AAAAAAAAAAAAAAAA")
    assert res["ok"] is False and res["error"] == "wrong_machine"


def test_trial_cannot_be_renewed_on_same_machine(tmp_path, test_pub):
    key1 = _trial(now=T0)
    assert licensing.activate_key(tmp_path, key1, now=T0, hwid="MACHINE000000001")["ok"] is True
    # meme cle re-activee : etat courant, pas de nouveau compteur
    res = licensing.activate_key(tmp_path, key1, now=T0 + 10 * DAY, hwid="MACHINE000000001")
    assert res["ok"] is True and res["activated_at"] == T0
    assert res["expires_at"] == T0 + 14 * DAY and res["days_left"] == 4
    # autre cle d'essai : refusee (un seul essai par poste)
    key2 = _trial(email="autre@exemple.fr", now=T0 + 10 * DAY)
    res = licensing.activate_key(tmp_path, key2, now=T0 + 10 * DAY, hwid="MACHINE000000001")
    assert res["ok"] is False and res["error"] == "already_activated"
    assert licensing.load_license(tmp_path)["key"] == key1
    # apres expiration, l'essai ne peut toujours pas etre relance
    res = licensing.activate_key(tmp_path, key2, now=T0 + 300 * DAY, hwid="MACHINE000000001")
    assert res["ok"] is False and res["error"] == "already_activated"


def test_full_license_activation_and_trial_upgrade(tmp_path, test_pub):
    trial = _trial(now=T0)
    assert licensing.activate_key(tmp_path, trial, now=T0, hwid="MACHINE000000001")["ok"] is True
    full = _full(hwid="MACHINE000000001", now=T0)
    res = licensing.activate_key(tmp_path, full, now=T0 + DAY, hwid="MACHINE000000001")
    assert res["ok"] is True and res["state"] == "full" and res["valid"] is True
    assert res["verified"] is True and res["updates_until"] == T0 + int(round(12 * 30.4375 * DAY))
    assert res["updates_active"] is True and res["type"] == "full"
    # 2 ans plus tard : toujours valide (licence perenne), MAJ non incluses
    st = licensing.license_status(tmp_path, now=T0 + 2 * 365 * DAY, hwid="MACHINE000000001")
    assert st["state"] == "full" and st["valid"] is True and st["updates_active"] is False
    # mauvaise machine
    st = licensing.license_status(tmp_path, now=T0, hwid="MACHINE000000002")
    assert st["valid"] is False and st["reason"] == "wrong_machine"
    # licence full sans limite de MAJ
    tmp2 = tmp_path / "unlimited"
    res = licensing.activate_key(tmp2, _full(updates_months=0), now=T0, hwid="MACHINE000000001")
    assert res["ok"] is True and res["updates_until"] is None and res["updates_active"] is True


def test_activation_error_codes(tmp_path, test_pub):
    assert licensing.activate_key(tmp_path, "", now=T0, hwid="M1")["error"] == "empty"
    assert licensing.activate_key(tmp_path, "MSBT1.abc", now=T0, hwid="M1")["error"] == "format"
    assert licensing.activate_key(tmp_path, "MSBT1.a.b", now=T0, hwid="M1")["error"] in ("invalid_signature", "format")
    key = _trial()
    bad = key[:-2] + ("AA" if not key.endswith("AA") else "BB")
    assert licensing.activate_key(tmp_path, bad, now=T0, hwid="M1")["error"] == "invalid_signature"
    assert not licensing.license_file(tmp_path).exists()


# --------------------------------------------------------------------------- etat local / Lemon Squeezy
def test_license_status_without_and_with_corrupt_file(tmp_path):
    st = licensing.license_status(tmp_path, now=T0, hwid="M1")
    assert st["state"] == "none" and st["valid"] is False and st["reason"] == "no_license"
    assert set(st) == {
        "state", "valid", "type", "email", "activated_at", "expires_at", "days_left",
        "updates_until", "updates_active", "verified", "reason", "hwid",
    }
    (tmp_path / "license.json").write_text("{pas du json", encoding="utf-8")
    st = licensing.license_status(tmp_path, now=T0, hwid="M1")
    assert st["state"] == "invalid" and st["valid"] is False and st["reason"] == "corrupt"
    (tmp_path / "license.json").write_text(json.dumps({"version": 2, "type": "trial"}), encoding="utf-8")
    assert licensing.license_status(tmp_path, now=T0, hwid="M1")["reason"] == "corrupt"


def test_license_data_dir_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("MSB_DATA_DIR", str(tmp_path / "data"))
    assert licensing.license_data_dir() == tmp_path / "data"
    monkeypatch.setenv("MSB_LICENSE_DATA_DIR", str(tmp_path / "lic"))
    assert licensing.license_data_dir() == tmp_path / "lic"
    monkeypatch.delenv("MSB_LICENSE_DATA_DIR")
    monkeypatch.delenv("MSB_DATA_DIR")
    assert licensing.license_data_dir() == Path.cwd()


def _ls_active_response(email="acheteur@exemple.fr", instance_id="inst-123"):
    return {
        "valid": True,
        "license_key": {"status": "active", "customer_email": email},
        "instance": {"id": instance_id},
    }


def test_lemonsqueezy_activate_validate_offline_grace(tmp_path):
    calls = []

    def post(url, payload):
        calls.append((url, dict(payload)))
        if url.endswith("/activate"):
            return 200, _ls_active_response()
        if url.endswith("/validate"):
            return 200, _ls_active_response()
        raise AssertionError(url)

    key = "12345678-ABCD-EF00-1234-567890ABCDEF"
    res = licensing.activate_key(tmp_path, key, now=T0, hwid="MACHINE000000001", post=post)
    assert res["ok"] is True and res["state"] == "paid" and res["valid"] is True
    assert res["type"] == "lemonsqueezy" and res["verified"] is False
    assert calls[0][0].endswith("/activate")
    assert calls[0][1] == {"license_key": key, "instance_name": "MACHINE000000001"}
    rec = licensing.load_license(tmp_path)
    assert rec["type"] == "lemonsqueezy" and rec["ls"]["instance_id"] == "inst-123"
    assert rec["email"] == "acheteur@exemple.fr" and rec["ls"]["validated_at"] == T0
    # validation en ligne OK : rafraichit validated_at et passe verified=True
    st = licensing.license_status(tmp_path, now=T0 + 2 * DAY, hwid="MACHINE000000001", post=post)
    assert st["state"] == "paid" and st["valid"] is True and st["verified"] is True
    assert calls[-1][0].endswith("/validate")
    assert calls[-1][1] == {"license_key": key, "instance_id": "inst-123"}
    assert licensing.load_license(tmp_path)["ls"]["validated_at"] == T0 + 2 * DAY
    # hors-ligne dans la tolerance de 5 jours apres derniere validation : valide non verifie
    st = licensing.license_status(tmp_path, now=T0 + 2 * DAY + 4 * DAY, hwid="MACHINE000000001", online=False)
    assert st["state"] == "paid" and st["valid"] is True and st["verified"] is False and st["reason"] == "offline"
    # hors-ligne au-dela de la tolerance : refuse
    st = licensing.license_status(tmp_path, now=T0 + 2 * DAY + 6 * DAY, hwid="MACHINE000000001", online=False)
    assert st["state"] == "paid_unverified" and st["valid"] is False and st["reason"] == "offline"
    # erreur reseau pendant la periode de tolerance : on garde la tolerance
    def boom(url, payload):
        raise OSError("pas de reseau")

    st = licensing.license_status(tmp_path, now=T0 + 2 * DAY + DAY, hwid="MACHINE000000001", post=boom)
    assert st["state"] == "paid" and st["valid"] is True and st["reason"] == "offline"
    # reponse API definitivement inactive : refuse immediatement
    def inactive(url, payload):
        return 200, {"valid": False, "license_key": {"status": "expired"}}

    st = licensing.license_status(tmp_path, now=T0 + 2 * DAY + DAY, hwid="MACHINE000000001", post=inactive)
    assert st["state"] == "paid_unverified" and st["valid"] is False and st["reason"] == "not_active"
    assert licensing.load_license(tmp_path)["ls"]["status"] == "inactive"


def test_lemonsqueezy_activation_failures(tmp_path):
    assert licensing.activate_key(tmp_path, "cle-uuid", now=T0, hwid="M1", online=False)["error"] == "network"

    def boom(url, payload):
        raise OSError("down")

    res = licensing.activate_key(tmp_path, "cle-uuid", now=T0, hwid="M1", post=boom)
    assert res["ok"] is False and res["error"] == "network" and res["state"] == "none"
    assert not licensing.license_file(tmp_path).exists()

    def inactive(url, payload):
        return 200, {"valid": False, "license_key": {"status": "inactive"}}

    res = licensing.activate_key(tmp_path, "cle-uuid", now=T0, hwid="M1", post=inactive)
    assert res["ok"] is False and res["error"] == "not_active"

    def no_instance(url, payload):
        return 200, {"valid": True, "license_key": {"status": "active"}}

    res = licensing.activate_key(tmp_path, "cle-uuid", now=T0, hwid="M1", post=no_instance)
    assert res["ok"] is False and res["error"] == "not_active"


def test_http_post_json_mocked(monkeypatch):
    # 200 JSON
    class _Resp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["url"] = req.full_url
        seen["timeout"] = timeout
        seen["body"] = json.loads(req.data.decode("utf-8"))
        seen["method"] = req.get_method()
        return _Resp(b'{"valid": true}')

    monkeypatch.setattr(licensing.urllib.request, "urlopen", fake_urlopen)
    code, data = licensing._http_post_json("https://exemple.test/validate", {"a": 1})
    assert (code, data) == (200, {"valid": True})
    assert seen == {
        "url": "https://exemple.test/validate",
        "timeout": licensing.LS_HTTP_TIMEOUT_S,
        "body": {"a": 1},
        "method": "POST",
    }

    # HTTPError porteur d'un corps JSON (ex: 404 cle inconnue) => renvoye tel quel
    def fake_http_error(req, timeout=None):
        raise licensing.urllib.error.HTTPError(
            req.full_url, 404, "Not Found", {}, io.BytesIO(b'{"valid": false, "error": "not_found"}')
        )

    monkeypatch.setattr(licensing.urllib.request, "urlopen", fake_http_error)
    code, data = licensing._http_post_json("https://exemple.test/validate", {})
    assert code == 404 and data["error"] == "not_found"

    # panne reseau => LicenseNetworkError
    def fake_url_error(req, timeout=None):
        raise licensing.urllib.error.URLError("dns")

    monkeypatch.setattr(licensing.urllib.request, "urlopen", fake_url_error)
    with pytest.raises(licensing.LicenseNetworkError):
        licensing._http_post_json("https://exemple.test/validate", {})


def test_machine_id_format_and_env():
    hwid = licensing.machine_id()
    assert len(hwid) == 16 and hwid == hwid.upper()
    assert all(c in "0123456789ABCDEF" for c in hwid)
    assert hwid == licensing.machine_id()


# --------------------------------------------------------------------------- lanceur : helpers
def test_launcher_translations_include_license_keys_with_parity():
    fr = launcher.TRANSLATIONS["fr"]
    en = launcher.TRANSLATIONS["en"]
    assert set(fr) == set(en)
    new_keys = [
        "lic_title", "lic_head", "lic_intro", "lic_hwid_label", "lic_key_label",
        "lic_btn_activate", "lic_btn_trial", "lic_btn_buy", "lic_btn_close",
        "lic_activating", "lic_activated_title", "lic_activated_ok", "lic_mail_opened",
        "lic_mail_failed", "lic_err_empty", "lic_err_invalid_signature", "lic_err_invalid_format",
        "lic_err_wrong_machine", "lic_err_not_active", "lic_err_already_activated",
        "lic_err_network", "lic_err_generic", "lic_state_none", "lic_state_trial",
        "lic_state_trial_expired", "lic_state_full", "lic_state_full_unlimited",
        "lic_state_paid", "lic_state_paid_unverified", "lic_state_invalid", "lic_tip",
        "mode_real_sub_locked", "chip_trial",
    ]
    for key in new_keys:
        assert key in fr and key in en, key
        assert fr[key].strip() and en[key].strip(), key
    assert fr["lic_hwid_label"].format(hwid="X") == "Identifiant machine (HWID) : X"
    assert en["lic_hwid_label"].format(hwid="X") == "Machine ID (HWID): X"
    assert "{" not in fr["lic_state_trial"].replace("{days}", "")
    assert "{" not in en["lic_state_trial"].replace("{days}", "")
    assert "59" in fr["lic_btn_buy"] and "59" in en["lic_btn_buy"]
    assert "14" in fr["lic_btn_trial"] and "14" in en["lic_btn_trial"]
    # parite des placeholders pour toutes les entrees
    import re

    for key in fr:
        ph_fr = set(re.findall(r"\{(\w+)\}", fr[key]))
        ph_en = set(re.findall(r"\{(\w+)\}", en[key]))
        assert ph_fr == ph_en, (key, ph_fr, ph_en)
    assert "key" in launcher._ICONS and launcher._ICONS["key"]["arcs"]
    for code in ("empty", "format", "invalid_signature", "wrong_machine", "not_active", "already_activated", "network"):
        assert code in launcher.LICENSE_ERROR_KEYS
    assert launcher.license_error_text("fr", "inconnu") == fr["lic_err_generic"]
    assert launcher.license_error_text("en", "wrong_machine") == en["lic_err_wrong_machine"]


def test_license_state_text_variants():
    assert launcher.license_state_text(None, "fr") == launcher.TRANSLATIONS["fr"]["lic_state_none"]
    assert launcher.license_state_text({"state": "none"}, "en") == launcher.TRANSLATIONS["en"]["lic_state_none"]
    assert launcher.license_state_text({"state": "trial", "days_left": 5}, "fr") == "Essai actif · 5 j restants — gérer"
    assert launcher.license_state_text({"state": "trial", "days_left": 0}, "en") == "Trial active · 1 d left — manage"
    assert launcher.license_state_text({"state": "trial_expired"}, "fr") == "Essai terminé — acheter la licence 59 €"
    until = T0
    txt_fr = launcher.license_state_text({"state": "full", "updates_until": until}, "fr")
    assert txt_fr.startswith("Licence active · MAJ jusqu'au ") and txt_fr.endswith(" — détails")
    txt_en = launcher.license_state_text({"state": "full", "updates_until": until}, "en")
    assert txt_en.startswith("License active · updates until ") and txt_en.endswith(" — details")
    assert launcher.license_state_text({"state": "full", "updates_until": None}, "fr") == launcher.TRANSLATIONS["fr"]["lic_state_full_unlimited"]
    assert launcher.license_state_text({"state": "paid"}, "en") == launcher.TRANSLATIONS["en"]["lic_state_paid"]
    assert launcher.license_state_text({"state": "paid_unverified"}, "fr") == launcher.TRANSLATIONS["fr"]["lic_state_paid_unverified"]
    assert launcher.license_state_text({"state": "invalid"}, "en") == launcher.TRANSLATIONS["en"]["lic_state_invalid"]
    assert launcher.license_state_text("pas un dict", "fr") == launcher.TRANSLATIONS["fr"]["lic_state_none"]
    assert launcher.format_license_date(until, "en").count("-") == 2
    assert launcher.format_license_date(until, "fr").count("/") == 2
    assert launcher.format_license_date("pas un ts", "fr") == "—"


def test_mailto_builders():
    trial_fr = launcher.build_trial_mailto("ABCDEF0123456789", "fr")
    assert trial_fr.startswith("mailto:anoirqotbi87@gmail.com?subject=")
    assert "&body=" in trial_fr
    assert " " not in trial_fr.split("?subject=", 1)[1].split("&body=")[0]  # sujet encode
    q = urllib.parse.parse_qs(urllib.parse.urlparse(trial_fr).query)
    assert "Demande d'essai 14 jours" in q["subject"][0]
    assert "ABCDEF0123456789" in q["body"][0]
    assert "Version : 1.6.0" in q["body"][0] and "Langue : FR" in q["body"][0]
    trial_en = launcher.build_trial_mailto("ABCDEF0123456789", "en")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(trial_en).query)
    assert "14-day trial request" in q["subject"][0]
    assert "Machine ID (HWID): ABCDEF0123456789" in q["body"][0] and "Language: EN" in q["body"][0]
    # HWID absent : ne fait pas echouer
    q = urllib.parse.parse_qs(urllib.parse.urlparse(launcher.build_trial_mailto("", "fr")).query)
    assert "(non disponible)" in q["body"][0]
    buy_fr = launcher.build_buy_mailto("ABCDEF0123456789", "fr")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(buy_fr).query)
    assert "Achat licence MarketSuperBot" in q["subject"][0] and "59" in q["subject"][0]
    assert "59 €" in q["body"][0] and "achat unique" in q["body"][0]
    assert "ABCDEF0123456789" in q["body"][0] and "Version : 1.6.0" in q["body"][0]
    buy_en = launcher.build_buy_mailto("ABCDEF0123456789", "en")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(buy_en).query)
    assert "€59" in q["subject"][0] and "one-time payment" in q["body"][0]
    for url in (trial_fr, trial_en, buy_fr, buy_en):
        assert "\n" not in url and "\r" not in url and " " not in url


def test_headless_real_blocked_message_fr_en():
    status = {"state": "none", "reason": "no_license", "valid": False}
    fr = launcher.headless_real_blocked_message("fr", status)
    assert fr.startswith("LICENCE REQUISE") and "état : none" in fr and "raison : no_license" in fr
    assert "--mode simulation" in fr and "59 €" in fr
    en = launcher.headless_real_blocked_message("en", status)
    assert en.startswith("LICENSE REQUIRED") and "state: none" in en and "reason: no_license" in en
    assert "--mode simulation" in en and "€59" in en
    assert launcher.headless_real_blocked_message("fr", None).startswith("LICENCE REQUISE")


# --------------------------------------------------------------------------- lanceur : CLI
def _run_cli(argv, monkeypatch):
    out = io.StringIO()

    def fake_print(*parts, **kwargs):
        out.write(" ".join(str(p) for p in parts) + "\n")

    monkeypatch.setattr(launcher, "_safe_print", fake_print)
    rc = launcher.main(argv)
    return rc, out.getvalue()


def test_cli_hwid_and_license_status(tmp_path, monkeypatch):
    rc, out = _run_cli(["--hwid", "--data-dir", str(tmp_path / "data")], monkeypatch)
    assert rc == 0
    payload = json.loads(out)
    assert payload["version"] == "1.6.0" and payload["hwid"] == licensing.machine_id()
    assert payload["app"] == launcher.APP_NAME
    rc, out = _run_cli(["--license-status", "--offline", "--data-dir", str(tmp_path / "data")], monkeypatch)
    assert rc == 0
    status = json.loads(out)
    assert status["state"] == "none" and status["valid"] is False and status["reason"] == "no_license"


def test_cli_activate_key_trial_full_and_already_activated(tmp_path, test_pub, monkeypatch):
    data = str(tmp_path / "data")
    import time as _time

    real_now = int(_time.time())
    tkey = _trial(now=real_now)
    rc, out = _run_cli(["--activate-key", tkey, "--offline", "--data-dir", data], monkeypatch)
    assert rc == 0, out
    res = json.loads(out)
    assert res["ok"] is True and res["state"] == "trial" and res["valid"] is True
    assert res["hwid"] == licensing.machine_id()
    rc, out = _run_cli(["--license-status", "--offline", "--data-dir", data], monkeypatch)
    assert rc == 0 and json.loads(out)["state"] == "trial"
    # autre cle d'essai refusee
    rc, out = _run_cli(["--activate-key", _trial(email="b@exemple.fr", now=real_now), "--offline", "--data-dir", data], monkeypatch)
    assert rc == 1 and json.loads(out)["error"] == "already_activated"
    # cle invalide refusee
    rc, out = _run_cli(["--activate-key", "MSBT1.xxx.yyy", "--offline", "--data-dir", data], monkeypatch)
    assert rc == 1 and json.loads(out)["ok"] is False
    # licence perenne : remplace l'essai
    rc, out = _run_cli(["--activate-key", _full(now=T0, updates_months=12), "--offline", "--data-dir", data], monkeypatch)
    assert rc == 0
    res = json.loads(out)
    assert res["ok"] is True and res["state"] == "full" and res["valid"] is True
    assert (tmp_path / "data" / "license.json").is_file()


def test_check_payload_includes_hwid_and_license(tmp_path, monkeypatch):
    import os as _os

    monkeypatch.delenv("MSB_FRONTEND_DIR", raising=False)
    monkeypatch.chdir(_os.getcwd())
    out = tmp_path / "check.json"
    rc = launcher.main(["--check", "--data-dir", str(tmp_path / "data"), "--check-json", str(out)])
    assert rc in (0, 1)  # le bundle frontend peut manquer en test, seul le contenu compte
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["version"] == "1.6.0"
    assert payload["hwid"] == licensing.machine_id()
    assert payload["license"]["state"] == "none" and payload["license"]["valid"] is False


def test_run_headless_real_is_refused_without_license(tmp_path, monkeypatch):
    calls = []

    def forbid(*a, **k):
        calls.append(a)
        raise AssertionError("_configure_environment ne doit pas etre appele quand le mode reel est refuse")

    monkeypatch.setattr(launcher, "_configure_environment", forbid)
    printed = []
    monkeypatch.setattr(launcher, "_safe_print", lambda *p, **k: printed.append(" ".join(str(x) for x in p)))
    monkeypatch.setattr(launcher, "_setup_logging", lambda *a, **k: None)
    args = argparse.Namespace(mode="real", lang="fr", port=8799)
    rc = launcher._run_headless(tmp_path, args)
    assert rc == 3
    assert calls == []
    assert printed and printed[0].startswith("LICENCE REQUISE")
    args = argparse.Namespace(mode="real", lang="en", port=8799)
    rc = launcher._run_headless(tmp_path, args)
    assert rc == 3 and printed[-1].startswith("LICENSE REQUIRED")


def test_run_headless_real_expired_trial_is_refused(tmp_path, test_pub, monkeypatch):
    key = _trial(now=T0, days=14)
    res = licensing.activate_key(tmp_path, key, now=T0, hwid=licensing.machine_id())
    assert res["ok"] is True
    # license.json avec un essai expire
    rec = licensing.load_license(tmp_path)
    rec["activated_at"] = T0 - 100 * DAY
    rec["expires_at"] = T0 - 86 * DAY
    licensing.save_license(tmp_path, rec)
    monkeypatch.setattr(launcher, "_configure_environment", lambda *a, **k: (_ for _ in ()).throw(AssertionError("interdit")))
    printed = []
    monkeypatch.setattr(launcher, "_safe_print", lambda *p, **k: printed.append(" ".join(str(x) for x in p)))
    monkeypatch.setattr(launcher, "_setup_logging", lambda *a, **k: None)
    rc = launcher._run_headless(tmp_path, argparse.Namespace(mode="real", lang="fr", port=8799))
    assert rc == 3 and "trial_expired" in printed[0]


def test_gui_invariants_preserved_after_license_dialog():
    import inspect

    src = inspect.getsource(launcher._run_gui)
    assert "tk.Toplevel" in src and "open_license_dialog" in src
    assert "tk.Frame" not in src and "tk.Button" not in src
    assert src.count("start_mode(") == 3
    assert '"mode": None' in src


# --------------------------------------------------------------------------- mode reel verrouille (src.main)
def _settings(**kw):
    base = dict(dry_run=True, use_paper_broker=False, use_fake_broker=False)
    base.update(kw)
    return SimpleNamespace(**base)


def test_enforce_real_mode_license_allows_simulation_and_fake(tmp_path, monkeypatch):
    from src.main import enforce_real_mode_license

    monkeypatch.setenv("MSB_LICENSE_DATA_DIR", str(tmp_path))
    # simulation : toujours libre
    assert enforce_real_mode_license(_settings(dry_run=True)) is None
    # broker papier / factice : libre meme sans licence
    assert enforce_real_mode_license(_settings(dry_run=False, use_paper_broker=True)) is None
    assert enforce_real_mode_license(_settings(dry_run=False, use_fake_broker=True)) is None
    monkeypatch.setenv("USE_FAKE_BROKER", "true")
    assert enforce_real_mode_license(_settings(dry_run=False)) is None
    monkeypatch.delenv("USE_FAKE_BROKER")


def test_enforce_real_mode_license_blocks_and_unlocks(tmp_path, test_pub, monkeypatch):
    from src.main import enforce_real_mode_license

    monkeypatch.setenv("MSB_LICENSE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("USE_FAKE_BROKER", "0")
    with pytest.raises(RuntimeError) as exc:
        enforce_real_mode_license(_settings(dry_run=False))
    assert "Licence MarketSuperBot requise" in str(exc.value) and "no_license" in str(exc.value)
    # essai valide dans le dossier de licence : debloque
    res = licensing.activate_key(tmp_path, _trial(now=int(__import__("time").time())), hwid=licensing.machine_id())
    assert res["ok"] is True
    assert enforce_real_mode_license(_settings(dry_run=False)) is None
    # licence perenne pre-liee : debloque aussi
    licensing.clear_license(tmp_path)
    full = _full(hwid=licensing.machine_id(), now=int(__import__("time").time()))
    assert licensing.activate_key(tmp_path, full, hwid=licensing.machine_id())["ok"] is True
    assert enforce_real_mode_license(_settings(dry_run=False)) is None
    # fichier corrompu : bloque
    (tmp_path / "license.json").write_text("{corrompu", encoding="utf-8")
    with pytest.raises(RuntimeError):
        enforce_real_mode_license(_settings(dry_run=False))


def test_amain_calls_enforce_before_orchestrator():
    import inspect
    from src import main as main_mod

    src = inspect.getsource(main_mod.amain)
    assert "enforce_real_mode_license(s)" in src
    assert src.index("enforce_real_mode_license(s)") < src.index("BotOrchestrator(")


def test_smoke_real_mode_blocks_via_main_guard(tmp_path, test_pub, monkeypatch):
    """Mode reel sans licence : le garde-fou leve RuntimeError, la simulation reste libre."""
    from src.main import enforce_real_mode_license

    monkeypatch.setenv("MSB_LICENSE_DATA_DIR", str(tmp_path / "lic"))
    monkeypatch.setenv("USE_FAKE_BROKER", "0")
    with pytest.raises(RuntimeError):
        enforce_real_mode_license(_settings(dry_run=False))
