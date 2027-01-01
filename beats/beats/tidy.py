"""The data folder kept tidy (1.12.5): what's only there for a moment goes into ``tmp``, and every start clears what a
stopped run left.

A song is downloaded, read and removed again by the job that asked for it; an upload (an export of listens, an app's
backup) is taken whole before it's kept. Stopped in the middle, either leaves its file behind. At the start nothing of
this run uses one yet, so :func:`at_start` removes them all without guessing by age which are still needed.

What was collected is never touched: only a plain file whose whole name is one of :data:`SONGS` (in ``tmp``, of
:data:`UPLOADS` too) and eight random characters goes, and only from ``tmp`` and the data folder itself. The database,
its copies, the key, the apps' backups, the pictures and anything unknown stay as they are (test_tidy holds this to it).

It also writes ``README.txt``, which says what everything in the folder is, for whoever opens it on the server.
"""
import logging
import os
import re
import stat
import tempfile

_log = logging.getLogger("beats.tidy")

TMP = "tmp"
README = "README.txt"
# What a file here is named by the job that makes it (test_tidy finds them all in the code); the last three are older
# versions'. Until 1.12.5 a song's file stood in the data folder itself.
SONGS = ("song-", "style-", "catch-up-", "ahead-", "vocals-", "sound-", "loudness-", "prints-")
UPLOADS = ("listens-", "backup-")


def _names(prefixes):
    return re.compile(f"(?:{'|'.join(prefixes)})[a-z0-9_]{{8}}")  # eight characters: as tempfile names them


IN_TMP, IN_DATA = _names(SONGS + UPLOADS), _names(SONGS)

ABOUT = """\
Siansa Beats' data folder: what everything here is.

NEVER DELETE
  beats.db             The database: everything found in your songs, your listens, mixes and settings.
  beats.db-wal         Its newest changes. Belongs to beats.db.
  beats.db-shm         Belongs to beats.db too.
  secret.key           Opens the saved passwords of your music servers. Not there if you set BEATS_SECRET_KEY.
  backups              The backups of your Siansa apps.

COPIES OF THE DATABASE
  db-copies              A copy a day, the newest few kept.
  beats-before-clean.db  The copy made by your last Clean database. The next one replaces it.

MADE AGAIN WHEN NEEDED
  art                  Covers and artists' pictures from your music server.
  mix-covers           The covers of your mixes.
  tmp                  Songs being read and files being uploaded. Cleared at every start.

How to keep a copy somewhere else, and how to go back to one: https://siansa.app/docs/beats-backups
This file is written by Siansa Beats: changes to it are overwritten.
"""


def temporary(data_dir, prefix):
    """An empty file in the data folder's ``tmp`` for a moment's use: its path. Whoever asks removes it."""
    folder = os.path.join(data_dir, TMP)
    os.makedirs(folder, exist_ok=True)
    handle, path = tempfile.mkstemp(prefix=prefix, dir=folder)
    os.close(handle)
    return path


def at_start(data_dir):
    """Before any job or upload of this run: clears what a stopped run left, and writes the folder's README. ``(files removed, their bytes)``. Nothing here stops the start."""
    gone = freed = 0
    for folder, ours in ((data_dir, IN_DATA), (os.path.join(data_dir, TMP), IN_TMP)):
        n, size = _clear(folder, ours)
        gone, freed = gone + n, freed + size
    if gone:
        _log.info("Cleared %d temporary files a stopped run left (%.0f MB)", gone, freed / 1e6)
    _write_about(data_dir)
    return gone, freed


def _clear(folder, ours):
    gone = freed = 0
    try:
        names = os.listdir(folder)
    except OSError:  # no tmp yet
        return 0, 0
    for name in names:
        if not ours.fullmatch(name):
            continue
        path = os.path.join(folder, name)
        try:
            found = os.lstat(path)
            if stat.S_ISREG(found.st_mode):
                os.remove(path)
                gone, freed = gone + 1, freed + found.st_size
        except OSError as e:
            _log.warning("A temporary file couldn't be removed: %s", e)
    return gone, freed


def _write_about(data_dir):
    path = os.path.join(data_dir, README)
    try:
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                there = f.read()
            if there == ABOUT or not there.startswith(ABOUT.split("\n", 1)[0]):  # up to date, or someone's own
                return
        with open(path, "w", encoding="utf-8") as f:
            f.write(ABOUT)
    except OSError as e:
        _log.warning("The data folder's %s couldn't be written: %s", README, e)
