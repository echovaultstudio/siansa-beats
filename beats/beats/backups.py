"""Backups of the Siansa apps, kept here (0.102; the owner, 14 Dec 2026: "add siansa beats as a backup location for the
phone and TV app. Everything would be back up, settings, layout, etc.", "the backup would be protected by a password",
"Tv should have its own backup option and backup can be restored on any phone").

A backup is locked on the device with the listener's backup password before it leaves it, so what's kept here can't be
read here: not the settings, and not the passwords and keys of the music servers inside it. Siansa Beats takes only a
file in that locked form (it starts with :data:`MAGIC`), keeps the last :data:`KEEP` of each device, and hands one back
as it came. It never sees the password, so a forgotten one can't be reset here.

The locked form, written and read by the apps (``app.siansa.data.BackupLock``)::

    MAGIC                  14 bytes: "SIANSA-BACKUP" and the form's number, 1
    salt                   16 bytes
    rounds                 4 bytes, big-endian: of PBKDF2-HMAC-SHA256, which makes the key from the password
    nonce                  12 bytes
    the backup             AES-256-GCM of the backup's JSON, gzipped; its 16-byte tag at the end

Kept as files under ``<data>/backups/<a hash of the listener>/``: ``<id>.sbk`` and ``<id>.json`` (whose it is, which
device, when, how big). A listener's name never becomes part of a path.
"""

import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time

_log = logging.getLogger("beats.backups")

MAGIC = b"SIANSA-BACKUP\x01"
HEAD = len(MAGIC) + 16 + 4 + 12  # what stands before the locked backup
LEAST = HEAD + 16  # an empty backup: only GCM's tag
MOST = 64 * 1024 ** 2  # bytes: settings, layouts and a long play history come to a few MB
KEEP = 7  # of each device, as the app keeps in a folder
DEVICES = 12  # of one listener: so a key can't fill the disk a device at a time (12 x 7 x 64 MB at the very most)
# Of the whole service: a device's key names the listener a backup is for, so without these a key could make up a new
# name for each backup and fill the disk one listener at a time (Gitar's review of #270).
LISTENERS = 25  # listeners with backups kept here
TOTAL = 20 * 1024 ** 3  # bytes of backups kept here, everyone's together
KINDS = ("phone", "tv")
_ID = re.compile(r"[0-9]{10}-[0-9a-f]{8}")
_DEVICE = re.compile(r"[A-Za-z0-9_-]{1,64}")


class BackupError(ValueError):
    """Why a backup wasn't taken, in words for the app to show."""


