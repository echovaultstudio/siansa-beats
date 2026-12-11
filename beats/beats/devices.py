"""TVs added to Siansa Beats from their QR code (0.96.0; the owner, 11 Dec 2026: "scanning it, automatically adds the tv
app to beats… needs to be secure though and only work from LAN").

The Siansa TV app shows a QR code that opens ``/add-tv`` here on the phone, with the TV's address on the home network
and, after the ``#`` (which a browser never sends), a one-time key the TV made. Signed in on this page, you press Add:
Siansa Beats makes the TV a key of its own, seals it with the TV's one-time key (AES-GCM, as the app's own sign-in
does) and sends it to the TV. Only a hash of each TV's key is kept here; the TVs are listed on the page under Access,
each one removed on its own. Adding a TV is taken only from the home network, and only from a browser signed in here
(or from any, when the page has no password).
"""

import base64
import ipaddress
import json
import os
import secrets
import time
import urllib.error
import urllib.request

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .vault import Vault

KEY_BYTES = 32
NONCE_BYTES = 12
NAME_MAX = 60
TV_PATH = "/beats"  # where the TV takes its key (the app's PairingServer)
SEND_TIMEOUT = 8


def home_network(address):
    """Whether ``address`` (a request's) is on a home network: private or this machine, never the internet."""
    try:
        ip = ipaddress.ip_address(str(address or "").strip().strip("[]"))
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback) and not ip.is_unspecified and not ip.is_multicast


def tv_address(text):
    """``"192.168.1.20:8123"`` when ``text`` is a private IPv4 address and a port, else None: the TV is only ever
    reached on the home network, so a QR code from anywhere else can't send a key out."""
    host, _, port = str(text or "").strip().rpartition(":")
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        return None
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        return None
    if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
        return None
    return f"{ip}:{int(port)}"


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

    def __init__(self, store):
        self.store = store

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
        kept = [d for d in self._all() if d["id"] != device_id]
        gone = len(kept) != len(self._all())
        if gone:
            self.store.set_setting("devices", kept)
            self.store.event(f"A TV was removed ({device_id}): its key no longer works")
        return gone

    def check(self, given):
        """Whether ``given`` is one of the TVs' keys."""
        return bool(given) and any(Vault.check_key(given, d.get("key")) for d in self._all())

    def send(self, tv, one_time, device_id, key, name, opener=None):
        """Sends a TV its key, sealed with its one-time key. Raises ``OSError`` with what went wrong."""
        body = seal({"id": device_id, "key": key, "name": name}, one_time).encode()
        request = urllib.request.Request(f"http://{tv}{TV_PATH}", data=body, method="POST",
                                         headers={"Content-Type": "text/plain"})
        try:
            with (opener or urllib.request.urlopen)(request, timeout=SEND_TIMEOUT) as answer:
                if answer.status != 200:
                    raise OSError(f"the TV answered {answer.status}")
        except urllib.error.HTTPError as e:
            raise OSError("the TV turned it down: is its code still on screen?" if e.code == 403 else f"the TV answered {e.code}") from e
        except urllib.error.URLError as e:
            raise OSError(f"the TV couldn't be reached ({e.reason})") from e
