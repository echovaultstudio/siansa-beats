"""A copy of the database once a day (1.2.0, siansa-dev #110).

The listens, the mixes' history and everything analysed live in one file, ``beats.db``. Until now a copy was only
made before cleaning (beats.clean). Here one is made every day into ``db-copies/`` beside the database, checked, and
the newest few are kept: ``beats-2026-12-21.db``. To go back to one: stop the container, put the copy in the
database's place as ``beats.db`` (and delete ``beats.db-wal`` and ``beats.db-shm`` if they are there), start it again.

The copy is taken through a connection of its own (SQLite's ``VACUUM INTO``), so in WAL mode nothing waits for it:
the service keeps reading and writing while it runs, and the copy is the database as it was when it began.
"""
import logging
import os
import re
import shutil
import sqlite3
import time
import urllib.parse

_log = logging.getLogger("beats.copies")

FOLDER = "db-copies"
KEEP = 3  # copies kept when the container's settings don't say (BEATS_DB_COPIES)
EVERY = 24 * 3600  # seconds between two copies
ROOM_SPARE = 200e6  # bytes left free on the disk after a copy, at least
_NAME = re.compile(r"^beats-\d{4}-\d{2}-\d{2}\.db$")
_PART = ".part"


class Copies:
    def __init__(self, store, keep=KEEP, now=time.time):
        self.store = store
        self.keep = max(0, int(keep))
        self.now = now

    @property
    def folder(self):
        return os.path.join(os.path.dirname(self.store.path), FOLDER)

    def kept(self):
        """The copies there are, newest first: ``[{"name", "at", "bytes"}]``."""
        try:
            names = [n for n in os.listdir(self.folder) if _NAME.match(n)]
        except FileNotFoundError:
            return []
        out = []
        for name in names:
            path = os.path.join(self.folder, name)
            try:
                out.append({"name": name, "at": os.path.getmtime(path), "bytes": os.path.getsize(path)})
            except OSError:  # gone between the listing and the look
                continue
        return sorted(out, key=lambda c: (c["at"], c["name"]), reverse=True)

    def due(self):
        """Whether it's time for one: switched on, a database in a file, and the newest copy is a day old or more."""
        if not self.keep or self.store.path == ":memory:":
            return False
        kept = self.kept()
        return not kept or self.now() - kept[0]["at"] >= EVERY

    def tick(self):
        """Makes a copy when one is due. What :meth:`make` gave, or ``None`` when none was due."""
        return self.make() if self.due() else None

    def make(self):
        """One copy now, checked, then the oldest ones beyond :attr:`keep` removed. ``(its name, None)``, or
        ``(None, why not)``, said in the activity too."""
        store = self.store
        folder = self.folder
        name = time.strftime("beats-%Y-%m-%d.db", time.localtime(self.now()))
        target = os.path.join(folder, name)
        part = target + _PART
        try:
            os.makedirs(folder, exist_ok=True)
            self._sweep()
            size = sum(os.path.getsize(store.path + x) for x in ("", "-wal") if os.path.exists(store.path + x))
            if not self._room(size):
                return self._failed(f"not enough room for {size / 1e6:,.0f} MB")
            source = sqlite3.connect(f"file:{urllib.parse.quote(store.path)}?mode=ro", uri=True)
            try:
                source.execute("VACUUM INTO ?", (part,))
            finally:
                source.close()
            why = self._wrong(part)
            if why:
                os.remove(part)
                return self._failed(why)
            os.replace(part, target)  # today's earlier copy, if any, is replaced in one step
            os.utime(target, (self.now(), self.now()))
            removed = self._prune()
            store.event(f"A copy of the database was made: {name} ({os.path.getsize(target) / 1e6:,.0f} MB), "
                        f"{len(self.kept())} kept in {FOLDER}" + (f", {removed} older removed" if removed else ""))
            return name, None
        except Exception as e:  # noqa: BLE001 - a failed copy must never stop the service; tried again at the next tick
            _log.warning("Couldn't copy the database: %s", e)
            try:
                if os.path.exists(part):
                    os.remove(part)
            except OSError:
                pass
            return self._failed(str(e) or e.__class__.__name__)

    def _room(self, size):
        """Whether the disk has room for one more copy of ``size`` bytes. The new copy is written beside the kept ones
        before the oldest goes, so a disk sized for exactly :attr:`keep` copies would never take another: when room is
        short and the full number is kept, the oldest make way first, never the last one. That happens before the new
        copy is written and checked, so a copy that then fails doesn't bring the removed one back."""
        need = size + ROOM_SPARE
        if shutil.disk_usage(self.folder).free >= need:
            return True
        kept = self.kept()
        while len(kept) > 1 and len(kept) >= self.keep and shutil.disk_usage(self.folder).free < need:
            os.remove(os.path.join(self.folder, kept.pop()["name"]))
        return shutil.disk_usage(self.folder).free >= need

    def _failed(self, why):
        self.store.event(f"No copy of the database was made: {why}", "warn")
        return None, why

    @staticmethod
    def _wrong(path):
        """Why the copy at ``path`` can't be trusted, or ``None``: SQLite checks it and its songs are counted."""
        copy = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True)
        try:
            check = copy.execute("PRAGMA quick_check").fetchone()[0]
            if check != "ok":
                return f"SQLite's check of the copy said {check}"
            copy.execute("SELECT COUNT(*) FROM songs").fetchone()
            return None
        except sqlite3.Error as e:
            return f"the copy couldn't be read ({e})"
        finally:
            copy.close()

    def _sweep(self):
        """Half-made copies left by a stop in the middle go."""
        for n in os.listdir(self.folder):
            if n.endswith(_PART) and _NAME.match(n[:-len(_PART)]):
                os.remove(os.path.join(self.folder, n))

    def _prune(self):
        removed = 0
        for old in self.kept()[self.keep:]:
            os.remove(os.path.join(self.folder, old["name"]))
            removed += 1
        return removed
