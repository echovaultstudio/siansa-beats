"""What's been analysed, in one SQLite file in the data folder (``/data/beats.db``).

Tables:

- ``songs``: each song from the chosen Navidrome libraries, with its BPM tag and its library (``folder``);
- ``genres``: a song's genres, each with where it came from (``source``): ``tag`` (its own tags) and ``sound`` (the
  styles :mod:`beats.style` hears, with their scores: the song's genres, :mod:`beats.genres`; ``sound-failed`` when its
  sound couldn't be read);
- ``jobs``: each song's place in the queue and what's happening to it;
- ``results``: Beat This!'s readings, one row per song and model, with every beat and downbeat;
- ``events``: what the service did, for the page's activity list;
- ``measures``: each song's loudness, fade ramps and key (:mod:`beats.loudness`, :mod:`beats.key`), for the app's
  volume levelling, fades and blends in key (``error`` when it couldn't be measured);
- ``bad_blends``: song changes marked as bad in Siansa Dev, with how the app blended them;
- ``settings``: what the page chose (the libraries to analyse, the music servers added there), kept across restarts;
- ``links``: each music server's own id for a song (``server``, ``item_id``) and the library it's in there. A song two
  servers have is one row of ``songs``, analysed once, with a link from each (:mod:`beats.match`, 0.23.0).

Nothing here is written back to the music servers, AudioMuse-AI or the music files.

Reading doesn't wait for writing (0.23.0): the database is in WAL mode, changes go through one connection behind a
lock, and what the page and the app ask for is read through a few connections of their own. Until then every request
waited for whatever was being read or written, for seconds on a big library.
"""

import collections
import contextlib
import json
import os
import queue
import sqlite3
import sys
import threading
import time

from . import log
from . import match

_log = log.get("store")

_activity = log.get("activity")
_LOG_LEVEL = {"info": 20, "warn": 30, "error": 40}

# The key and sound of each end of a song (0.74, beats.edges), kept with its loudness; the sounds as JSON lists.
END_FIELDS = ("intro_key", "intro_scale", "outro_key", "outro_scale", "intro_sound", "outro_sound")
SCHEMA_VERSION = 4  # 2: bpm_fit, main_share (0.3.0); 3: the steady grid (0.4.0); 4: levels, phrases (0.5.0)
EVENTS_KEPT = 500

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    id TEXT PRIMARY KEY, title TEXT, artist TEXT, album TEXT, duration REAL, suffix TEXT, tag_bpm REAL,
    playlist TEXT, added_at REAL  -- playlist: before 0.10.0, which reads libraries instead (the folder column)
);
CREATE TABLE IF NOT EXISTS genres (
    song_id TEXT, source TEXT, label TEXT, weight REAL DEFAULT 1.0, PRIMARY KEY (song_id, source, label)
);
CREATE INDEX IF NOT EXISTS genres_by_label ON genres (source, label, weight);
CREATE TABLE IF NOT EXISTS jobs (
    song_id TEXT PRIMARY KEY, state TEXT, step TEXT, queued_at REAL, started_at REAL, finished_at REAL, error TEXT
);
CREATE TABLE IF NOT EXISTS results (
    song_id TEXT, model TEXT, bpm REAL, bpm_median REAL, steady REAL, grid_ms REAL, grid_share REAL,
    intro_bpm REAL, intro_steady REAL, outro_bpm REAL, outro_steady REAL, beats_per_bar INTEGER, bar_share REAL,
    first_downbeat_ms REAL, beat_count INTEGER, downbeat_count INTEGER, download_seconds REAL, decode_seconds REAL,
    model_seconds REAL, analysed_at REAL, beats TEXT, downbeats TEXT, PRIMARY KEY (song_id, model)
);
DROP TABLE IF EXISTS plugin;  -- the Siansa plugin's readings, compared with up to 0.13: no longer asked for
DROP TABLE IF EXISTS concerts_kept;  -- concerts (0.93 to 0.93.3): taken out in 0.94.0, with what they kept
DROP TABLE IF EXISTS concerts_artists;
CREATE TABLE IF NOT EXISTS events (at REAL, level TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS marks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, song_id TEXT, seconds REAL, created_at REAL
);
CREATE INDEX IF NOT EXISTS marks_song ON marks (song_id);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
DELETE FROM settings WHERE key IN ('concerts', 'concerts_last') OR substr(key, 1, 9) = 'concerts_';  -- and its settings
-- Each change to a song's tag or sound genres counts one (0.94.1): the sound's agreement with the tags is counted
-- again only when this moved, not at every start.
CREATE TRIGGER IF NOT EXISTS genres_changed_insert AFTER INSERT ON genres WHEN NEW.source IN ('sound', 'tag') BEGIN
    INSERT INTO settings VALUES ('genres_changed', '1') ON CONFLICT (key) DO UPDATE SET value = CAST(value AS INTEGER) + 1;
END;
CREATE TRIGGER IF NOT EXISTS genres_changed_delete AFTER DELETE ON genres WHEN OLD.source IN ('sound', 'tag') BEGIN
    INSERT INTO settings VALUES ('genres_changed', '1') ON CONFLICT (key) DO UPDATE SET value = CAST(value AS INTEGER) + 1;
END;
CREATE TRIGGER IF NOT EXISTS genres_changed_update AFTER UPDATE ON genres
    WHEN OLD.source IN ('sound', 'tag') OR NEW.source IN ('sound', 'tag') BEGIN
    INSERT INTO settings VALUES ('genres_changed', '1') ON CONFLICT (key) DO UPDATE SET value = CAST(value AS INTEGER) + 1;
END;
CREATE TABLE IF NOT EXISTS measures (
    song_id TEXT PRIMARY KEY, ref_lufs REAL, start_ramp TEXT, end_ramp TEXT, duration_ms INTEGER, key TEXT, scale TEXT,
    key_strength REAL, version INTEGER, measured_at REAL, error TEXT, source TEXT
);
-- Each song's map (0.78, beats.fingerprint.song_map): a window every few seconds, its fingerprint, loudness and
-- percussion, for DJ mixes.
CREATE TABLE IF NOT EXISTS song_maps (
    song_id TEXT PRIMARY KEY, hop REAL, window REAL, count INTEGER, codes BLOB, energy BLOB, percussive BLOB,
    version INTEGER, error TEXT, at REAL
);
CREATE TABLE IF NOT EXISTS bad_blends (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, from_id TEXT, to_id TEXT, technique TEXT, details TEXT
);
CREATE TABLE IF NOT EXISTS links (
    server TEXT, item_id TEXT, song_id TEXT, folder TEXT, PRIMARY KEY (server, item_id)
);
-- The sound of each song as AudioMuse-AI's models hear it (0.25): pulled from AudioMuse-AI, later made here.
-- Never its tempo: a song's tempo is Beat This!'s alone, in results.
CREATE TABLE IF NOT EXISTS sound (
    song_id TEXT PRIMARY KEY, musicnn BLOB, clap BLOB, key TEXT, scale TEXT, moods TEXT, other TEXT,
    energy REAL, album_artist TEXT, year INTEGER, fp TEXT, source TEXT, at REAL
);
-- What a library is left out of (0.40): a library of two-hour mixes needs its loudness, not its
-- beats. A song is left out of a task only when every library it's in leaves it out.
-- Where each song's vocals are at its ends (0.60, beats.vocals): how ("separated", "none": instrumental by the voice
-- model, "failed"), and the bar-snapped summary the app blends by (JSON).
CREATE TABLE IF NOT EXISTS vocals (song_id TEXT PRIMARY KEY, how TEXT, summary TEXT, version INTEGER, seconds REAL,
    error TEXT, at REAL);
-- The app's grid check (0.80, beats.gridfix): each end of a song reported off its grid in a blend, and the one fix
-- each end gets ("shifted" by shift_ms, "redone", or "untrusted").
CREATE TABLE IF NOT EXISTS grid_reports (song_id TEXT, end_name TEXT, partner TEXT, off_ms REAL, kicks INTEGER, at REAL);
CREATE INDEX IF NOT EXISTS grid_reports_song ON grid_reports (song_id, end_name, at);
CREATE TABLE IF NOT EXISTS grid_fixes (song_id TEXT, end_name TEXT, state TEXT, shift_ms REAL, at REAL,
    PRIMARY KEY (song_id, end_name));
-- How often a song that failed for a reason that passes was tried again (1.10), and when last.
CREATE TABLE IF NOT EXISTS retries (song_id TEXT, task TEXT, tries INTEGER, at REAL, PRIMARY KEY (song_id, task));
CREATE TABLE IF NOT EXISTS library_skips (server TEXT, folder TEXT, task TEXT, PRIMARY KEY (server, folder, task));
CREATE INDEX IF NOT EXISTS links_by_song ON links (song_id, server);
CREATE INDEX IF NOT EXISTS links_by_server ON links (server, song_id);
CREATE INDEX IF NOT EXISTS links_by_item ON links (item_id);
CREATE INDEX IF NOT EXISTS genres_by_source_song ON genres (source, song_id);  -- the styles' counts, in the index
CREATE INDEX IF NOT EXISTS jobs_by_state ON jobs (state, queued_at, song_id);  -- the queue's next song and its counts
CREATE INDEX IF NOT EXISTS songs_by_name ON songs (artist COLLATE NOCASE, title COLLATE NOCASE);  -- the table's order
"""

MAIN = "main"  # the container's own server (beats.servers.MAIN): every song before 0.23 is its
READERS = 4  # connections for reading: the page asks for a few things at once
SLOW_WRITE = 0.5  # seconds: a change that took this long is said in the log
SOUND_LOG = 2000  # changes of the sound table remembered song by song (:meth:`Store.sound_since`)

RESULT_FIELDS = ("bpm", "bpm_fit", "main_share", "grid_bpm", "on_grid", "grid_drift", "analysis_version", "downbeat_source", "grid_counted",
                 "changes_share", "phrase_first_ms", "phrase_count", "phrase_bars", "phrase_big", "phrase_big_on", "phrase_source", "from_mix", "ends", "bpm_median", "steady", "grid_ms", "grid_share", "intro_bpm", "intro_steady", "outro_bpm",
                 "outro_steady", "beats_per_bar", "bar_share", "first_downbeat_ms", "beat_count", "downbeat_count",
                 "download_seconds", "decode_seconds", "model_seconds")
# How many times the service may stop while working on one song before the song is failed (0.80.1). One is an update or
# a restart that happened to catch it; twice is the song.
STOPS_MOST = 2
STOPPED_ERROR = ("Siansa Beats stopped twice while working on this song, so it's left out. Most often the song takes "
                 "more memory than the container has: give it more, or leave the song out.")
BUSY = ("downloading", "decoding", "ready", "analysing")  # ready: downloaded and decoded, waiting for the model
# What can be done again by itself (1.11), as the page and the API name it, and the task a library can leave out.
AGAIN = {"beats": "beats", "loudness": "loudness", "genres": "styles", "sound": "sound", "vocals": "vocals"}
ASKED_MOST = 200  # the latest songs asked for one by one, which go before the rest
TASKS = ("beats", "loudness", "sound", "styles", "vocals", "maps")  # what a library can be left out of (library_skips)
HAS_BEATS = "('done', 'skipped')"  # a song's beats are settled: found, or left out by its library's choice


def skipped(task, song):
    """SQL: whether the song (the column ``song``, qualified with its table: ``links`` has a ``song_id`` too) is left
    out of ``task``, that is in some library and in none that wants it. ``task`` is one of :data:`TASKS`, never
    anything else. Whether any library is left out of the task at all is asked first, once for the whole question: with
    none, no song's libraries are looked at (a count over a big library takes half as long)."""
    assert task in TASKS, task
    return (f"(EXISTS (SELECT 1 FROM library_skips ks WHERE ks.task='{task}') AND "
            f"EXISTS (SELECT 1 FROM links lk WHERE lk.song_id={song}) AND NOT EXISTS (SELECT 1 FROM links lk "
            f"WHERE lk.song_id={song} AND NOT EXISTS (SELECT 1 FROM library_skips k WHERE k.server=lk.server AND "
            f"k.folder=lk.folder AND k.task='{task}')))")


def _column(name, value):
    """A result's value as kept in its column: the app's ends as JSON, the rest as they are."""
    if name == "ends":
        return json.dumps(value) if value else None
    return value


