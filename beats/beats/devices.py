"""TVs added from their QR code (0.96.0; the owner, 11 Dec 2026: "scanning it, automatically adds the tv app to beats…
needs to be secure though and only work from LAN").

The Siansa TV app shows a QR code that opens ``/add-tv`` here on the phone, with a claim code the TV made and, after the
``#`` (which a browser never sends), a one-time key it made too. Signed in on this page, you press Add: Siansa Beats
makes the TV a key of its own and seals it with the one-time key (AES-GCM, as the app's own sign-in does). The TV,
asking Siansa Beats for its claim code every few seconds while its code shows, takes it and says it has it. Siansa
Beats never connects to anything itself. A key its TV hasn't confirmed within ten minutes is removed again. Only a hash of each TV's key is
kept; the TVs are listed on the page under Access, each removed on its own. Adding and claiming are taken only from the
home network, and adding only from a browser signed in here (or from any, when the page has no password).
"""

import base64
import ipaddress
import json
import os
import secrets
import threading
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .vault import Vault

KEY_BYTES = 32
CODE_BYTES = 16
NONCE_BYTES = 12
NAME_MAX = 60
CLAIM_SECONDS = 600  # a key not taken by its TV within this is removed again


def home_network(address):
    """Whether ``address`` (a request's) is on a home network: private or this machine, never the internet."""
    try:
        ip = ipaddress.ip_address(str(address or "").strip().strip("[]"))
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback) and not ip.is_unspecified and not ip.is_multicast


def claim_code(text):
    """The TV's claim code from the QR code (16 random bytes, base64url without padding), as given, or None."""
    text = str(text or "").strip()
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        return None
    return text if len(raw) == CODE_BYTES else None


def one_time_key(text):
    """The TV's one-time key from the QR code (32 bytes, base64url without padding), or None."""
    text = str(text or "").strip()
    try:
        key = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        return None
    return key if len(key) == KEY_BYTES else None


def seal(payload, key):
    """``payload`` (a dict) as JSON sealed with ``key``: the nonce, then the ciphertext, as base64url without padding."""
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(key).encrypt(nonce, json.dumps(payload, separators=(",", ":")).encode(), None)
    return base64.urlsafe_b64encode(nonce + sealed).decode().rstrip("=")


def clean_name(name):
    name = " ".join(str(name or "").split())[:NAME_MAX]
    return name or "Siansa TV"


class Devices:
    """The TVs added (setting ``devices``): ``[{"id", "name", "key": its hash, "added"}]``."""

    def __init__(self, store, now=time.time):
        self.store = store
        self.now = now
        self._waiting = {}  # claim code: (the sealed key, its TV's id, until when), kept in memory only
        self._lock = threading.Lock()

    def _all(self):
        return list(self.store.setting("devices") or [])

    def listed(self):
        """For the page: each TV's id, name and when it was added; never its key's hash."""
        return [{"id": d["id"], "name": d["name"], "added": d.get("added")} for d in self._all()]

    def add(self, name):
        """A new TV: ``(its id, its key)``; the key is said this once, only its hash is kept."""
        key, hashed = Vault.new_key()
        device = {"id": secrets.token_hex(4), "name": clean_name(name), "key": hashed, "added": int(time.time())}
        self.store.set_setting("devices", self._all() + [device])
        self.store.event(f"{device['name']} was added (its own key)")
        return device["id"], key

    def remove(self, device_id):
        # A key still waiting for this TV goes too: it would open nothing (Gitar's review of #240).
        with self._lock:
            for code in [c for c, (_, waiting_id, _) in self._waiting.items() if waiting_id == device_id]:
                del self._waiting[code]
        kept = [d for d in self._all() if d["id"] != device_id]
        gone = len(kept) != len(self._all())
        if gone:
            self.store.set_setting("devices", kept)
            self.store.event(f"A TV was removed ({device_id}): its key no longer works")
        return gone

    def check(self, given):
        """Whether ``given`` is one of the TVs' keys."""
        return bool(given) and any(Vault.check_key(given, d.get("key")) for d in self._all())

    def waiting(self, code):
        """Whether a key waits under ``code`` (added already, not yet confirmed by its TV)."""
        self.expire()
        with self._lock:
            return code in self._waiting

    def offer(self, code, sealed, device_id):
        """Keeps ``sealed`` (a TV's key) for the TV with claim ``code`` to take and confirm, for :data:`CLAIM_SECONDS`."""
        self.expire()
        with self._lock:
            replaced = self._waiting.get(code)
            self._waiting[code] = (sealed, device_id, self.now() + CLAIM_SECONDS)
        if replaced and replaced[1] != device_id:  # the same code added again: its earlier key would never be taken
            self.remove(replaced[1])

    def claim(self, code):
        """The sealed key for ``code``, or None while there's none. Given again until the TV confirms it has it
        (:meth:`confirm`), so an answer lost on the way is asked for again (Gitar's review of #240)."""
        self.expire()
        with self._lock:
            found = self._waiting.get(code)
        return found[0] if found else None

    def confirm(self, code):
        """The TV has its key: it isn't kept waiting any more. True when one was waiting."""
        with self._lock:
            return self._waiting.pop(code, None) is not None

    def expire(self):
        """Keys their TV never confirmed: their TVs removed, so no key is left that nobody has."""
        with self._lock:
            gone = [(code, device_id) for code, (_, device_id, until) in self._waiting.items() if until <= self.now()]
            for code, _ in gone:
                del self._waiting[code]
        for _, device_id in gone:
            self.remove(device_id)