class Backups:
    def __init__(self, folder, now=time.time):
        self.folder = folder
        self.now = now
        self._lock = threading.Lock()

    def _of(self, user):
        return os.path.join(self.folder, hashlib.sha256((user or "").encode()).hexdigest()[:32])

    @staticmethod
    def check(head, length):
        """Raises :class:`BackupError` unless a file of ``length`` bytes that starts with ``head`` is a locked backup."""
        if length > MOST:
            raise BackupError(f"That backup is too big: {MOST // 1024 ** 2} MB at most")
        if length < LEAST or not head.startswith(MAGIC):
            # Never kept as it is: an unlocked backup would put a music server's password on this disk.
            raise BackupError("Only a backup locked with a backup password is kept here")

    @staticmethod
    def check_whose(device, kind):
        """Raises :class:`BackupError` unless ``device`` and ``kind`` can be a backup's: asked before any of one is read."""
        if kind not in KINDS:
            raise BackupError("kind: " + " or ".join(KINDS))
        if not _DEVICE.fullmatch(device or ""):
            raise BackupError("device: the device's own id, letters, digits, - and _ (64 at most)")

    def add(self, user, device, kind, name, app, path):
        """Keeps the locked backup in the file ``path`` (moved, not copied) as ``user``'s from ``device``, and lets go
        of that device's oldest beyond :data:`KEEP`. What was kept: ``{"id", "device", "kind", "name", "app", "at",
        "size"}``."""
        self.check_whose(device, kind)
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            self.check(f.read(len(MAGIC)), size)
        at = int(self.now())
        entry = {"id": f"{at:010d}-{secrets.token_hex(4)}", "user": user or "", "device": device, "kind": kind,
                 "name": " ".join(str(name or "").split())[:60], "app": str(app or "")[:40], "at": at, "size": size}
        folder = self._of(user)
        with self._lock:
            mine = self._list(user)
            if len({e["device"] for e in mine} | {device}) > DEVICES:
                raise BackupError(f"Backups of {DEVICES} devices are kept already: remove one on Siansa Beats' page, under Settings › Access › Backups")
            self._room(user, mine, device, size)
            os.makedirs(folder, exist_ok=True)
            os.replace(path, os.path.join(folder, entry["id"] + ".sbk"))
            try:
                with open(os.path.join(folder, entry["id"] + ".json"), "w", encoding="utf-8") as f:
                    json.dump(entry, f)
            except OSError:  # without its .json it would never be listed, nor let go: 64 MB left for good
                self._drop(folder, entry["id"])
                raise
            # The one just kept is never let go, whatever the clock says (a NAS that starts in 1970, a step back):
            # it's this one and the newest of the others. A wrong clock then only puts it in the wrong place in the list.
            for old in [e for e in self._list(user) if e["device"] == device and e["id"] != entry["id"]][KEEP - 1:]:
                self._drop(folder, old["id"])
        _log.info("Kept a backup of %s's %s (%s, %.1f MB)", user or "nobody", entry["name"] or kind, kind, size / 1024 ** 2)
        return self._shown(entry)

    def _room(self, user, mine, device, size):
        """Raises :class:`BackupError` if keeping ``size`` more bytes for ``user`` would go past :data:`LISTENERS` or
        :data:`TOTAL`. The backup this one makes the device let go of counts as gone, so a device near the limit keeps
        backing up in its place."""
        others = [f for f in _folders(self.folder) if f != os.path.basename(self._of(user))]
        if not mine and len(others) >= LISTENERS:
            raise BackupError(f"Backups of {LISTENERS} listeners are kept already: remove some on Siansa Beats' page, under Settings › Access › Backups")
        going = sum(e.get("size", 0) for e in [e for e in mine if e["device"] == device][KEEP - 1:])
        if _bytes(self.folder) - going + size > TOTAL:
            raise BackupError(f"Siansa Beats keeps {TOTAL // 1024 ** 3} GB of backups and that's full: remove some on its page, under Settings › Access › Backups")

    @staticmethod
    def _shown(entry):
        return {k: entry[k] for k in ("id", "device", "kind", "name", "app", "at", "size")}

    def _list(self, user):
        folder, found = self._of(user), []
        try:
            names = os.listdir(folder)
        except OSError:
            return []
        for name in names:
            if not name.endswith(".json") or not _ID.fullmatch(name[:-5]):
                continue
            try:
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    entry = json.load(f)
            except (OSError, ValueError):
                continue
            # Only what's whole, and this listener's: two names can't share a folder, but nothing is taken on trust.
            if isinstance(entry, dict) and entry.get("id") == name[:-5] and entry.get("user") == (user or "") \
                    and os.path.isfile(os.path.join(folder, entry["id"] + ".sbk")):
                found.append(entry)
        return sorted(found, key=lambda e: e["id"], reverse=True)

    def list(self, user):
        """``user``'s backups, the newest first."""
        with self._lock:
            return [self._shown(e) for e in self._list(user)]

    def everyone(self):
        """Every listener's backups for the page, the newest first, each with its ``user``."""
        found = []
        with self._lock:
            try:
                folders = os.listdir(self.folder)
            except OSError:
                return []
            for folder in folders:
                for name in _names(os.path.join(self.folder, folder)):
                    try:
                        with open(os.path.join(self.folder, folder, name), encoding="utf-8") as f:
                            entry = json.load(f)
                    except (OSError, ValueError):
                        continue
                    if isinstance(entry, dict) and entry.get("id") == name[:-5] and self._of(entry.get("user")) == os.path.join(self.folder, folder):
                        found.append({**self._shown(entry), "user": entry["user"]})
        return sorted(found, key=lambda e: e["id"], reverse=True)

    def path(self, user, backup_id):
        """Where ``user``'s backup ``backup_id`` is, or None."""
        if not _ID.fullmatch(backup_id or ""):
            return None
        with self._lock:
            return next((os.path.join(self._of(user), e["id"] + ".sbk") for e in self._list(user) if e["id"] == backup_id), None)

    def remove(self, user, backup_id):
        """Lets go of ``user``'s backup ``backup_id``; whether there was one."""
        if not _ID.fullmatch(backup_id or ""):
            return False
        with self._lock:
            if not any(e["id"] == backup_id for e in self._list(user)):
                return False
            self._drop(self._of(user), backup_id)
        _log.info("Removed a backup of %s", user or "nobody")
        return True

    @staticmethod
    def _drop(folder, backup_id):
        for end in (".sbk", ".json"):
            try:
                os.remove(os.path.join(folder, backup_id + end))
            except OSError:
                pass


def _names(folder):
    try:
        return [n for n in os.listdir(folder) if n.endswith(".json") and _ID.fullmatch(n[:-5])]
    except OSError:
        return []


def _folders(folder):
    """The listeners' folders that hold a backup."""
    try:
        return [n for n in os.listdir(folder) if _names(os.path.join(folder, n))]
    except OSError:
        return []


def _bytes(folder):
    """How many bytes of backups are kept under ``folder``, everyone's."""
    total = 0
    for root, _, files in os.walk(folder):
        for name in files:
            if name.endswith(".sbk"):
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    pass
    return total
