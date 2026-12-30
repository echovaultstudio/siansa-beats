"""Devices with a key of their own (0.96, 0.97): a TV scans a code and is added, from the LAN only and securely; every device added with a key is
listed as connected, and its access can be taken away.

A Siansa TV shows a QR code, and the phone app has a button, that open ``/add-tv`` here with a claim code and the
device's **public** key (an EC P-256 point the device made for this one code; its private half never leaves it). Signed
in on this page you press Add: Siansa Beats makes the device a key of its own and encrypts it to that public key (an
ephemeral ECDH key, HKDF-SHA256, AES-GCM). The device, asking for its claim code every few seconds, takes it and opens
it with its private key, then says it has it, signing that request with the new key itself. So nothing that crosses
the network can be used by anyone listening: the public key, the claim code and the sealed key are no good without
the device's private key, and only the device itself can confirm. The device and this page show the same six-digit
check number, worked out from the public key, so a request changed on the way doesn't match. A key its device hasn't
confirmed within ten minutes is removed again.

A phone already added may add a TV itself, with its own key (0.98: Siansa Beats connects by itself when the TV is
set up from the phone): the phone scanned the TV's code and got the TV's claim code and
public key sealed by the TV, so it vouches for that TV. Only a phone's key can, only for a TV, only from the home
network; the TV is listed as added by that phone, and its key lasts only as long as the phone's: removing the phone
removes the TVs it added (Gitar's review of #242: a phone's key mustn't make keys that outlive it). An app's key, a
TV's key and the shared key can't add anything.

A key made on the page for an app (Setup › Access) is a device too, named when it's made. Each device is listed with
when it was last used and by what, and removed on its own. Only a hash of each key is kept. Adding and claiming are
taken only from the home network, and adding only from a browser signed in here (or from any, when the page has no
password).
"""

import base64
import hashlib
import ipaddress
import json
import os
import secrets
import threading
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import log
from .vault import Vault

_log = log.get("devices")

CODE_BYTES = 16
NONCE_BYTES = 12
NAME_MAX = 60
CLAIM_SECONDS = 600  # a key not confirmed by its device within this is removed again
SEEN_EVERY = 60  # seconds: how often a device's last use is written down
KDF_INFO = b"siansa-beats-device-key"
KINDS = ("tv", "phone", "app")


def home_network(address):
    """Whether ``address`` (a request's) is on a home network: private or this machine, never the internet."""
    try:
        ip = ipaddress.ip_address(str(address or "").strip().strip("[]"))
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback) and not ip.is_unspecified and not ip.is_multicast


def _unb64(text):
    text = str(text or "").strip()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def claim_code(text):
    """The device's claim code (16 random bytes, base64url without padding), as given, or None."""
    try:
        raw = _unb64(text)
    except (ValueError, TypeError):
        return None
    return str(text).strip() if len(raw) == CODE_BYTES else None


def public_key(text):
    """The device's public key from its code (an uncompressed P-256 point, base64url), or None when it isn't one."""
    try:
        raw = _unb64(text)
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
    except (ValueError, TypeError):
        return None
    return raw if raw[:1] == b"\x04" and key else None


def check_number(raw_public_key):
    """The six digits the device and this page both show for ``raw_public_key``: "482 913"."""
    number = int.from_bytes(hashlib.sha256(raw_public_key).digest()[:4], "big") % 1_000_000
    digits = f"{number:06d}"
    return f"{digits[:3]} {digits[3:]}"


def _box_key(shared):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=KDF_INFO).derive(shared)


def seal_for(raw_public_key, payload):
    """``payload`` (a dict) encrypted to the device's public key: ``{"epk", "sealed"}``, the ephemeral public key and
    the nonce then the ciphertext, each base64url. Only the device's private key opens it."""
    theirs = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw_public_key)
    mine = ec.generate_private_key(ec.SECP256R1())
    box = _box_key(mine.exchange(ec.ECDH(), theirs))
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(box).encrypt(nonce, json.dumps(payload, separators=(",", ":")).encode(), None)
    epk = mine.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return {"epk": _b64(epk), "sealed": _b64(nonce + sealed)}


def open_sealed(private_key, answer):
    """What :func:`seal_for` sealed, with the device's ``private_key``: the device's side, for the tests."""
    theirs = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _unb64(answer["epk"]))
    raw = _unb64(answer["sealed"])
    return json.loads(AESGCM(_box_key(private_key.exchange(ec.ECDH(), theirs))).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], None))


def clean_name(name, kind="tv"):
    name = " ".join(str(name or "").split())[:NAME_MAX]
    return name or {"tv": "Siansa TV", "phone": "Siansa", "app": "An app"}.get(kind, "A device")


def clean_kind(kind):
    return kind if kind in KINDS else "tv"