class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self._asked = collections.deque(maxlen=ASKED_MOST)  # the songs asked for one by one (1.11): done before the rest
        self.asks = 0  # counts them, so a list under way is left for one that starts with the song asked for
        self.genre_changes = 0  # counts every change to the genres table, so kept answers know when they're old
        self.sound_changes = 0  # the same for the sound table: the vectors in memory follow it (sound_since)
        self._sound_log = collections.deque(maxlen=SOUND_LOG)  # (sound_changes after it, the songs kept or None)
        self._sound_log_lock = threading.Lock()
        self.energy_changes = 0  # the same for the songs' energy and mood (the table arousal, beats.drive)
        self.measure_changes = 0  # the same for the loudness measures
        self.writes = 0  # every change to anything (0.35.1): answers kept while nothing is written are still right
        self.library_changes = 0  # counts the library reads that changed something, and songs removed: what's kept in memory of the songs is from one
        self.song_changes = 0  # counts the changes to which songs are here and what they're called (not to what's known of them)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self._writing = threading.local()  # how deep this thread is in a change: it reads its own change, not a reader's
        self._readers = None
        self._settings = {}  # key -> (the database's version it was read at, its text): see setting()
        self._watch, self._watch_lock = None, threading.Lock()  # a connection that only says the database's version
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")  # safe with WAL, and each change no longer waits for the disk twice
        with self._write():
            self.db.executescript(SCHEMA)
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mark_kinds'").fetchone():
                # 0.51.1: the trial of breakdowns and drops tapped in Siansa Dev is over (siansa-dev #63). Its marks go
                # with it; marks set on the page (Section starts here) stay.
                self.db.execute("DELETE FROM marks WHERE id IN (SELECT mark_id FROM mark_kinds)")
                self.db.execute("DROP TABLE mark_kinds")
                self.db.commit()
            if "tempo" in {r[1] for r in self.db.execute("PRAGMA table_info(sound)")}:
                # 0.25's first builds kept AudioMuse-AI's tempo: it goes, and is never asked for again.
                try:
                    self.db.execute("ALTER TABLE sound DROP COLUMN tempo")
                except sqlite3.OperationalError:  # an SQLite from before columns could be dropped: emptied instead
                    self.db.execute("UPDATE sound SET tempo=NULL")
            if "error" not in {r[1] for r in self.db.execute("PRAGMA table_info(sound)")}:
                self.db.execute("ALTER TABLE sound ADD COLUMN error TEXT")  # 0.27: why a song couldn't be heard here
            if "again" not in {r[1] for r in self.db.execute("PRAGMA table_info(sound)")}:
                # 0.46: to be heard again, its sound kept in use until then (it was deleted first before).
                self.db.execute("ALTER TABLE sound ADD COLUMN again INTEGER")
            if "source" not in {r[1] for r in self.db.execute("PRAGMA table_info(measures)")}:
                self.db.execute("ALTER TABLE measures ADD COLUMN source TEXT")  # 0.20.0's first builds had none
            columns = {r[1] for r in self.db.execute("PRAGMA table_info(measures)")}
            for column in END_FIELDS:  # 0.74: the key and sound of each end (beats.edges)
                if column not in columns:
                    self.db.execute(f"ALTER TABLE measures ADD COLUMN {column} TEXT")
            if "folder" not in {r[1] for r in self.db.execute("PRAGMA table_info(songs)")}:
                self.db.execute("ALTER TABLE songs ADD COLUMN folder TEXT")
            if "artists" not in {r[1] for r in self.db.execute("PRAGMA table_info(songs)")}:
                # 0.47: every artist on the song as its server lists them (a JSON list of names), so a listen of
                # "A feat. B" counts for A and for B on Listening.
                self.db.execute("ALTER TABLE songs ADD COLUMN artists TEXT")
            columns = {r[1] for r in self.db.execute("PRAGMA table_info(results)")}
            for column, kind in (("bpm_fit", "REAL"), ("main_share", "REAL"), ("grid_bpm", "REAL"), ("on_grid", "REAL"), ("grid_drift", "REAL"),
                                 ("analysis_version", "REAL"), ("downbeat_source", "TEXT"), ("grid_counted", "TEXT"), ("changes_share", "REAL"),
                                 ("phrase_first_ms", "REAL"), ("phrase_count", "INTEGER"), ("phrase_bars", "INTEGER"), ("phrase_big", "INTEGER"),
                                 ("phrase_big_on", "INTEGER"), ("levels", "TEXT"), ("phrase_source", "TEXT"),
                                 ("from_mix", "INTEGER"), ("ends", "TEXT")):
                if column not in columns:
                    self.db.execute(f"ALTER TABLE results ADD COLUMN {column} {kind}")
            if self.db.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
                self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            # Songs that were being worked on when the service stopped go back in the queue, once (0.80.1): a song the
            # service stopped on twice is what stops it (a two-hour mix that takes all the memory), and would again on
            # every start, so it's failed with why instead of tried for ever.
            if "stops" not in {r[1] for r in self.db.execute("PRAGMA table_info(jobs)")}:
                self.db.execute("ALTER TABLE jobs ADD COLUMN stops INTEGER")
            if "only" not in {r[1] for r in self.db.execute("PRAGMA table_info(jobs)")}:
                self.db.execute('ALTER TABLE jobs ADD COLUMN "only" TEXT')  # 1.11: "beats" when nothing else is redone with them
            self.db.execute(f"UPDATE jobs SET stops=COALESCE(stops, 0) + 1 WHERE state IN {BUSY}")
            self.stopped_on = [r["song_id"] for r in self.db.execute(
                f"SELECT song_id FROM jobs WHERE state IN {BUSY} AND stops >= ?", (STOPS_MOST,))]
            self.db.execute(f"UPDATE jobs SET state='failed', step=NULL, finished_at=?, error=? WHERE state IN {BUSY} AND stops >= ?",
                            (time.time(), STOPPED_ERROR, STOPS_MOST))
            self.db.execute(f"UPDATE jobs SET state='queued', step=NULL WHERE state IN {BUSY}")
            self._to_links()
        if path != ":memory:":
            self._readers = queue.LifoQueue()
            for _ in range(READERS):
                reader = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
                reader.row_factory = sqlite3.Row
                reader.execute("PRAGMA query_only=ON")
                reader.execute("PRAGMA busy_timeout=10000")
                self._readers.put(reader)
            self._watch = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            self._watch.execute("PRAGMA query_only=ON")
            self._watch.execute("SELECT 1 FROM settings LIMIT 1").fetchall()  # opened, so its version is of now

    def _to_links(self):
        """0.23.0: what the songs' files and tags are compared by, and each song's link to the container's own server
        (whose id for it is the song's own, as it always was). Done once, in the change that opens the database."""
        columns = {r[1] for r in self.db.execute("PRAGMA table_info(songs)")}
        for column in ("path", "tail", "meta", "loose", "server"):
            if column not in columns:
                self.db.execute(f"ALTER TABLE songs ADD COLUMN {column} TEXT")
        for name in ("tail", "meta", "loose"):
            self.db.execute(f"CREATE INDEX IF NOT EXISTS songs_by_{name} ON songs ({name})")
        rows = self.db.execute("SELECT id, title, artist, album FROM songs WHERE meta IS NULL AND title <> ''").fetchall()
        self.db.executemany("UPDATE songs SET meta=?, loose=? WHERE id=?",
                            [(match.meta(dict(r)), match.loose(dict(r)), r["id"]) for r in rows])
        if not self.db.execute("SELECT 1 FROM settings WHERE key='links_made'").fetchone():
            self.db.execute("INSERT OR IGNORE INTO links (server, item_id, song_id, folder) "
                            "SELECT ?, id, id, folder FROM songs", (MAIN,))
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('links_made', 'true')")

    def close(self):
        with self.lock:
            while self._readers is not None and not self._readers.empty():
                self._readers.get().close()
            with self._watch_lock:
                if self._watch is not None:
                    self._watch.close()
                    self._watch = None
            self.db.close()

    @contextlib.contextmanager
    def _write(self, counted=True):
        """One change, written whole or not at all, one at a time. What this thread reads meanwhile is its own change.
        Without ``counted``, it's of nothing the kept answers are made from (:attr:`writes`), so they stay as they are.
        One that took long is said in the log with what made it (1.9.1), as the changes after it waited."""
        maker, took = None, 0
        try:
            with self.lock:
                depth = getattr(self._writing, "depth", 0)
                self._writing.depth = depth + 1
                # Whose change it is: the function with the "with", past this one and contextlib's __enter__.
                maker = None if depth else sys._getframe(2).f_code.co_name
                started = time.monotonic()
                try:
                    with self.db:
                        yield self.db
                finally:
                    self._writing.depth = depth
                    self.writes += counted
                    took = time.monotonic() - started
        finally:  # one that failed too, and once the next change can go on
            if maker and took >= SLOW_WRITE:
                _log.info("Writing to the database took %.1fs (%s, in %s)", took, maker, threading.current_thread().name)

    def _rows(self, sql, args=()):
        if self._readers is None or getattr(self._writing, "depth", 0):
            with self.lock:
                return [dict(r) for r in self.db.execute(sql, args).fetchall()]
        reader = self._readers.get()
        try:
            return [dict(r) for r in reader.execute(sql, args).fetchall()]
        finally:
            self._readers.put(reader)

    # ---- the sound of songs (0.25) ----

    SOUND_FIELDS = ("musicnn", "clap", "key", "scale", "moods", "other", "energy", "album_artist", "year", "fp")

    def save_sound(self, rows, source="audiomuse"):
        """Keeps the sound of songs: each row ``{"song_id", …SOUND_FIELDS}`` (vectors as float32 bytes). The number kept."""
        now = time.time()
        with self._write():
            self.db.executemany(
                "INSERT OR REPLACE INTO sound (song_id, " + ", ".join(self.SOUND_FIELDS) + ", source, at) VALUES (?"
                + ", ?" * len(self.SOUND_FIELDS) + ", ?, ?)",
                [(r["song_id"], *(r.get(f) for f in self.SOUND_FIELDS), source, now) for r in rows])
        self._sound_changed([r["song_id"] for r in rows])
        return len(rows)

    def _sound_changed(self, song_ids=None):
        """Counts a change of the sound table, once it's written: the songs whose sound was kept, None when songs went."""
        with self._sound_log_lock:
            self.sound_changes += 1
            self._sound_log.append((self.sound_changes, None if song_ids is None else tuple(song_ids)))

    def sound_since(self, seen):
        """The songs whose sound was kept since ``sound_changes`` was ``seen``; None when songs went, or it's too long
        ago to say: everything is read again then."""
        with self._sound_log_lock:
            since = [songs for change, songs in self._sound_log if change > seen]
            if len(since) != self.sound_changes - seen or any(songs is None for songs in since):
                return None
            return list(dict.fromkeys(song for songs in since for song in songs))

    def sound_failed(self, song_id, error):
        """Keeps why ``song_id`` couldn't be heard here, so it isn't tried again and again (a pull from AudioMuse-AI,
        or hearing it after an update, replaces this)."""
        with self._write():
            # A sound that's known is never replaced by a failure (0.46): a song that couldn't be heard again keeps
            # what was heard before, and isn't asked for again.
            if self.db.execute("UPDATE sound SET again = NULL WHERE song_id = ? AND musicnn IS NOT NULL", (song_id,)).rowcount:
                return
            self.db.execute("INSERT OR REPLACE INTO sound (song_id, source, at, error) VALUES (?, 'beats', ?, ?)",
                            (song_id, time.time(), str(error)[:300]))

    @staticmethod
    def _of_these(among, column="song_id"):
        """SQL and its values: the song in ``column`` is one of ``among`` (ids, however many); nothing for None."""
        return ("", ()) if among is None else (f" AND {column} IN (SELECT value FROM json_each(?))", (json.dumps(list(among)),))

    def again(self, what, among=None):
        """Does ``what`` (one of :data:`AGAIN`) again for every song, or for those of ``among`` (1.11) whose libraries
        want it: how many songs. What's known of a song stays in use until it's done."""
        with self._write():
            self._apply_skips()  # a song whose beats failed before its library left them out: the rest waited for them
        if among is not None:
            among = self.wanting(what, among)
        if what == "beats":
            return sum(self.queue(song_id, force=True, only="beats") for song_id in (self.song_ids() if among is None else among))
        return {"loudness": self.measure_again, "genres": self.styles_again, "sound": self.sound_again,
                "vocals": self.vocals_again}[what](among)

    def wanting(self, what, among):
        """The songs of ``among`` whose libraries don't leave ``what`` (one of :data:`AGAIN`) out, and whose sound wasn't
        taken over from elsewhere when it's that (:meth:`sound_again`). Nothing but its beats is done for a song whose
        beats failed while a library wants them, so it isn't among those for anything else."""
        these, values = self._of_these(among, "s.id")
        if what == "vocals":  # found by its beats: not without them, whether they failed or aren't wanted
            these += " AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.song_id = s.id AND j.state IN ('failed', 'skipped'))"
        elif what != "beats":
            these += (" AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.song_id = s.id AND j.state = 'failed' "
                      f"AND NOT {skipped('beats', 'j.song_id')})")
        if what == "sound":
            these += " AND NOT EXISTS (SELECT 1 FROM sound o WHERE o.song_id = s.id AND o.source IS NOT 'beats')"
        return [r["id"] for r in self._rows(f"SELECT s.id FROM songs s WHERE NOT {skipped(AGAIN[what], 's.id')}{these}", values)]

    def all_again(self, among=None):
        """Does everything but the vocals again for every song, or for those of ``among``: how many songs. One whose
        libraries leave the beats out never goes through the queue, so what they do want of it is asked for by itself."""
        among = self.song_ids() if among is None else list(among)
        beats = set(self.wanting("beats", among))
        songs = 0
        for song_id in among:
            if song_id in beats:
                if self.queue(song_id, force=True):
                    songs += 1
                elif self.only_beats(song_id):  # being worked on for its beats alone: the rest is made after them
                    after = [what for what in ("loudness", "genres", "sound") if self.wanting(what, [song_id])]
                    for what in after:
                        self.again(what, [song_id])
                    songs += bool(after)
        rest, others = [song_id for song_id in among if song_id not in beats], set()
        for what in ("loudness", "genres", "sound") if rest else ():
            wanting = self.wanting(what, rest)
            self.again(what, wanting)
            others.update(wanting)
        return songs + len(others)

    def failed_ids(self, what):
        """The songs whose ``what`` (one of :data:`AGAIN`) failed."""
        return [song_id for song_id, _ in self.failures(AGAIN[what])]

    def library_ids(self, folder, server=MAIN):
        """The songs of ``server``'s library ``folder``."""
        return [r["song_id"] for r in self._rows("SELECT DISTINCT song_id FROM links WHERE server=? AND folder=?", (server, str(folder)))]

    def one_again(self, song_id, what=None):
        """Does ``what`` (one of :data:`AGAIN`; None: everything but the vocals) again for one song, before the others:
        whether there was anything to do. A song whose beats failed is done from its beats on: the rest needs them."""
        self._asked.append(song_id)  # the queue may take it as soon as it's in there
        try:
            return self._one_again(song_id, what)
        finally:  # a list made before it was there is left only now that the next one has it
            self.asks += 1

    def _one_again(self, song_id, what):
        if what is None:
            return self.all_again([song_id]) > 0
        if self.again(what, [song_id]):
            return True
        if AGAIN[what] not in self.wanted(song_id):
            return False
        if what == "sound" and self._rows("SELECT 1 FROM sound WHERE song_id=? AND source IS NOT 'beats'", (song_id,)):
            return False  # taken over from elsewhere: it stays (sound_again)
        job = self._rows("SELECT state FROM jobs WHERE song_id=?", (song_id,))
        if not job:
            return False  # only in a library that isn't analysed (any more)
        if job[0]["state"] != "failed":
            # Never made for it, as its library left it out until now: it's waiting already, and is first now. Its vocals
            # need its beats.
            return bool(self.wanting(what, [song_id]))
        if what == "vocals":  # the queue's work leaves these out: they're found again once the beats are there
            self.vocals_again([song_id])
        return self.queue(song_id, force=True)

    def ask_first(self, song_id):
        """What ``song_id`` lacks is done before what the other songs lack (1.11): it was asked for by itself."""
        self._asked.append(song_id)
        self.asks += 1

    def _asked_first(self, column):
        """SQL and its values, for the start of an ORDER BY: the songs asked for by themselves come first."""
        asked = list(self._asked)
        return (f"{column} IN (SELECT value FROM json_each(?)) DESC, ", (json.dumps(asked),)) if asked else ("", ())

    def sound_again(self, among=None):
        """Marks the sound of every song heard here (or of ``among``'s) to be heard again (what was taken over from elsewhere is left: it
        can't be heard again the same way). How many songs. Nothing is forgotten (0.46; it was deleted first before):
        each song's sound stays in use until it's heard again, and a song that couldn't be heard is tried once more."""
        these, values = self._of_these(among)
        with self._write():
            n = self.db.execute(f"UPDATE sound SET again = 1 WHERE source = 'beats' AND musicnn IS NOT NULL{these}", values).rowcount
            n += self.db.execute(f"DELETE FROM sound WHERE source = 'beats' AND musicnn IS NULL{these}", values).rowcount
        return n

    def sound_waiting(self):
        """How many songs' sound is marked to be heard again."""
        return self._rows("SELECT COUNT(*) AS n FROM sound WHERE again = 1")[0]["n"]

    # ---- songs that failed for a reason that passes (1.10) ----

    # Where each analysis keeps why a song failed: the task, the SQL that lists ``(song_id, why)``, and what makes the
    # song asked for again. The beats' go back in the queue instead (:meth:`queue`).
    FAILED_IN = (
        ("beats", "SELECT song_id, error AS why FROM jobs WHERE state = 'failed'", None),
        ("loudness", "SELECT song_id, error AS why FROM measures WHERE error IS NOT NULL",
         "DELETE FROM measures WHERE song_id = ? AND error IS NOT NULL"),
        ("sound", "SELECT song_id, error AS why FROM sound WHERE error IS NOT NULL AND musicnn IS NULL",
         "DELETE FROM sound WHERE song_id = ? AND error IS NOT NULL AND musicnn IS NULL"),
        ("styles", "SELECT song_id, label AS why FROM genres WHERE source = 'sound-failed'",
         "DELETE FROM genres WHERE song_id = ? AND source = 'sound-failed'"),
        ("vocals", "SELECT song_id, error AS why FROM vocals WHERE how = 'failed' AND version IS NOT 0",  # 0: asked for again
         "DELETE FROM vocals WHERE song_id = ? AND how = 'failed'"),
        ("maps", "SELECT song_id, error AS why FROM song_maps WHERE error IS NOT NULL",
         "DELETE FROM song_maps WHERE song_id = ? AND error IS NOT NULL"),
    )

    def failures(self, task):
        """``[(song_id, why)]`` of the songs whose ``task`` failed."""
        sql = next(sql for name, sql, _ in self.FAILED_IN if name == task)
        return [(r["song_id"], r["why"] or "") for r in self._rows(sql)]

    def failure_reasons(self, most=5):
        """``{task: {why: songs}}``, the ``most`` common reasons of each, for the debug report."""
        out = {}
        for task, sql, _ in self.FAILED_IN:
            rows = self._rows(f"SELECT why, COUNT(*) AS n FROM ({sql}) GROUP BY why ORDER BY n DESC, why LIMIT ?", (most,))
            if rows:
                out[task] = {r["why"] or "?": r["n"] for r in rows}
        return out

    def try_again(self, passes, tries, rest, now=None):
        """Asks again for the songs that failed for a reason that passes (``passes(why)``), each at most ``tries`` times
        for one task and not sooner than ``rest`` seconds after the last: ``{task: songs}``. What a song failed with
        is forgotten then, so its job finds it lacking and tries it as if for the first time."""
        now = time.time() if now is None else now
        out = {}
        for task, sql, forget in self.FAILED_IN:
            failed = [song_id for song_id, why in self.failures(task) if passes(why)]
            if not failed:
                continue
            # A song whose libraries leave this analysis out wouldn't be tried: it keeps its reason and its tries.
            left_out = {r["song_id"] for r in self._rows(
                f"SELECT f.song_id FROM ({sql}) f WHERE {skipped(task, 'f.song_id')}")}
            failed = [song_id for song_id in failed if song_id not in left_out]
            before = {r["song_id"]: r for r in self._rows("SELECT song_id, tries, at FROM retries WHERE task = ?", (task,))}
            due = [s for s in failed if s not in before or (before[s]["tries"] < tries and now - before[s]["at"] >= rest)]
            again = 0
            for song_id in due:
                if forget is None and not self.queue(song_id, force=True, only="beats" if self.only_beats(song_id) else None):
                    continue
                with self._write():
                    if forget is not None:
                        self.db.execute(forget, (song_id,))
                    self.db.execute("INSERT INTO retries (song_id, task, tries, at) VALUES (?, ?, 1, ?) "
                                    "ON CONFLICT (song_id, task) DO UPDATE SET tries = tries + 1, at = excluded.at",
                                    (song_id, task, now))
                again += 1
            if again:
                out[task] = again
        return out

    # ---- vocals (0.60, beats.vocals) ----

    def save_vocals(self, song_id, how, summary, version, seconds=None, error=None):
        with self._write():
            self.db.execute("INSERT OR REPLACE INTO vocals (song_id, how, summary, version, seconds, error, at) "
                            "VALUES (?,?,?,?,?,?,?)",
                            (song_id, how, json.dumps(summary) if summary is not None else None, version, seconds,
                             (error or None) and str(error)[:300], time.time()))

    def vocals_again(self, among=None):
        """Every song's vocals (or those of ``among``'s) are found again (0.60.2): what's kept stays in use until then, and songs that couldn't be
        read are tried once more. How many songs."""
        these, values = self._of_these(among)
        with self._write():
            return self.db.execute(f"UPDATE vocals SET version = 0, error = NULL WHERE 1{these}", values).rowcount

    def vocals_retry(self, error):
        """The songs whose vocals failed with just this ``error`` are tried again (1.12): how many."""
        with self._write():
            return self.db.execute("UPDATE vocals SET version = 0, error = NULL WHERE how = 'failed' AND error = ?",
                                   (error,)).rowcount

    def without_vocals(self, version, limit=20, again_none=False, need_voice=False, offset=0, sung=None):
        """Songs with their beats found whose vocals aren't known at ``version`` (not failed), newest first; with
        ``again_none``, also those kept as instrumental by the voice model without being separated; with
        ``need_voice``, only songs the voice model has scored (the table ``traits``, :mod:`beats.traits`); with ``sung``
        too, also those kept as instrumental that score at least that much (1.10: less is needed now than when they were kept)."""
        voice = " AND EXISTS (SELECT 1 FROM traits t WHERE t.song_id = j.song_id AND t.voice IS NOT NULL)" if need_voice else ""
        unsure = f" OR {self.UNSURE}" if need_voice and sung is not None else ""
        first, asked = self._asked_first("j.song_id")
        return [r["song_id"] for r in self._rows(
            "SELECT j.song_id FROM jobs j LEFT JOIN vocals v ON v.song_id = j.song_id WHERE j.state = 'done' AND "
            f"(v.song_id IS NULL OR v.version IS NOT ? OR (? AND v.how = 'none'){unsure}){voice} AND NOT {skipped('vocals', 'j.song_id')} "
            f"ORDER BY {first}v.song_id IS NOT NULL, j.finished_at DESC, j.song_id LIMIT ? OFFSET ?", (version, 1 if again_none else 0, *([sung] if unsure else []), *asked, limit, offset))]

    def vocals(self, song_ids):
        """``{song id: row}`` of ``vocals`` for the songs among ``song_ids`` that have one."""
        out, ids = {}, list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for r in self._rows(f"SELECT * FROM vocals WHERE song_id IN ({', '.join('?' for _ in chunk)})", chunk):
                out[r["song_id"]] = dict(r)
        return out

    def median_seconds(self, latest=100):
        """``{"vocal_seconds", "analysis_seconds"}``: the median seconds a song took, over the ``latest`` songs, to
        find its vocals and to be analysed (from starting it to done); None for either with no song yet (0.61)."""
        def median(values):
            values = sorted(v for v in values if v is not None and v >= 0)
            if not values:
                return None
            mid = len(values) // 2
            return round(values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2, 1)
        with self.lock:
            vocal = [r[0] for r in self.db.execute(
                "SELECT seconds FROM vocals WHERE how = 'separated' AND seconds IS NOT NULL ORDER BY at DESC LIMIT ?", (latest,))]
            analysis = [r[0] for r in self.db.execute(
                "SELECT finished_at - started_at FROM jobs WHERE state = 'done' AND \"only\" IS NULL AND started_at IS NOT NULL "
                "AND finished_at IS NOT NULL ORDER BY finished_at DESC LIMIT ?", (latest,))]
        return {"vocal_seconds": median(vocal), "analysis_seconds": median(analysis)}

    # A song kept as instrumental that scores at least so much as sung now (1.10: less is needed than when it was kept). To
    # three places, as :meth:`beats.traits.Traits.of` gives the score the song is judged by then.
    UNSURE = "(v.how = 'none' AND EXISTS (SELECT 1 FROM traits t WHERE t.song_id = j.song_id AND ROUND(t.voice, 3) >= ?))"

    def vocal_counts(self, version, sung=None):
        """``{"separated", "none", "failed", "waiting"}``: songs with their beats found, by how their vocals are known.
        With ``sung``, the songs :meth:`without_vocals` asks for again by it are waiting too."""
        unsure = f" OR {self.UNSURE}" if sung is not None else ""
        out = {"separated": 0, "none": 0, "failed": 0, "waiting": 0}
        for r in self._rows(f"SELECT CASE WHEN v.song_id IS NULL OR v.version IS NOT ?{unsure} THEN 'waiting' ELSE v.how END AS how, "
                            "COUNT(*) AS n FROM jobs j LEFT JOIN vocals v ON v.song_id = j.song_id WHERE j.state = 'done' "
                            f"AND NOT {skipped('vocals', 'j.song_id')} GROUP BY 1", (version, *([sung] if unsure else []))):
            out[r["how"]] = out.get(r["how"], 0) + r["n"]
        return out

    @staticmethod
    def _among(among, song):
        """SQL and its values: the song is one of ``among`` (ids), or nothing when it's None (0.81)."""
        if among is None:
            return "", ()
        ids = list(among)
        if not ids:
            return " AND 0", ()
        return f" AND {song} IN ({', '.join('?' for _ in ids)})", tuple(ids)

    def without_sound(self, limit=20, among=None, away=()):
        """Songs analysed for their beats whose sound isn't known (and that didn't fail to be heard), newest first.
        With ``among`` (0.81), only of those songs; not the ones that only servers in ``away`` have."""
        only, values = self._among(among, "j.song_id")
        had, servers = self._had_from(away, "j.song_id")
        first, asked = self._asked_first("j.song_id")
        return [r["song_id"] for r in self._rows(
            f"SELECT j.song_id FROM jobs j LEFT JOIN sound o ON o.song_id = j.song_id WHERE j.state IN {HAS_BEATS} AND "
            f"(o.song_id IS NULL OR o.again = 1) AND NOT {skipped('sound', 'j.song_id')}{only}{had} "
            f"ORDER BY {first}o.song_id IS NOT NULL, j.finished_at DESC, j.song_id LIMIT ?", (*values, *servers, *asked, limit))]

    def sound_sources(self, server=None):
        """``{"audiomuse": n, "beats": n, "failed": n}``: where each of ``server``'s songs' sound came from."""
        of, args = self._of(server, "o.song_id")
        out = {"audiomuse": 0, "beats": 0, "failed": 0}
        for r in self._rows("SELECT CASE WHEN o.musicnn IS NULL THEN 'failed' ELSE COALESCE(o.source, 'audiomuse') END "
                            f"AS source, COUNT(*) AS n FROM sound o WHERE 1=1{of} GROUP BY 1", args):
            out[r["source"]] = out.get(r["source"], 0) + r["n"]
        return out

    def sound_vectors(self, column="musicnn", among=None):
        """Every song with a ``column`` vector (only of the songs ``among``, when given), with what's said of it in an
        answer: rows of ``{"song_id", "vector" (bytes), "title", "artist", "album", "album_artist", "other"}``, by song
        id."""
        if column not in ("musicnn", "clap"):
            raise ValueError(column)
        sql = (f"SELECT o.song_id, o.{column} AS vector, s.title, s.artist, s.album, o.album_artist, o.other "
               f"FROM sound o JOIN songs s ON s.id=o.song_id WHERE o.{column} IS NOT NULL")
        if among is None:
            return self._rows(sql + " ORDER BY o.song_id")
        out, ids = [], sorted(set(among))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            out += self._rows(f"{sql} AND o.song_id IN ({', '.join('?' for _ in chunk)}) ORDER BY o.song_id", chunk)
        return out

    def song_names(self):
        """``{song id: (title, artist, album)}`` of every song, as the last library read left them."""
        return {r["id"]: (r["title"], r["artist"], r["album"])
                for r in self._rows("SELECT id, title, artist, album FROM songs")}

    def clap_of(self, song_ids):
        """``{song id: its CLAP vector (bytes)}`` of the songs among ``song_ids`` that have one."""
        out, ids = {}, list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for r in self._rows(f"SELECT song_id, clap FROM sound WHERE clap IS NOT NULL AND song_id IN ({', '.join('?' for _ in chunk)})", chunk):
                out[r["song_id"]] = r["clap"]
        return out

    def sound_rows(self, song_ids):
        """``{song id: its sound without the vectors}`` of the songs among ``song_ids`` that have one."""
        out, ids = {}, list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for r in self._rows("SELECT o.song_id, o.key, o.scale, o.moods, o.other, o.energy, o.album_artist, "
                                "o.year, o.fp, o.source, s.title, s.artist, s.album FROM sound o JOIN songs s ON s.id=o.song_id "
                                f"WHERE o.song_id IN ({', '.join('?' for _ in chunk)})", chunk):
                out[r["song_id"]] = r
        return out

    def energy_old_scale(self):
        """Whether the energies taken over from AudioMuse-AI are on its old scale (beats.drive.old_scale): looked at
        once for each change of the sound table."""
        seen = getattr(self, "_old_scale", None)
        if seen is None or seen[0] != self.sound_changes:
            from .drive import old_scale

            energies = [r["energy"] for r in self._rows("SELECT energy FROM sound WHERE source != 'beats' AND energy IS NOT NULL")]
            seen = self._old_scale = (self.sound_changes, old_scale(energies))
        return seen[1]

    def sound_counts(self, server=None):
        """``{"songs", "sound", "words", "wanted", "heard"}``: ``server``'s songs, how many have their sound, how many
        the vector the search by words needs; and, of the songs some library of their own wants the sound for
        (``wanted``), how many have it (``heard``). The page counts with the last two (0.47.1), so its "of" follows
        the libraries' choices: a library left out of Sound isn't in it."""
        of, args = self._of(server)
        left_out = skipped("sound", "s.id")
        row = self._rows("SELECT COUNT(*) AS songs, COUNT(o.musicnn) AS sound, COUNT(o.clap) AS words, "
                         f"COALESCE(SUM(CASE WHEN NOT {left_out} THEN 1 ELSE 0 END), 0) AS wanted, "
                         f"COALESCE(SUM(CASE WHEN o.musicnn IS NOT NULL AND NOT {left_out} THEN 1 ELSE 0 END), 0) AS heard "
                         f"FROM songs s LEFT JOIN sound o ON o.song_id=s.id WHERE 1=1{of}", args)[0]
        return row

    def server_song_ids(self, server, among=None):
        """The ids here of the songs ``server`` has (only of the songs ``among``, when given)."""
        if among is None:
            return {r["song_id"] for r in self._rows("SELECT DISTINCT song_id FROM links WHERE server=?", (server,))}
        out, ids = set(), list(among)
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            out.update(r["song_id"] for r in self._rows(
                f"SELECT DISTINCT song_id FROM links WHERE server=? AND song_id IN ({', '.join('?' for _ in chunk)})",
                (server, *chunk)))
        return out

    # ---- songs and genres ----

    def add_song(self, song, folder=None, source="tag", server=MAIN):
        """Adds or updates ``song`` (from a server's ``song_from``) of ``server``'s library ``folder``, without
        queueing it; its genres replace that source's. The song's id here."""
        with self._write():
            song_id = self._link(server, folder, song, source, (), None)[0]
        self.song_changes += 1
        return song_id

    def add_songs(self, songs, folder=None, source="tag", server=MAIN):
        """Adds or updates many songs at once (a whole library) and queues the ones never analysed: their ids."""
        return self.link_songs(server, folder, songs, source=source)["queued"]

    def link_songs(self, server, folder, songs, twins=(), source="tag"):
        """A library of ``server`` as just read: each song is one already here (it keeps its link, or is found by its
        file or tags, :mod:`beats.match`; for another user of the same server, ``twins``, by its id) or a new one,
        queued. ``{"songs", "queued": [ids], "matched": {"path", "tags", "title", "user"}}``: how many were found
        here for the first time, by what."""
        queued, matched = [], {}
        with self._write():
            before = self.db.total_changes
            for song in songs:
                song_id, how = self._link(server, folder, song, source, twins, queued)
                if how:
                    matched[how] = matched.get(how, 0) + 1
            if queued and self._apply_skips():
                still = {r["song_id"] for r in self.db.execute("SELECT song_id FROM jobs WHERE state='queued'")}
                queued = [i for i in queued if i in still]
            changed = self.db.total_changes != before
        # What's kept in memory of the songs (their names, Listening's artists and lengths) is old now. Counted once it's
        # written (1.4.5): who looked while it was being written kept the old names until the next library read. Only
        # when the read brought something else than was here (1.12.1): each read, every six hours, had everything made
        # from the songs worked out again, and whoever opened the app next waited beside it.
        if changed:
            self.library_changes += 1
            self.song_changes += 1
        return {"songs": len(songs), "queued": queued, "matched": matched}

    def _link(self, server, folder, song, source, twins, queued):
        """One song of a server's library, inside a change: ``(its id here, how it was found here or None)``."""
        item_id = song["id"]
        row = self.db.execute("SELECT song_id FROM links WHERE server=? AND item_id=?", (server, item_id)).fetchone()
        how = None
        if row is not None:
            song_id = row["song_id"]
            if folder is not None:
                self.db.execute("UPDATE links SET folder=? WHERE server=? AND item_id=? AND folder IS NOT ?",
                                (folder, server, item_id, folder))
        else:
            song_id, how = self._find(server, song, twins)
            if song_id is None:
                # Its id here is the server's own, as always; with the server's name before it when another has that id.
                taken = self.db.execute("SELECT 1 FROM songs WHERE id=?", (item_id,)).fetchone()
                song_id = f"{server}:{item_id}" if taken else item_id
                self._save_song(song_id, song, folder, server)
            self.db.execute("INSERT OR REPLACE INTO links (server, item_id, song_id, folder) VALUES (?,?,?,?)",
                            (server, item_id, song_id, folder))
        home = self.db.execute("SELECT COALESCE(server, ?) FROM songs WHERE id=?", (MAIN, song_id)).fetchone()
        if home is None:  # a link whose song was removed: the song again
            self._save_song(song_id, song, folder, server)
        elif home[0] == server and how is None:
            self._save_song(song_id, song, folder, server)  # its home's tags are the song's
        elif song.get("path"):
            # A song found on another server keeps its own tags; a path it lacked (read before 0.23) is taken.
            self.db.execute("UPDATE songs SET path=?, tail=? WHERE id=? AND path IS NULL",
                            (song["path"], match.tail(song["path"]), song_id))
        if home is None or home[0] == server and how is None:
            # Written only when they differ (0.94.1): each read of the library used to rewrite every song's, so the
            # count of changes below (``genres_changed``) moved with nothing changed.
            labels = list(dict.fromkeys(song.get("genres") or []))
            had = {r[0] for r in self.db.execute("SELECT label FROM genres WHERE song_id=? AND source=?", (song_id, source))}
            if had != set(labels):
                self.db.execute("DELETE FROM genres WHERE song_id=? AND source=?", (song_id, source))
                for label in labels:
                    self.db.execute("INSERT OR REPLACE INTO genres VALUES (?,?,?,?)", (song_id, source, label, 1.0))
        if queued is not None and self.db.execute(
                "INSERT OR IGNORE INTO jobs (song_id, state, queued_at) VALUES (?, 'queued', ?)",
                (song_id, time.time())).rowcount:
            queued.append(song_id)
        return song_id, how

    def _find(self, server, song, twins):
        """The song here that a server's new item is: ``(id, how)``, or ``(None, None)`` for a song of its own. Never
        a song the server already has under another id: two items of one server are two songs."""
        def free(song_id):
            return not self.db.execute("SELECT 1 FROM links WHERE server=? AND song_id=?", (server, song_id)).fetchone()

        for twin in twins:  # another user of the same server: the same id is the same song
            row = self.db.execute("SELECT song_id FROM links WHERE server=? AND item_id=?", (twin, song["id"])).fetchone()
            if row is not None and free(row["song_id"]):
                return row["song_id"], "user"

        def by(column):
            return lambda key: [dict(r) for r in self.db.execute(
                f"SELECT id, path, duration FROM songs WHERE {column}=?", (key,)) if free(r["id"])] if key else []

        return match.choose(song, by("tail"), by("meta"), by("loose"))

    # What a library read says of a song here already: each column and what it becomes (what's known stays where the read
    # doesn't say). Written only when one of them differs (1.12.1), so a read that brings nothing new changes nothing.
    READ_AGAIN = {**{c: f"excluded.{c}" for c in ("title", "artist", "album", "duration", "suffix", "tag_bpm", "meta", "loose")},
                  **{c: f"COALESCE(excluded.{c}, songs.{c})" for c in ("folder", "path", "tail", "artists")}}
    SAVE_SONG = ("INSERT INTO songs (id, title, artist, album, duration, suffix, tag_bpm, folder, added_at, path, tail, meta, "
                 "loose, server, artists) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                 + ", ".join(f"{c}={new}" for c, new in READ_AGAIN.items())
                 + " WHERE " + " OR ".join(f"songs.{c} IS NOT {new}" for c, new in READ_AGAIN.items()))

    def _save_song(self, song_id, song, folder, server):
        artists = [str(a).strip() for a in song.get("artists") or [] if str(a or "").strip()]
        self.db.execute(
            self.SAVE_SONG,
            (song_id, song["title"], song["artist"], song["album"], song["duration"], song["suffix"],
             song["tag_bpm"], folder, time.time(), song.get("path"), match.tail(song.get("path")), match.meta(song),
             match.loose(song), None if server == MAIN else server, json.dumps(artists) if artists else None))

    # ---- a server's ids for the songs, and the songs of a server's ids ----

    def resolve(self, ids, server=None):
        """``{given id: song id here}`` of the ids a caller has (a server's own; ``server``'s first when two servers
        use the same id), leaving out those nothing here goes by."""
        out, ids = {}, list(dict.fromkeys(ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ", ".join("?" for _ in chunk)
            for r in self._rows(f"SELECT item_id, server, song_id FROM links WHERE item_id IN ({marks})", chunk):
                if r["item_id"] not in out or r["server"] == server:
                    out[r["item_id"]] = r["song_id"]
            for r in self._rows(f"SELECT id FROM songs WHERE id IN ({marks})", chunk):
                out.setdefault(r["id"], r["id"])
        return out

    def links_of(self, server):
        """``[(song id here, server's id for it, library)]`` of every song ``server`` has."""
        return [(r["song_id"], r["item_id"], str(r["folder"] or "")) for r in self._rows(
            "SELECT song_id, item_id, folder FROM links WHERE server=?", (server,))]

    def item_ids(self, song_ids, server):
        """``{song id here: server's id for it}`` of the songs ``server`` has."""
        out, ids = {}, list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for r in self._rows("SELECT song_id, item_id FROM links WHERE server=? AND song_id IN "
                                f"({', '.join('?' for _ in chunk)})", (server, *chunk)):
                out.setdefault(r["song_id"], r["item_id"])
        return out

    def where(self, song_id):
        """Where a song can be had: ``[(server, its id there)]``, the server it came from first."""
        rows = self._rows("SELECT l.server, l.item_id, COALESCE(s.server, ?) AS home FROM links l "
                          "LEFT JOIN songs s ON s.id=l.song_id WHERE l.song_id=?", (MAIN, song_id))
        rows.sort(key=lambda r: (r["server"] != r["home"], r["server"] != MAIN, r["server"]))
        return [(r["server"], r["item_id"]) for r in rows]

    def server_counts(self):
        """``{server: songs}``: how many songs each server has here."""
        return {r["server"]: r["n"] for r in self._rows("SELECT server, COUNT(*) AS n FROM links GROUP BY server")}

    @staticmethod
    def _of(server, column="s.id"):
        """SQL (and its value) that keeps only ``server``'s songs; nothing for every server's."""
        return ("", ()) if server is None else (f" AND {column} IN (SELECT song_id FROM links WHERE server=?)", (server,))

    def set_genres(self, song_id, source, labels, weights=None):
        with self._write():
            self.db.execute("DELETE FROM genres WHERE song_id=? AND source=?", (song_id, source))
            if source == "sound":  # heard again: the doubted styles go
                self.db.execute("DELETE FROM genres WHERE song_id=? AND source='sound-doubted'", (song_id,))
            for i, label in enumerate(labels):
                weight = weights[i] if weights else 1.0
                self.db.execute("INSERT OR REPLACE INTO genres VALUES (?,?,?,?)", (song_id, source, label, weight))
        # Counted once it's written (1.7.1): an answer worked out in between was kept as if it had the change.
        self.genre_changes += 1

    # ---- genres (beats.genres): the styles each song's sound has, and its tags beside them ----

    def songs_without_style(self, limit=50, away=()):
        """Songs of the chosen libraries whose sound hasn't been given styles yet (nor failed to): the next ones for
        the style model, analysed songs first. Not the songs that only servers in ``away`` have."""
        had, servers = self._had_from(away, "s.id")
        first, asked = self._asked_first("s.id")
        return [r["id"] for r in self._rows(
            "SELECT s.id FROM songs s LEFT JOIN jobs j ON j.song_id=s.id WHERE NOT EXISTS (SELECT 1 FROM genres g "
            "WHERE g.song_id=s.id AND g.source IN ('sound', 'sound-failed')) AND COALESCE(j.state, '') != 'failed' "
            f"AND NOT {skipped('styles', 's.id')}{had} ORDER BY {first}CASE j.state WHEN 'done' THEN 0 ELSE 1 END, s.id LIMIT ?", (*servers, *asked, limit))]

    def style_counts(self, server=None):
        """``{"done", "failed", "total"}``: songs with styles from their sound, songs whose sound couldn't be, of all
        (``server``'s songs only, when given)."""
        of, value = self._of(server, "song_id")
        rows = self._rows("SELECT source, COUNT(DISTINCT song_id) AS n FROM genres WHERE source IN ('sound', "
                          f"'sound-failed'){of} GROUP BY source", value)
        by = {r["source"]: r["n"] for r in rows}
        of, value = self._of(server)
        total = self._rows("SELECT COUNT(*) AS n FROM songs s LEFT JOIN jobs j ON j.song_id=s.id "
                           f"WHERE COALESCE(j.state, '') != 'failed' AND NOT {skipped('styles', 's.id')}{of}",
                           value)[0]["n"]  # a failed song has no sound to hear; one left out isn't asked
        return {"done": by.get("sound", 0), "failed": by.get("sound-failed", 0), "total": total}

    def tag_genres(self, limit=300):
        """The songs' own genre tags, most songs first: ``["Hard Rock", …]`` (the genres Siansa shows without Siansa Beats)."""
        return [r["label"] for r in self._rows(
            "SELECT label, COUNT(*) AS n FROM genres WHERE source='tag' GROUP BY label ORDER BY n DESC LIMIT ?", (limit,))]

    def genre_rows(self, song_ids=None, sources=("sound", "tag")):
        """``{song_id: {source: [(label, weight)]}}`` of ``song_ids`` (every song when ``None``)."""
        out = {}
        marks = ", ".join("?" for _ in sources)
        where, args = f"source IN ({marks})", list(sources)
        if song_ids is not None:
            song_ids = list(song_ids)[:900]
            where += f" AND song_id IN ({', '.join('?' for _ in song_ids)})"
            args += song_ids
        for r in self._rows(f"SELECT song_id, source, label, weight FROM genres WHERE {where} ORDER BY weight DESC",
                            tuple(args)):
            out.setdefault(r["song_id"], {}).setdefault(r["source"], []).append((r["label"], r["weight"]))
        return out

    # A song is in a style's genre when its sound scores it ``minimum`` or more and the style is among its ``rank``
    # best (fewer styles above it than ``rank``), and always in its best one. Takes (minimum, rank).
    # 'sound-doubted': styles from a GPU found to disagree with the CPU (0.37.1), still used until heard again.
    HEARD = ("g.source IN ('sound', 'sound-doubted') AND ((g.weight >= ? AND (SELECT COUNT(*) FROM genres b WHERE "
             "b.song_id = g.song_id AND b.source = g.source AND b.weight > g.weight) < ?) OR NOT EXISTS (SELECT 1 FROM "
             "genres b WHERE b.song_id = g.song_id AND b.source = g.source AND b.weight > g.weight))")

    def styles_again(self, among=None):
        """Every song's styles (or those of ``among``'s) are heard again: they stay in use until then (:meth:`doubt_styles`), and songs that
        couldn't be heard are tried once more. How many songs."""
        these, values = self._of_these(among)
        with self._write():
            n = self.db.execute("SELECT COUNT(DISTINCT song_id) AS n FROM genres WHERE source IN ('sound', 'sound-doubted', "
                                f"'sound-failed'){these}", values).fetchone()["n"]
            self.doubt_styles(among)
            self.db.execute(f"DELETE FROM genres WHERE source='sound-failed'{these}", values)
        return n

    def doubt_styles(self, among=None):
        """Marks every song's styles (or those of ``among``'s) as doubted (the GPU that gave them disagreed with the CPU, 0.37.1): they stay in
        use, and each song is heard again on the CPU, which replaces them. How many songs."""
        these, values = self._of_these(among)
        with self._write():
            n = self.db.execute(f"SELECT COUNT(DISTINCT song_id) AS n FROM genres WHERE source='sound'{these}", values).fetchone()["n"]
            self.db.execute(f"UPDATE genres SET source='sound-doubted' WHERE source='sound'{these}", values)
        if n:
            self.genre_changes += 1
        return n

    def doubted_styles(self):
        """How many songs still have the styles of the model before (a switch under way, 0.58): in use until heard again."""
        return self._rows("SELECT COUNT(DISTINCT song_id) AS n FROM genres WHERE source='sound-doubted'")[0]["n"]

    def heard_of(self, song_ids, minimum, rank):
        """``{song id: [(label, weight)]}``: the genres each of ``song_ids`` is in by its sound, its best first."""
        out, ids = {}, list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ", ".join("?" for _ in chunk)
            for r in self._rows(f"SELECT g.song_id AS id, g.label AS label, g.weight AS w FROM genres g WHERE {self.HEARD} "
                                f"AND g.song_id IN ({marks}) ORDER BY g.weight DESC, g.label", (minimum, rank, *chunk)):
                out.setdefault(r["id"], []).append((r["label"], r["w"]))
        return out

    def drop_votes(self):
        """Removes the genres voted from sound and tags together (before 0.28). How many rows went."""
        with self._write():
            gone = self.db.execute("DELETE FROM genres WHERE source='vote'").rowcount
        if gone:
            self.genre_changes += 1
        return gone

    def genres(self, song_id):
        return self._rows("SELECT source, label, weight FROM genres WHERE song_id=? ORDER BY source, weight DESC, label",
                          (song_id,))

    def song(self, song_id):
        rows = self._rows("SELECT * FROM songs WHERE id=?", (song_id,))
        return rows[0] if rows else None

    def song_ids(self):
        return [r["id"] for r in self._rows("SELECT id FROM songs")]

    GONE_WITH_A_SONG = (("songs", "id"), ("genres", "song_id"), ("jobs", "song_id"), ("results", "song_id"),
                        ("marks", "song_id"), ("measures", "song_id"), ("links", "song_id"), ("sound", "song_id"),
                        # 0.78.4: a song's map goes with it (they stayed behind before).
                        ("song_maps", "song_id"),
                        # 0.80: what the app's grid check said of it, and how its grid was fixed.
                        ("grid_reports", "song_id"), ("grid_fixes", "song_id"), ("retries", "song_id"))

    def remove(self, song_id):
        with self._write():
            for table, key in self.GONE_WITH_A_SONG:
                self.db.execute(f"DELETE FROM {table} WHERE {key}=?", (song_id,))
        self.genre_changes += 1
        self._sound_changed()
        self.library_changes += 1
        self.song_changes += 1

    def remove_folder(self, folder, server=MAIN):
        """Forgets library ``folder`` of ``server``: the songs only it had go, with their results, marks and place in
        the queue; a song another server (or library) has too stays, analysed. The number of songs it had (nothing
        changes on the server)."""
        return self._unlink("server=? AND folder=?", (server, folder))

    def remove_server(self, server):
        """Forgets ``server``: as :meth:`remove_folder`, for all of its libraries."""
        return self._unlink("server=?", (server,))

    def without_path(self, server, item_ids):
        """Which of ``server``'s ``item_ids`` have no file path kept here: new to it, or read before paths were kept."""
        kept = {r["item_id"] for r in self._rows(
            "SELECT l.item_id FROM links l JOIN songs s ON s.id = l.song_id WHERE l.server = ? AND s.path IS NOT NULL",
            (server,))}
        return {i for i in item_ids if i not in kept}

    def gone_from(self, server, folder, item_ids):
        """The ids ``server``'s library ``folder`` had here that aren't among ``item_ids`` (what it has now)."""
        now = set(item_ids)
        return [r["item_id"] for r in self._rows("SELECT item_id FROM links WHERE server=? AND folder=?",
                                                 (server, str(folder))) if r["item_id"] not in now]

    def remove_items(self, server, item_ids):
        """Forgets ``server``'s songs ``item_ids`` (gone from it): a song no server has any more goes with everything
        known about it; one another server still has stays. How many songs went altogether."""
        before = len(self._rows("SELECT id FROM songs"))
        ids = list(dict.fromkeys(item_ids))
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            self._unlink(f"server=? AND item_id IN ({', '.join('?' for _ in chunk)})", (server, *chunk))
        return before - len(self._rows("SELECT id FROM songs"))

    def _unlink(self, where, args):
        with self._write():
            ids = [r[0] for r in self.db.execute(f"SELECT DISTINCT song_id FROM links WHERE {where}", args)]
            self.db.execute(f"DELETE FROM links WHERE {where}", args)
            for song_id in ids:
                left = self.db.execute("SELECT server, folder FROM links WHERE song_id=? ORDER BY server=? DESC, server "
                                       "LIMIT 1", (song_id, MAIN)).fetchone()
                if left is None:
                    for table, key in self.GONE_WITH_A_SONG:
                        self.db.execute(f"DELETE FROM {table} WHERE {key}=?", (song_id,))
                else:  # it lives on where it still is
                    self.db.execute("UPDATE songs SET server=?, folder=? WHERE id=?",
                                    (None if left["server"] == MAIN else left["server"], left["folder"], song_id))
        self.genre_changes += 1
        if ids:  # the songs in memory, and which of them each server has
            self._sound_changed()
            self.library_changes += 1
            self.song_changes += 1
        return len(ids)

    def quick_check(self):
        """SQLite's ``quick_check``: ``"ok"``, or what it found."""
        answer = [str(r["quick_check"]) for r in self._rows("PRAGMA quick_check")]
        return "ok" if answer == ["ok"] else "; ".join(answer)

    def song_count(self):
        return self._rows("SELECT COUNT(*) AS n FROM songs")[0]["n"]

    def items_of(self, server, song_ids):
        """``server``'s ids for ``song_ids``."""
        song_ids = list(song_ids)
        found = set()
        for start in range(0, len(song_ids), 400):
            chunk = song_ids[start:start + 400]
            found.update(r["item_id"] for r in self._rows(
                f"SELECT item_id FROM links WHERE server=? AND song_id IN ({', '.join('?' for _ in chunk)})",
                (server, *chunk)))
        return found

    def integrity(self):
        """The database looked over before an analysis (0.40): SQLite's ``quick_check`` (``"ok"`` or what it found),
        the rows of songs that no longer exist taken away (``{"orphans": {table: removed}}``) and the file's size."""
        quick = self.quick_check()
        orphans = {}
        with self._write():
            for table, key in self.GONE_WITH_A_SONG:
                if table == "songs":
                    continue
                removed = self.db.execute(f"DELETE FROM {table} WHERE {key} NOT IN (SELECT id FROM songs)").rowcount
                if removed:
                    orphans[table] = removed
        if orphans:
            self.genre_changes += 1
            self._sound_changed()
        size = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                size += os.path.getsize(self.path + suffix)
            except OSError:
                pass
        return {"quick_check": quick, "orphans": orphans, "size": size}

    # ---- the queue ----

    def queue(self, song_id, force=False, only=None):
        """Puts the song in the queue; with ``force`` also when it's done or failed. True when it was queued. ``only``
        "beats" (1.11): nothing but its beats is worked out; one waiting like that is asked for whole without it."""
        with self._write():
            row = self.db.execute('SELECT state, "only" FROM jobs WHERE song_id=?', (song_id,)).fetchone()
            if force and only is None and row and row["state"] == "queued" and row["only"]:
                self.db.execute('UPDATE jobs SET "only" = NULL WHERE song_id=?', (song_id,))
                return True
            if row and (row["state"] == "queued" or row["state"] in BUSY):
                return False
            if row and not force:
                return False
            if self.db.execute(f"SELECT 1 FROM songs WHERE id=? AND {skipped('beats', 'id')}", (song_id,)).fetchone():
                return False  # its library leaves the beats out
            self.db.execute("INSERT OR REPLACE INTO jobs (song_id, state, step, queued_at, started_at, finished_at, error, \"only\")"
                            " VALUES (?, 'queued', NULL, ?, NULL, NULL, NULL, ?)", (song_id, time.time(), only))
            return True

    def only_beats(self, song_id):
        """Whether the song's job is for its beats alone (1.11)."""
        rows = self._rows('SELECT "only" FROM jobs WHERE song_id=?', (song_id,))
        return bool(rows) and rows[0]["only"] == "beats"

    def _next(self, had="", values=()):
        """SQL and its values: the next song in the queue, those asked for by themselves first."""
        first, asked = self._asked_first("song_id")
        return f"SELECT song_id FROM jobs WHERE state='queued'{had} ORDER BY {first}queued_at, song_id LIMIT 1", (*values, *asked)

    def next_queued(self):
        rows = self._rows(*self._next())
        return rows[0]["song_id"] if rows else None

    @staticmethod
    def _had_from(away, column="jobs.song_id"):
        """SQL and its values: the song in ``column`` is on a server that isn't one of ``away`` (their ids)."""
        if not away:
            return "", ()
        there = f"EXISTS (SELECT 1 FROM links l WHERE l.song_id={column} AND l.server NOT IN ({', '.join('?' for _ in away)}))"
        if MAIN not in away:  # a song without a link is the first server's
            there += f" OR NOT EXISTS (SELECT 1 FROM links l WHERE l.song_id={column})"
        return f" AND ({there})", tuple(away)

    def claim_next(self, away=()):
        """The next song in the queue, marked as being downloaded in the same step, so no two workers take it. Songs
        that only servers in ``away`` have stay where they are in it."""
        had, servers = self._had_from(away)
        with self._write():
            row = self.db.execute(*self._next(had, servers)).fetchone()
            if not row:
                return None
            self.db.execute("UPDATE jobs SET state='downloading', step='downloading', started_at=? WHERE song_id=?",
                            (time.time(), row["song_id"]))
            return row["song_id"]

    def unqueue_except(self, folders, server=MAIN):
        """Takes ``server``'s songs of every library but ``folders`` out of the queue (those done stay, and those
        another server has in a chosen library of its own): the number taken."""
        folders = list(folders)
        with self._write():
            return self.db.execute(
                "DELETE FROM jobs WHERE state='queued' AND song_id IN (SELECT song_id FROM links WHERE server=? "
                "AND folder IS NOT NULL" + (f" AND folder NOT IN ({', '.join('?' for _ in folders)})" if folders else "")
                + ") AND song_id NOT IN (SELECT song_id FROM links WHERE server<>?"
                + (f" OR folder IN ({', '.join('?' for _ in folders)})" if folders else "") + ")",
                (server, *folders, server, *folders)).rowcount

    def folder_counts(self, server=MAIN):
        """``{folder: {"songs", "done"}}``: each of ``server``'s libraries' songs here, and how many are analysed."""
        rows = self._rows(f"SELECT l.folder, COUNT(*) AS songs, SUM(j.state IN {HAS_BEATS}) AS done FROM links l "
                          "LEFT JOIN jobs j ON j.song_id=l.song_id WHERE l.server=? GROUP BY l.folder", (server,))
        return {r["folder"]: {"songs": r["songs"], "done": r["done"] or 0} for r in rows if r["folder"] is not None}

    # ---- what a library is left out of (0.40) ----

    def skips(self, server=MAIN):
        """``{folder: [tasks]}``: what each of ``server``'s libraries is left out of (libraries in nothing aren't listed)."""
        out = {}
        for r in self._rows("SELECT folder, task FROM library_skips WHERE server=? ORDER BY folder, task", (server,)):
            out.setdefault(r["folder"], []).append(r["task"])
        return out

    def wanted(self, song_id):
        """The tasks some library of the song wants: a set from :data:`TASKS` (all of them for a song in no library)."""
        rows = self._rows("SELECT " + ", ".join(f"NOT {skipped(t, ':id')} AS {t}" for t in TASKS), {"id": song_id})
        return {t for t in TASKS if rows and rows[0][t]}

    def set_skips(self, server, folder, tasks):
        """Leaves ``server``'s library ``folder`` out of ``tasks`` (and in everything else): songs whose beats are no
        longer wanted leave the queue, those wanted again join it. ``{"skipped", "queued"}``: how many moved."""
        tasks = [t for t in dict.fromkeys(tasks) if t in TASKS]
        with self._write():
            self.db.execute("DELETE FROM library_skips WHERE server=? AND folder=?", (server, str(folder)))
            self.db.executemany("INSERT INTO library_skips VALUES (?,?,?)", [(server, str(folder), t) for t in tasks])
            return self._apply_skips()

    def _apply_skips(self):
        """Inside a change: songs queued, or failed (1.11: they got nothing else done), whose every library leaves the beats out are marked ``skipped``; skipped
        songs some library wants again are queued. ``{"skipped", "queued"}``, or None when nothing moved."""
        now = time.time()
        out = self.db.execute(f"UPDATE jobs SET state='skipped', step=NULL, error=NULL, finished_at=? WHERE state IN ('queued', 'failed') AND "
                              f"{skipped('beats', 'jobs.song_id')}", (now,)).rowcount
        back = self.db.execute(f"UPDATE jobs SET state='queued', queued_at=?, finished_at=NULL WHERE state='skipped' AND "
                               f"NOT {skipped('beats', 'jobs.song_id')}", (now,)).rowcount
        return {"skipped": out, "queued": back} if out or back else None

    # ---- settings ----

    def listening_facts(self):
        """``({song id: year}, {song id: style}, {song id: heard})`` for Listening's genres and decades (0.59) and the
        mixes: a song's year from its file; its style, the strongest the sound gave (``Electronic---House``), else its
        file's first genre tag; and the styles the sound gave alone."""
        years = {r["song_id"]: r["year"] for r in self._rows("SELECT song_id, year FROM sound WHERE year BETWEEN 1900 AND 2100")}
        # One row for each song, the strongest picked by SQLite (a big library has fifteen styles for each of its songs:
        # 700,000 rows read here one by one took over a second), one source at a time: its index has the songs in order.
        same, styles, weights = {}, {}, {}
        for source in ("sound", "sound-doubted"):
            for r in self._rows("SELECT song_id, label, MAX(weight) AS weight FROM genres WHERE source=? GROUP BY song_id", (source,)):
                if r["weight"] > weights.get(r["song_id"], -1):
                    styles[r["song_id"]], weights[r["song_id"]] = same.setdefault(r["label"], r["label"]), r["weight"]
        heard = dict(styles)
        for r in self._rows("SELECT song_id, label, MIN(rowid) FROM genres WHERE source='tag' GROUP BY song_id"):
            styles.setdefault(r["song_id"], same.setdefault(r["label"], r["label"]))
        return years, styles, heard

    def _version(self):
        """A number that moves whenever anything is written to the database, by this service or from outside (the
        password tool, ``python -m beats.reset``); None when it can't be said (a database in memory). SQLite's own
        ``data_version``, asked of a connection that does nothing else: it reads no page of the database."""
        if self._watch is None:
            return None
        with self._watch_lock:
            return self._watch.execute("PRAGMA data_version").fetchone()[0]

    def setting(self, key, default=None):
        """What's kept under ``key``. Answered from memory while nothing was written to the database since it was
        read (0.101.1: GET /api/status took 1.2 s each time, "the rest 1.0 s": every
        request reads a handful of settings, and each read waited its turn for a database reader behind the counts
        over all songs). Its text is kept, not the value: each ask has its own."""
        version = None if getattr(self._writing, "depth", 0) else self._version()
        if version is None:  # inside a change (this thread reads its own), or a database without versions
            rows = self._rows("SELECT value FROM settings WHERE key=?", (key,))
            return json.loads(rows[0]["value"]) if rows else default
        kept = self._settings.get(key)
        if kept is None or kept[0] != version:
            rows = self._rows("SELECT value FROM settings WHERE key=?", (key,))
            # Marked with the version from before the read: a change written meanwhile is read at the next ask.
            kept = self._settings[key] = (version, rows[0]["value"] if rows else None)
        return json.loads(kept[1]) if kept[1] is not None else default

    def set_setting(self, key, value, counted=True):
        with self._write(counted):
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))

    def set_state(self, song_id, state, error=None):
        now = time.time()
        with self._write():
            if state in BUSY:
                self.db.execute("UPDATE jobs SET state=?, step=?, started_at=COALESCE(started_at, ?) WHERE song_id=?",
                                (state, state, now, song_id))
            else:
                self.db.execute("UPDATE jobs SET state=?, step=NULL, finished_at=?, error=? WHERE song_id=?",
                                (state, now, error, song_id))

    def has_queued(self, away=()):
        """Whether any song waits for its beats (0.78.2): asked before each song given its map, where :meth:`counts`
        took a few tenths of a second on a big library. Not the songs that only servers in ``away`` have."""
        had, servers = self._had_from(away)
        return bool(self._rows(f"SELECT EXISTS (SELECT 1 FROM jobs WHERE state='queued'{had}) AS q", servers)[0]["q"])

    def counts(self, server=None):
        """``{state: songs, "songs": all}`` of the queue (``server``'s songs only, when given)."""
        of, value = self._of(server, "song_id")
        rows = self._rows(f"SELECT state, COUNT(*) AS n FROM jobs WHERE 1{of} GROUP BY state", value)
        counts = {r["state"]: r["n"] for r in rows}
        of, value = self._of(server, "id")
        counts["songs"] = self._rows(f"SELECT COUNT(*) AS n FROM songs WHERE 1{of}", value)[0]["n"]
        return counts

    # ---- results ----

    def save_result(self, song_id, model, values, beats, downbeats, levels=None):
        """``levels``: the sound's levels (:func:`beats.features.measure`); ``None`` saves an empty ``""``, so a
        song whose sound couldn't be measured isn't asked for again."""
        with self._write():
            self.db.execute(
                f"INSERT OR REPLACE INTO results (song_id, model, {', '.join(RESULT_FIELDS)}, analysed_at, beats, downbeats,"
                f" levels) VALUES (?, ?, {', '.join('?' for _ in RESULT_FIELDS)}, ?, ?, ?, ?)",
                (song_id, model, *[_column(f, values.get(f)) for f in RESULT_FIELDS], time.time(),
                 json.dumps([round(b, 3) for b in beats]), json.dumps([round(b, 3) for b in downbeats]),
                 json.dumps(levels) if levels else ""))

    def result(self, song_id, model, with_beats=False):
        rows = self._rows("SELECT * FROM results WHERE song_id=? AND model=?", (song_id, model))
        if not rows:
            return None
        row = rows[0]
        row["ends"] = json.loads(row["ends"]) if row.get("ends") else None
        beats, downbeats, levels = row.pop("beats"), row.pop("downbeats"), row.pop("levels", None)
        if with_beats:
            row["beats"], row["downbeats"] = json.loads(beats or "[]"), json.loads(downbeats or "[]")
            row["levels"] = json.loads(levels) if levels else None
        return row

    def unlinked_songs(self):
        """Songs no server's library links to (from before 0.23, or whose links went): never read again."""
        return [r["id"] for r in self._rows("SELECT id FROM songs s WHERE NOT EXISTS (SELECT 1 FROM links l WHERE l.song_id=s.id)")]

    def failed(self):
        """``[{"id", "error"}]`` of the songs that couldn't be analysed."""
        return self._rows("SELECT song_id AS id, error FROM jobs WHERE state='failed'")

    def mark_unchanged(self, unchanged_for, version):
        """Results one version behind that ``unchanged_for[version]`` (an SQL condition) says come out the same are
        marked as ``version`` without being worked out again (0.77); how many."""
        condition = unchanged_for.get(version)
        if not condition:
            return 0
        with self._write():
            return self.db.execute(f"UPDATE results SET analysis_version=? WHERE analysis_version=? AND ({condition})",
                                   (version, version - 1)).rowcount

    def save_ends(self, song_id, values, version):
        """Only the key and sound of each end (0.77, :mod:`beats.edges`) for a song whose loudness is kept, marked as
        measured by ``version``."""
        ends = [json.dumps(values.get(f)) if f.endswith("_sound") and values.get(f) is not None else values.get(f)
                for f in END_FIELDS]
        with self._write():
            self.db.execute(f"UPDATE measures SET {', '.join(f'{f}=?' for f in END_FIELDS)}, version=?, measured_at=? "
                            "WHERE song_id=?", (*ends, version, time.time(), song_id))
        self.measure_changes += 1

    def stale_results(self, version):
        """``(song_id, model)`` of results worked out by an older Siansa Beats (``analysis_version`` below
        ``version``), to be worked out again from their beats."""
        return [(r["song_id"], r["model"]) for r in self._rows(
            "SELECT song_id, model FROM results WHERE (analysis_version IS NULL OR analysis_version < ?) "
            "AND beats IS NOT NULL", (version,))]

    def stale_without_beats(self, version):
        """Those of :meth:`stale_results` whose saved beats are empty: nothing to work out again from (0.94.1)."""
        return [(r["song_id"], r["model"]) for r in self._rows(
            "SELECT song_id, model FROM results WHERE (analysis_version IS NULL OR analysis_version < ?) "
            "AND beats IS NOT NULL AND TRIM(beats) IN ('', '[]')", (version,))]

    def without_levels(self):
        """Songs analysed before their sound was measured (0.5.0), to be analysed again for their phrases."""
        return [r["song_id"] for r in self._rows("SELECT song_id FROM results WHERE levels IS NULL")]

    def update_result(self, song_id, model, values, vocals_again=False):
        """Rewrites the readings worked out from the beats, keeping the beats and the times. With ``vocals_again``
        (1.10), in the same change, its vocals are found again when it was separated: they're marked on its bars and
        counted in them."""
        keys = [k for k in RESULT_FIELDS if k in values and not k.endswith("_seconds")]
        with self._write():
            self.db.execute(f"UPDATE results SET {', '.join(f'{k}=?' for k in keys)} WHERE song_id=? AND model=?",
                            (*[_column(k, values[k]) for k in keys], song_id, model))
            if vocals_again:
                self.db.execute("UPDATE vocals SET version = 0 WHERE song_id = ? AND how = 'separated'", (song_id,))

    def tempos(self, song_ids, model):
        """``{song_id: bpm}`` of the songs among ``song_ids`` Beat This! has heard: the only tempo a song has here."""
        out, ids = {}, list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for r in self._rows("SELECT song_id, bpm FROM results WHERE model=? AND bpm IS NOT NULL AND song_id IN "
                                f"({', '.join('?' for _ in chunk)})", (model, *chunk)):
                out[r["song_id"]] = r["bpm"]
        return out

    def ends(self, song_ids, model):
        """``{song_id: ends}`` (:func:`beats.grid.app_ends`) of the songs among ``song_ids`` that have them."""
        out = {}
        ids = list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):  # SQLite's limit on ? in one statement
            chunk = ids[start:start + 500]
            for r in self._rows(f"SELECT song_id, ends FROM results WHERE model=? AND ends IS NOT NULL AND ends<>'' "
                                f"AND song_id IN ({', '.join('?' for _ in chunk)})", (model, *chunk)):
                out[r["song_id"]] = json.loads(r["ends"])
        return out

    # ---- loudness, fades and key ----

    def save_keys(self, song_id, values, version, seen):
        """Only the keys (the song's and its ends', 1.10) and the ends' sound, for a song whose loudness is kept, marked
        as measured by ``version``. A song with no key now has none kept. ``seen``: the version it was kept at when the
        work began; asked for again since (:meth:`measure_again`), nothing is written and it's measured whole next."""
        ends = [json.dumps(values.get(f)) if f.endswith("_sound") and values.get(f) is not None else values.get(f)
                for f in END_FIELDS]
        with self._write():
            self.db.execute(f"UPDATE measures SET key=?, scale=?, key_strength=?, {', '.join(f'{f}=?' for f in END_FIELDS)}, "
                            "version=?, measured_at=? WHERE song_id=? AND version IS ?",
                            (values.get("key"), values.get("scale"), values.get("key_strength"), *ends, version, time.time(), song_id, seen))
        self.measure_changes += 1

    def measure_failed(self, song_id, version, error, seen=None):
        """Keeps why ``song_id`` couldn't be measured by ``version``, so it isn't tried again and again. A loudness
        that's known is never replaced by a failure (0.81, as a known sound isn't since 0.46): a song measured before
        that couldn't be had for its ends keeps its loudness, fades and key, and isn't asked for again. ``seen``: the version it was kept at when the
        work began; asked for again since, nothing is written, as in :meth:`save_keys`."""
        with self._write():
            if seen is not None and self.db.execute("SELECT 1 FROM measures WHERE song_id=? AND version IS NOT ?",
                                                    (song_id, seen)).fetchone():
                return
            kept = self.db.execute("UPDATE measures SET version = ? WHERE song_id = ? AND error IS NULL AND ref_lufs IS NOT NULL",
                                   (version, song_id)).rowcount
        if kept:
            self.measure_changes += 1
            return
        self.save_measure(song_id, {}, version, error)

    def save_measure(self, song_id, values, version, error=None, source="beats"):
        """``values``: :func:`beats.loudness.profile` with :func:`beats.key.find`'s fields (either may be missing);
        ``error`` when the song couldn't be measured, so it isn't tried again and again. ``source``: "beats" (measured
        here) or "plugin" (taken from AudioMuse-AI's Siansa plugin)."""
        ends = [json.dumps(values.get(f)) if f.endswith("_sound") and values.get(f) is not None else values.get(f)
                for f in END_FIELDS]
        with self._write():
            self.db.execute(
                "INSERT OR REPLACE INTO measures (song_id, ref_lufs, start_ramp, end_ramp, duration_ms, key, scale, "
                f"key_strength, version, measured_at, error, source, {', '.join(END_FIELDS)}) "
                f"VALUES (?,?,?,?,?,?,?,?,?,?,?,?,{','.join('?' for _ in END_FIELDS)})",
                (song_id, values.get("ref_lufs"), values.get("start_ramp"), values.get("end_ramp"),
                 values.get("duration_ms"), values.get("key"), values.get("scale"), values.get("key_strength"),
                 version, time.time(), (error or None) and str(error)[:300], source, *ends))
        self.measure_changes += 1

    END_SOUND_KEEP = 6 * 3600  # how long the library's typical end (end_sound_mean) is kept before it's worked out again

    def end_sound_mean(self):
        """The library's typical end (0.74): the mean of every measured end's sound (:mod:`beats.edges`), both ends of
        every song; ``None`` with fewer than 20. Kept :data:`END_SOUND_KEEP` seconds."""
        kept = getattr(self, "_end_sound_mean", None)
        if kept is not None and time.time() - kept[0] < self.END_SOUND_KEEP:
            return kept[1]
        total, n = None, 0
        for r in self._rows("SELECT intro_sound, outro_sound FROM measures WHERE error IS NULL AND "
                            "(intro_sound IS NOT NULL OR outro_sound IS NOT NULL)"):
            for text in (r["intro_sound"], r["outro_sound"]):
                try:
                    values = json.loads(text) if text else None
                except ValueError:
                    values = None
                if not values:
                    continue
                if total is None:
                    total = [0.0] * len(values)
                if len(values) != len(total):
                    continue
                total = [a + b for a, b in zip(total, values)]
                n += 1
        mean = [v / n for v in total] if total is not None and n >= 20 else None
        self._end_sound_mean = (time.time(), mean)
        return mean

    def measure(self, song_id):
        """One song's row of ``measures`` (with ``error`` and ``source``), or None."""
        rows = self._rows("SELECT * FROM measures WHERE song_id=?", (song_id,))
        return rows[0] if rows else None

    def measure_summary(self, server=None):
        """For the page's loudness dashboard: every measured song's loudness, key and where it came from, and the
        songs that couldn't be measured with why: ``{"rows": [{"ref_lufs", "key", "scale", "source", "start_ramp",
        "end_ramp"}], "failed": [{"id", "title", "artist", "error"}]}``."""
        of, value = self._of(server, "song_id")
        rows = self._rows("SELECT ref_lufs, key, scale, source, start_ramp, end_ramp FROM measures "
                          f"WHERE error IS NULL{of}", value)
        of, value = self._of(server, "m.song_id")
        failed = self._rows("SELECT m.song_id AS id, s.title, s.artist, m.error, m.measured_at FROM measures m "
                            f"LEFT JOIN songs s ON s.id = m.song_id WHERE m.error IS NOT NULL{of} "
                            "ORDER BY m.measured_at DESC LIMIT 200", value)
        return {"rows": rows, "failed": failed}

    def measures(self, song_ids):
        """``{song_id: {"ref_lufs", "start_ramp", "end_ramp", "duration_ms", "key", "scale", and the ends'
        (:data:`END_FIELDS`, the sounds as lists)}}`` of the songs among ``song_ids`` that were measured (not those
        that failed)."""
        out = {}
        ids = list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for r in self._rows("SELECT song_id, ref_lufs, start_ramp, end_ramp, duration_ms, key, scale, "
                                f"{', '.join(END_FIELDS)} FROM measures "
                                f"WHERE error IS NULL AND song_id IN ({', '.join('?' for _ in chunk)})", chunk):
                for f in ("intro_sound", "outro_sound"):
                    try:
                        r[f] = json.loads(r[f]) if r[f] else None
                    except ValueError:
                        r[f] = None
                out[r.pop("song_id")] = r
        return out

    def measure_again(self, among=None):
        """Every song's loudness, fades and key (or those of ``among``'s) are measured again: what's known stays in use until then, and songs
        that couldn't be measured are tried once more. How many songs."""
        these, values = self._of_these(among)
        with self._write():
            n = self.db.execute(f"UPDATE measures SET version = 0, error = NULL WHERE 1{these}", values).rowcount
        if n:
            self.measure_changes += 1
        return n

    def without_measure(self, version, limit=20, maps_version=None, among=None, away=(), put_off=()):
        """Songs analysed for their beats but not yet measured by this ``version`` (failed ones aren't asked for again,
        unless measured by an older version). With ``maps_version`` (0.78.3), a song measured before and still due its
        map by that version is left out: the maps' loop measures it again from the same download, so the two loops never
        work on one song. Not the songs that only servers in ``away`` have, nor those in ``put_off`` (1.10: to be tried
        again later)."""
        leave, args = "", [version]
        if maps_version is not None:
            leave = (" AND NOT (m.song_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM song_maps p WHERE p.song_id = j.song_id "
                     "AND (p.version >= ? OR p.error IS NOT NULL)))")
            args.append(maps_version)
        if put_off:
            leave += " AND j.song_id NOT IN (SELECT value FROM json_each(?))"  # one value, however many songs
            args.append(json.dumps(list(put_off)))
        only, values = self._among(among, "j.song_id")
        had, servers = self._had_from(away, "j.song_id")
        first, asked = self._asked_first("j.song_id")
        return [r["song_id"] for r in self._rows(
            f"SELECT j.song_id FROM jobs j LEFT JOIN measures m ON m.song_id = j.song_id WHERE j.state IN {HAS_BEATS} AND "
            f"(m.song_id IS NULL OR (m.version < ? AND m.error IS NULL)) AND NOT {skipped('loudness', 'j.song_id')}{leave}{only}{had} "
            f"ORDER BY {first}j.finished_at DESC, j.song_id LIMIT ?", (*args, *values, *servers, *asked, limit))]

    def missing(self, loudness_version, maps_version=None, ticked=None, sound=False, limit=20, away=(), put_off=()):
        """What the next songs still lack, read from what's kept of each (0.81): ``[(song_id, {"loudness", "map",
        "sound"})]``, newest first, a song once with everything it lacks, so it's downloaded once for all of it.

        Each thing is asked for by the same question as before (:meth:`without_measure`, :meth:`without_maps`,
        :meth:`without_sound`), so what counts as missing hasn't changed: a song's library left out of a task, a
        failure kept, an older version. ``maps_version`` None: no maps wanted (the model isn't there); ``sound``
        False: the same for the sound. Not the songs that only servers in ``away`` have; those in
        ``put_off`` aren't asked for their loudness."""
        lists = [self.without_measure(loudness_version, limit, away=away, put_off=put_off),
                 self.without_maps(maps_version, limit, ticked, away=away) if maps_version is not None else [],
                 self.without_sound(limit, away=away) if sound else []]
        ids = []
        for row in range(limit):  # one of each in turn, so none of the three waits for another to be done
            for found in lists:
                if row < len(found) and found[row] not in ids:
                    ids.append(found[row])
        asked = set(self._asked)
        ids = sorted(ids, key=lambda song_id: song_id not in asked)[:limit]  # those asked for by themselves first (1.11)
        if not ids:
            return []
        lacks = {song_id: set() for song_id in ids}
        for song_id in self.without_measure(loudness_version, len(ids), among=ids, put_off=put_off):
            lacks[song_id].add("loudness")
        if maps_version is not None:
            for song_id in self.without_maps(maps_version, len(ids), ticked, among=ids):
                lacks[song_id].add("map")
        if sound:
            for song_id in self.without_sound(len(ids), among=ids):
                lacks[song_id].add("sound")
        return [(song_id, lacks[song_id]) for song_id in ids if lacks[song_id]]

    # What each analysis keeps of a song, for clearing it from songs left out of it (0.78.5): the table, and the rows of
    # it that are that analysis's. The beats' marks and the listening are the listener's, never cleared.
    TASK_DATA = {
        "beats": (("results", ""),),
        "loudness": (("measures", ""),),
        "sound": (("sound", ""), ("traits", ""), ("arousal", "")),
        "styles": (("genres", " AND source IN ('sound', 'sound-doubted')"),),
        "vocals": (("vocals", ""),),
        "maps": (("song_maps", ""),),
    }

    def _tables(self):
        return {r["name"] for r in self._rows("SELECT name FROM sqlite_master WHERE type='table'")}

    def data_left_out(self, task):
        """Songs that still have ``task``'s results though every library of theirs now leaves them out of it (0.78.5):
        what Clean database offers to clear, task by task."""
        assert task in self.TASK_DATA, task
        have = self._tables()
        found = set()
        for table, rows in self.TASK_DATA[task]:
            if table in have:
                found.update(r["song_id"] for r in self._rows(
                    f"SELECT DISTINCT t.song_id FROM {table} t WHERE {skipped(task, 't.song_id')}{rows.replace('source', 't.source')}"))
        return sorted(found)

    def remove_data(self, task, song_ids, into=None):
        """Forgets ``task``'s results of ``song_ids``, nothing else of them; their beats, cleared, are left out from then
        on. How many songs had some (added to the set ``into``, when given)."""
        assert task in self.TASK_DATA, task
        ids = list(dict.fromkeys(song_ids))
        have = self._tables()
        touched = set()
        with self._write():
            for start in range(0, len(ids), 400):
                chunk = ids[start:start + 400]
                marks = ", ".join("?" for _ in chunk)
                for table, rows in self.TASK_DATA[task]:
                    if table not in have:
                        continue
                    touched.update(r[0] for r in self.db.execute(
                        f"SELECT DISTINCT song_id FROM {table} WHERE song_id IN ({marks}){rows}", chunk))
                    self.db.execute(f"DELETE FROM {table} WHERE song_id IN ({marks}){rows}", chunk)
                if task == "beats":
                    self.db.execute(f"UPDATE jobs SET state='skipped' WHERE state='done' AND song_id IN ({marks})", chunk)
        if into is not None:
            into.update(touched)
        if task in ("styles", "sound"):
            self.genre_changes += 1
        if task == "sound":
            self._sound_changed()
            self.energy_changes += 1
        if task == "loudness":
            self.measure_changes += 1
        return len(touched)

    def has_map(self, song_id, version):
        """Whether ``song_id`` has its map by ``version``, or is known to have none (it failed): nothing to make."""
        return bool(self._rows("SELECT EXISTS (SELECT 1 FROM song_maps WHERE song_id=? AND (version >= ? OR error IS NOT NULL)) AS m",
                               (song_id, version))[0]["m"])

    def _ticked(self, ticked, song):
        """SQL and its values: the song is in one of ``ticked`` (``[(server, folder)]``), or nothing when it's None."""
        if ticked is None:
            return "", ()
        if not ticked:
            return " AND 0", ()
        pairs = " OR ".join("(lk.server=? AND lk.folder=?)" for _ in ticked)
        return (f" AND EXISTS (SELECT 1 FROM links lk WHERE lk.song_id={song} AND ({pairs}))",
                tuple(v for pair in ticked for v in (pair[0], str(pair[1]))))

    def without_maps(self, version, limit=20, ticked=None, among=None, away=()):
        """Songs analysed for their beats without a map by this ``version`` (0.78); failed ones aren't asked for
        again. With ``ticked`` (``[(server, folder)]``, 0.78.5), only songs in a library that's ticked: a library
        switched off gets no new maps. Not the songs that only servers in ``away`` have."""
        only, values = self._ticked(ticked, "j.song_id")
        these, ids = self._among(among, "j.song_id")
        had, servers = self._had_from(away, "j.song_id")
        return [r["song_id"] for r in self._rows(
            f"SELECT j.song_id FROM jobs j JOIN songs s ON s.id = j.song_id LEFT JOIN song_maps p ON p.song_id = j.song_id "
            f"WHERE j.state IN {HAS_BEATS} "
            f"AND (p.song_id IS NULL OR (p.version < ? AND p.error IS NULL)) AND NOT {skipped('maps', 'j.song_id')}{only}{these}{had} "
            "ORDER BY j.finished_at DESC, j.song_id LIMIT ?", (version, *values, *ids, *servers, limit))]

    def save_map(self, song_id, song_map, version, error=None):
        """A song's map (:func:`beats.fingerprint.song_map`), or why it has none."""
        m = song_map or {}
        with self._write():
            self.db.execute("INSERT OR REPLACE INTO song_maps (song_id, hop, window, count, codes, energy, percussive, "
                            "version, error, at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (song_id, m.get("hop"), m.get("window"), m.get("count"), m.get("codes"), m.get("energy"),
                             m.get("percussive"), version, (error or None) and str(error)[:300], time.time()))

    def maps(self, song_ids):
        """``{song_id: map}`` of the songs among ``song_ids`` that have one."""
        out = {}
        ids = list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for r in self._rows("SELECT song_id, hop, window, count, codes, energy, percussive FROM song_maps WHERE "
                                f"error IS NULL AND count > 0 AND song_id IN ({', '.join('?' for _ in chunk)})", chunk):
                out[r["song_id"]] = {"hop": r["hop"], "window": r["window"], "count": r["count"],
                                     "codes": bytes(r["codes"]), "energy": bytes(r["energy"]),
                                     "percussive": bytes(r["percussive"])}
        return out

    def map_counts(self, version, ticked=None):
        """``{"done", "failed", "waiting"}`` of the songs' maps, for the Overview's bar (of songs in ``ticked``
        libraries, when given)."""
        only, values = self._ticked(ticked, "j.song_id")
        row = self._rows(
            "SELECT SUM(CASE WHEN p.error IS NULL AND p.version >= ? THEN 1 ELSE 0 END) AS done, "
            "SUM(CASE WHEN p.error IS NOT NULL THEN 1 ELSE 0 END) AS failed, "
            "SUM(CASE WHEN p.song_id IS NULL OR (p.version < ? AND p.error IS NULL) THEN 1 ELSE 0 END) AS waiting "
            f"FROM jobs j JOIN songs s ON s.id = j.song_id LEFT JOIN song_maps p ON p.song_id = j.song_id "
            f"WHERE j.state IN {HAS_BEATS} AND NOT {skipped('maps', 'j.song_id')}{only}", (version, version, *values))[0]
        return {k: int(row[k] or 0) for k in ("done", "failed", "waiting")}

    def measure_counts(self, version, server=None):
        """``{"measured", "whole", "failed", "waiting", "total"}`` for the page and the capabilities (``server``'s songs,
        when given): ``measured`` by this ``version`` (with its ends' key and sound), ``whole`` measured at all (its
        loudness and key known)."""
        of, value = self._of(server, "j.song_id")
        row = self._rows(
            "SELECT SUM(CASE WHEN m.error IS NULL AND m.version >= ? THEN 1 ELSE 0 END) AS measured, "
            # Measured at all (0.78.2): its loudness and key are known, whatever its ends are still due.
            "SUM(CASE WHEN m.error IS NULL AND m.version >= 1 THEN 1 ELSE 0 END) AS whole, "
            "SUM(CASE WHEN m.error IS NOT NULL THEN 1 ELSE 0 END) AS failed, "
            "SUM(CASE WHEN m.song_id IS NULL OR (m.version < ? AND m.error IS NULL) THEN 1 ELSE 0 END) AS waiting "
            f"FROM jobs j LEFT JOIN measures m ON m.song_id = j.song_id WHERE j.state IN {HAS_BEATS} AND "
            f"NOT {skipped('loudness', 'j.song_id')}{of}", (version, version, *value))[0]
        # How many songs get their loudness at all (0.47.1): every song some library of its own wants it for, beats
        # or no beats, less those that couldn't be analysed. The page's "of": it follows the libraries' choices.
        of, value = self._of(server)
        total = self._rows("SELECT COUNT(*) AS n FROM songs s LEFT JOIN jobs j ON j.song_id=s.id "
                           f"WHERE COALESCE(j.state, '') != 'failed' AND NOT {skipped('loudness', 's.id')}{of}", value)[0]["n"]
        return {**{k: row[k] or 0 for k in ("measured", "whole", "failed", "waiting")}, "total": total}

    # Browse (0.84: not one long list, but A to Z or a search for
    # artists, songs or albums): a name as it's grouped and matched, and the letter it's filed under.
    NAMED = "COALESCE(NULLIF(TRIM({}), ''), '')"

    @staticmethod
    def _letter(named, letter, where, args):
        """Adds "``named`` starts with ``letter``" to ``where``; ``#`` is everything that isn't A to Z."""
        letter = (letter or "").strip().upper()[:1]
        if not letter:
            return
        first = f"UPPER(SUBSTR({named}, 1, 1))"
        if "A" <= letter <= "Z":
            where.append(f"{first} = ?")
            args.append(letter)
        else:
            where.append(f"NOT ({first} BETWEEN 'A' AND 'Z')")

    def browse(self, kind, letter=None, find=None, look=False, artist=None, server=None, limit=25, offset=0):
        """The artists or albums (``kind``) for Browse, by name: ``{"rows": [{"name", "songs", "others", "artist",
        "done", "failed"}], "total", "letters"}``. ``others`` is how many albums an artist has, or how many artists
        an album; ``artist`` an album's artist when it has one. Only those starting with ``letter``, with ``find``
        in the name (an album: or in its artist's), with a failed song (``look``), of ``artist`` (albums), of
        ``server``. ``letters`` are the first letters there are, whatever the letter asked for."""
        albums = kind == "albums"
        named = self.NAMED.format("s.album" if albums else "s.artist")
        other = self.NAMED.format("s.artist" if albums else "s.album")
        where, args = [], []
        if server is not None:
            where.append("s.id IN (SELECT song_id FROM links WHERE server=?)")
            args.append(server)
        if albums and artist is not None:
            where.append(f"{other} = ? COLLATE NOCASE")
            args.append(artist.strip())
        for word in (find or "").split():
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(" + " OR ".join(f"{c} LIKE ? ESCAPE '\\'" for c in (("s.album", "s.artist") if albums else ("s.artist",))) + ")")
            args += [like] * (2 if albums else 1)
        base = (f"SELECT {named} AS name, COUNT(*) AS songs, COUNT(DISTINCT {other} COLLATE NOCASE) AS others, "
                f"MIN({other}) AS other, SUM(CASE WHEN j.state='done' THEN 1 ELSE 0 END) AS done, "
                "SUM(CASE WHEN j.state='failed' THEN 1 ELSE 0 END) AS failed "
                "FROM songs s LEFT JOIN jobs j ON j.song_id=s.id{} GROUP BY name COLLATE NOCASE"
                + (" HAVING failed > 0" if look else ""))
        letters = sorted({(r["name"][:1].upper() if "A" <= r["name"][:1].upper() <= "Z" else "#")
                          for r in self._rows(base.format(" WHERE " + " AND ".join(where) if where else ""), args)})
        lettered, largs = list(where), list(args)
        self._letter(named, letter, lettered, largs)
        sql = base.format(" WHERE " + " AND ".join(lettered) if lettered else "")
        total = self._rows(f"SELECT COUNT(*) AS n FROM ({sql})", largs)[0]["n"]
        rows = self._rows(sql + " ORDER BY name COLLATE NOCASE LIMIT ? OFFSET ?", (*largs, int(limit), int(offset)))
        for row in rows:
            only = row.pop("other")
            row["artist"] = only if albums and row["others"] == 1 else None
        return {"rows": rows, "total": total, "letters": letters}

    def browse_all(self, kind, server=None):
        """Every artist or album (``kind``) of ``server``, by name, as :meth:`browse` counts them: the whole list in
        one read, for :meth:`browse_page` to take a page from (0.101.2: the artist
        list took 2.2 s at each opening; :meth:`browse` reads every song three times, for the letters, the total and
        the page)."""
        albums = kind == "albums"
        named = self.NAMED.format("s.album" if albums else "s.artist")
        other = self.NAMED.format("s.artist" if albums else "s.album")
        where, args = ("", ()) if server is None else (" WHERE s.id IN (SELECT song_id FROM links WHERE server=?)", (server,))
        return self._rows(
            f"SELECT {named} AS name, COUNT(*) AS songs, COUNT(DISTINCT {other} COLLATE NOCASE) AS others, "
            f"MIN({other}) AS other, SUM(CASE WHEN j.state='done' THEN 1 ELSE 0 END) AS done, "
            "SUM(CASE WHEN j.state='failed' THEN 1 ELSE 0 END) AS failed "
            f"FROM songs s LEFT JOIN jobs j ON j.song_id=s.id{where} GROUP BY name COLLATE NOCASE "
            "ORDER BY name COLLATE NOCASE", args)

    @staticmethod
    def browse_page(groups, kind, letter=None, look=False, limit=25, offset=0):
        """:meth:`browse`'s answer from :meth:`browse_all`'s list: those starting with ``letter``, with a failed song
        (``look``), a page of them. The same as :meth:`browse` gives when nothing is searched for and no artist is
        asked; ``groups`` is left as it is."""
        if look:
            groups = [g for g in groups if g["failed"] > 0]
        letters = sorted({(g["name"][:1].upper() if "A" <= g["name"][:1].upper() <= "Z" else "#") for g in groups})
        letter = (letter or "").strip().upper()[:1]
        if letter:
            def first(name):  # as SQLite's UPPER: the letters a to z only
                start = name[:1]
                return start.upper() if start.isascii() else start

            groups = [g for g in groups if (first(g["name"]) == letter if "A" <= letter <= "Z" else not "A" <= first(g["name"]) <= "Z")]
        rows = []
        for group in groups[int(offset):int(offset) + int(limit)]:
            row = {k: v for k, v in group.items() if k != "other"}
            row["artist"] = group["other"] if kind == "albums" and group["others"] == 1 else None
            rows.append(row)
        return {"rows": rows, "total": len(groups), "letters": letters}

    def overview(self, model, find=None, state=None, limit=None, song_id=None, server=None, letter=None, artist=None,
                 album=None):
        """The songs with their job and result (no beats), for the table: those whose name, artist,
        album or genre has ``find`` in it, only those in ``state`` ("done", "failed"), at most ``limit`` of them, or just ``song_id``.
        For Browse (0.84): only those whose title starts with ``letter``, of ``artist``, on ``album``."""
        where, args = [], [model]
        self._letter(self.NAMED.format("s.title"), letter, where, args)
        for column, value in (("s.artist", artist), ("s.album", album)):
            if value is not None:
                where.append(f"{self.NAMED.format(column)} = ? COLLATE NOCASE")
                args.append(value.strip())
        if server is not None:
            where.append("s.id IN (SELECT song_id FROM links WHERE server=?)")
            args.append(server)
        if song_id is not None:
            where.append("s.id=?")
            args.append(song_id)
        if state:
            where.append("j.state=?")
            args.append(state)
        for word in (find or "").split():
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(s.title LIKE ? ESCAPE '\\' OR s.artist LIKE ? ESCAPE '\\' OR s.album LIKE ? ESCAPE '\\' OR "
                         "EXISTS (SELECT 1 FROM genres g WHERE g.song_id=s.id AND g.label LIKE ? ESCAPE '\\'))")
            args += [like] * 4
        rows = self._rows(
            "SELECT s.*, j.state, j.step, j.error, j.finished_at, "
            + ", ".join(f"r.{f} AS r_{f}" for f in RESULT_FIELDS) + ", r.analysed_at AS r_analysed_at, "
            + "m.ref_lufs AS m_ref_lufs, m.key AS m_key, m.scale AS m_scale, m.source AS m_source, m.error AS m_error"
            + " FROM songs s LEFT JOIN jobs j ON j.song_id=s.id LEFT JOIN results r ON r.song_id=s.id AND r.model=?"
            + " LEFT JOIN measures m ON m.song_id=s.id"
            + (" WHERE " + " AND ".join(where) if where else "")
            + " ORDER BY s.artist COLLATE NOCASE, s.title COLLATE NOCASE" + (" LIMIT ?" if limit else ""),
            (*args, *([int(limit)] if limit else [])))
        genres = self._genres_of([r["id"] for r in rows])
        for row in rows:
            row["result"] = {f: row.pop(f"r_{f}") for f in RESULT_FIELDS}
            row["result"].pop("ends", None)  # what the app fetches (GET /api/grids), not the table
            row["result"]["analysed_at"] = row.pop("r_analysed_at")
            if row["result"]["analysed_at"] is None:
                row["result"] = None
            row["genres"] = genres.get(row["id"], [])
            # Loudness and key (for the app), or why they couldn't be measured; None when not measured yet.
            m = {k: row.pop(f"m_{k}") for k in ("ref_lufs", "key", "scale", "source", "error")}
            row["sound"] = m if (m["ref_lufs"] is not None or m["error"] or m["source"]) else None
        counts = self.mark_counts()
        for row in rows:
            row["marks"] = counts.get(row["id"], 0)
        return rows

    def _genres_of(self, ids):
        """``{song_id: genres}`` of ``ids`` in one go (all of them for a big list)."""
        sql = "SELECT song_id, source, label, weight FROM genres"
        rows = self._rows(sql + f" WHERE song_id IN ({', '.join('?' for _ in ids)})", ids) if len(ids) <= 500 \
            else self._rows(sql)
        out = {}
        for r in sorted(rows, key=lambda r: (r["source"], -(r["weight"] or 0), r["label"])):
            out.setdefault(r.pop("song_id"), []).append(r)
        return out

    # ---- marks: where a section was heard to start, to check the phrases against ----

    def add_mark(self, song_id, seconds):
        with self._write():
            cursor = self.db.execute("INSERT INTO marks (song_id, seconds, created_at) VALUES (?, ?, ?)",
                                     (song_id, round(float(seconds), 3), time.time()))
            return cursor.lastrowid

    def marks(self, song_id):
        return self._rows("SELECT id, seconds FROM marks WHERE song_id=? ORDER BY seconds", (song_id,))

    def remove_mark(self, song_id, mark_id):
        with self._write():
            return self.db.execute("DELETE FROM marks WHERE song_id=? AND id=?", (song_id, mark_id)).rowcount > 0

    def mark_counts(self):
        return {r["song_id"]: r["n"] for r in self._rows("SELECT song_id, COUNT(*) AS n FROM marks GROUP BY song_id")}

    # ---- events ----

    def event(self, message, level="info", analysis=False):
        # stacklevel: the line is its caller's, which says whether it's the analysis' (log.ANALYSIS).
        _activity.log(_LOG_LEVEL.get(level, 20), message, stacklevel=2, extra={"analysis": analysis})
        with self._write():
            self.db.execute("INSERT INTO events VALUES (?,?,?)", (time.time(), level, message))
            self.db.execute("DELETE FROM events WHERE rowid NOT IN (SELECT rowid FROM events ORDER BY at DESC LIMIT ?)",
                            (EVENTS_KEPT,))

    # ---- bad blends: song changes marked as bad in the app ----

    # ---- grid fixes (0.80, beats.gridfix) ----

    def add_grid_report(self, song_id, end, partner, off_ms, kicks):
        with self._write():
            self.db.execute("INSERT INTO grid_reports (song_id, end_name, partner, off_ms, kicks, at) VALUES (?,?,?,?,?,?)",
                            (song_id, end, partner, off_ms, kicks, time.time()))

    def grid_reports(self, song_id, end, since=0.0):
        """``song_id``'s reports at ``end`` made after ``since``, oldest first."""
        return self._rows("SELECT partner, off_ms, kicks, at FROM grid_reports WHERE song_id=? AND end_name=? AND at>? "
                          "ORDER BY at, rowid", (song_id, end, since))

    def grid_fixes(self, song_ids):
        """``{song_id: {end: {"state", "shift_ms", "at"}}}`` of the songs among ``song_ids`` with a fix."""
        out, ids = {}, list(dict.fromkeys(song_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for r in self._rows(f"SELECT * FROM grid_fixes WHERE song_id IN ({', '.join('?' for _ in chunk)})", chunk):
                out.setdefault(r["song_id"], {})[r["end_name"]] = {"state": r["state"], "shift_ms": r["shift_ms"], "at": r["at"]}
        return out

    def set_grid_fix(self, song_id, end, state, shift_ms):
        with self._write():
            self.db.execute("INSERT OR REPLACE INTO grid_fixes (song_id, end_name, state, shift_ms, at) VALUES (?,?,?,?,?)",
                            (song_id, end, state, shift_ms, time.time()))

    def analysed_at(self, song_id, model):
        """When ``song_id``'s beats were last analysed with ``model``; None when they weren't."""
        rows = self._rows("SELECT analysed_at FROM results WHERE song_id=? AND model=?", (song_id, model))
        return rows[0]["analysed_at"] if rows else None

    def add_bad_blend(self, from_id, to_id, technique, details):
        with self._write():
            return self.db.execute("INSERT INTO bad_blends (at, from_id, to_id, technique, details) VALUES (?,?,?,?,?)",
                                   (time.time(), from_id, to_id, technique, json.dumps(details or {}))).lastrowid

    def bad_blends(self, limit=200):
        """The latest marks, each with both songs' names (when they're here)."""
        rows = self._rows(
            "SELECT b.*, f.title AS from_title, f.artist AS from_artist, t.title AS to_title, t.artist AS to_artist "
            "FROM bad_blends b LEFT JOIN songs f ON f.id=b.from_id LEFT JOIN songs t ON t.id=b.to_id "
            "ORDER BY b.at DESC, b.id DESC LIMIT ?", (limit,))
        for r in rows:
            r["details"] = json.loads(r["details"] or "{}")
        return rows

    def bad_blend(self, blend_id):
        """One mark, or None."""
        rows = self._rows("SELECT * FROM bad_blends WHERE id=?", (blend_id,))
        return rows[0] if rows else None

    def remove_bad_blend(self, blend_id):
        with self._write():
            return self.db.execute("DELETE FROM bad_blends WHERE id=?", (blend_id,)).rowcount > 0

    def clear_bad_blends(self):
        """Takes every bad blend away (a fresh start for the next day's testing); how many went."""
        with self._write():
            return self.db.execute("DELETE FROM bad_blends").rowcount

    def bad_blend_count(self):
        return self._rows("SELECT COUNT(*) AS n FROM bad_blends")[0]["n"]

    def events(self, limit=60):
        return self._rows("SELECT at, level, message FROM events ORDER BY at DESC, rowid DESC LIMIT ?", (limit,))