class Devices:
    """The devices with a key of their own (setting ``devices``): ``[{"id", "name", "kind", "key": its hash, "added",
    "used", "by"}]``."""

    def __init__(self, store, now=time.time):
        self.store = store
        self.now = now
        self._waiting = {}  # claim code: (the sealed key, its device's id, until when), kept in memory only
        # One lock for the waiting keys and every change to the devices list, read to write, so two requests at once
        # never write back a stale list (Gitar's review of #241: a key removed could come back). Re-entrant, as
        # offer and expire remove a device while holding it.
        self._lock = threading.RLock()
        self._seen = {}  # device id: when its last use was written down
        self._seen_lock = threading.Lock()  # for _seen alone: never held while the database is waited for

    def _all(self):
        return list(self.store.setting("devices") or [])

    def listed(self):
        """For the page: each device's id, name, kind, when it was added (and by which phone, 0.98), last used and by
        what; never its key's hash."""
        return [{"id": d["id"], "name": d["name"], "kind": d.get("kind", "tv"), "added": d.get("added"),
                 "used": d.get("used"), "by": d.get("by", ""), "added_by": d.get("added_by", ""),
                 "added_by_id": d.get("added_by_id", "")} for d in self._all()]

    def kind_of(self, device_id):
        """A device's kind ("tv", "phone" or "app"), or None when there's no such device."""
        return next((d.get("kind", "tv") for d in self._all() if d["id"] == device_id), None)

    def name_of(self, device_id):
        return next((d["name"] for d in self._all() if d["id"] == device_id), "")

    def add(self, name, kind="tv", added_by=None):
        """A new device: ``(its id, its key)``; the key is said this once, only its hash is kept. ``added_by`` is the id
        of the phone that added it (0.98), when one did: it's then removed with that phone."""
        kind = clean_kind(kind)
        key, hashed = Vault.new_key()
        device = {"id": secrets.token_hex(4), "name": clean_name(name, kind), "kind": kind, "key": hashed,
                  "added": int(self.now())}
        by = self.name_of(added_by) if added_by else ""
        if added_by:
            device["added_by"], device["added_by_id"] = by, added_by
        with self._lock:
            self.store.set_setting("devices", self._all() + [device])
        self.store.event(f"{device['name']} was given a key of its own" + (f", added by {by}" if by else ""))
        return device["id"], key

    def remove(self, device_id):
        """Removes a device, and the TVs a phone added with it (0.98): their keys last only as long as the phone's."""
        with self._lock:
            devices = self._all()
            going = {device_id} | {d["id"] for d in devices if d.get("added_by_id") == device_id}
            # A key still waiting for these devices goes too: it would open nothing (Gitar's review of #240).
            for code in [c for c, (_, waiting_id, _) in self._waiting.items() if waiting_id in going]:
                del self._waiting[code]
            kept = [d for d in devices if d["id"] not in going]
            gone = device_id in {d["id"] for d in devices}
            if gone:
                self.store.set_setting("devices", kept)
                for each in going:
                    self._seen.pop(each, None)
        if gone:
            others = len(going) - 1
            self.store.event(f"A device's key was removed ({device_id}): it no longer works"
                             + (f", nor do the {others} TV{'s' if others != 1 else ''} it added" if others else ""))
        return gone

    def find(self, given):
        """The id of the device whose key ``given`` is, or None."""
        if not given:
            return None
        return next((d["id"] for d in self._all() if Vault.check_key(given, d.get("key"))), None)

    def check(self, given):
        """Whether ``given`` is one of the devices' keys."""
        return self.find(given) is not None

    def seen(self, device_id, by):
        """A device's key was used just now, by ``by`` (the app and phone its request named): written down at most
        once a minute, so the page can say when each was last used. Behind the request (1.9.1): with the database busy
        writing, a phone's first request waited for it, and every other one of that phone behind that one. The thread
        that writes it, or None when there's nothing to write yet."""
        now = self.now()
        with self._seen_lock:
            if now - self._seen.get(device_id, 0) < SEEN_EVERY:
                return None
            self._seen[device_id] = now
        thread = threading.Thread(target=self._write_seen, args=(device_id, now, by), name="device-seen", daemon=True)
        thread.start()
        return thread

    def _write_seen(self, device_id, now, by):
        try:
            with self._lock:
                devices = self._all()
                found = next((d for d in devices if d["id"] == device_id), None)
                if found is None:  # removed meanwhile: nothing to write, and nothing written back
                    return
                if self._seen.get(device_id, now) > now:  # held up until a later use came: that one is written
                    return
                found["used"], found["by"] = int(now), str(by or "")[:120]
                # Not a change to anything counted: the counts kept for the page and the apps stay right.
                self.store.set_setting("devices", devices, counted=False)
        except Exception:  # said again at its next use
            _log.exception("When a device's key was last used couldn't be written down")

    def waiting(self, code):
        """Whether a key waits under ``code`` (added already, not yet confirmed by its device)."""
        self.expire()
        with self._lock:
            return code in self._waiting

    def offer(self, code, sealed, device_id):
        """Keeps ``sealed`` (a device's key) for the device with claim ``code`` to take and confirm, for
        :data:`CLAIM_SECONDS`."""
        self.expire()
        with self._lock:
            replaced = self._waiting.get(code)
            self._waiting[code] = (sealed, device_id, self.now() + CLAIM_SECONDS)
        if replaced and replaced[1] != device_id:  # the same code added again: its earlier key would never be taken
            self.remove(replaced[1])

    def claim(self, code):
        """The sealed key for ``code``, or None while there's none. Given again until the device confirms it has it
        (:meth:`confirm`), so an answer lost on the way is asked for again (Gitar's review of #240). It's no good to
        anyone without the device's private key."""
        self.expire()
        with self._lock:
            found = self._waiting.get(code)
        return found[0] if found else None

    def confirm(self, code, given):
        """The device has its key, as shown by ``given`` being that key: it isn't kept waiting any more. True when one
        was waiting for that very key; anyone else can't confirm in the device's place (0.97)."""
        with self._lock:
            found = self._waiting.get(code)
        if not found or self.find(given) != found[1]:
            return False
        with self._lock:
            self._waiting.pop(code, None)
        return True

    def expire(self):
        """Keys their device never confirmed: their devices removed, so no key is left that nobody has."""
        with self._lock:
            gone = [(code, device_id) for code, (_, device_id, until) in self._waiting.items() if until <= self.now()]
            for code, _ in gone:
                del self._waiting[code]
        for _, device_id in gone:
            self.remove(device_id)
