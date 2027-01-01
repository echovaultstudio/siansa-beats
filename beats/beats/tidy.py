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
import fcntl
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
    """Before any job or upload of this run: clears what a stopped run left, unless another Siansa Beats uses the folder
    right now, and writes the folder's README. ``(files removed, their bytes)``. Nothing here stops the start."""
    gone = freed = 0
    try:
        gone, freed = _when_alone(data_dir, lambda: _clear_both(data_dir))
    except OSError as e:  # a disk that knows no locks: nobody can tell who else uses it, so nothing is cleared
        _log.warning("Old temporary files weren't cleared, the data folder can't be locked: %s", e)
    if gone:
        _log.info("Cleared %d temporary files a stopped run left (%.0f MB)", gone, freed / 1e6)
    _write_about(data_dir)
    return gone, freed


_held = {}  # {data folder: its open handle}: this run's share of the lock, held until it ends, however it ends


def _when_alone(data_dir, clear):
    """What ``clear()`` gives, when no other Siansa Beats uses ``data_dir`` now (two containers on one folder, say), else
    ``(0, 0)``. Every one holds a shared lock on the folder from its start to its end, and the system lets go of a
    killed one's. During ``clear`` no other gets past here, so none makes a file that's then cleared; afterwards this
    run holds its share."""
    folder = os.path.realpath(data_dir)
    before = _held.pop(folder, None)
    if before is not None:
        os.close(before)
    handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    done = 0, 0
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            done = clear()
        except BlockingIOError:
            _log.warning("Another Siansa Beats uses this data folder: its temporary files are left alone")
        fcntl.flock(handle, fcntl.LOCK_SH)
    except BaseException:
        os.close(handle)
        raise
    _held[folder] = handle
    return done


def _clear_both(data_dir):
    gone, freed = _clear(data_dir, IN_DATA, follow=True)
    more, bytes_more = _clear(os.path.join(data_dir, TMP), IN_TMP, follow=False)
    return gone + more, freed + bytes_more


def _clear(folder, ours, follow):
    """Removes the plain files of ``folder`` that ``ours`` names. Unless ``follow``, a folder that's a link to another
    place is left alone: what's there may not be Siansa Beats'. The names are looked up and removed in the folder that
    was opened, wherever its path leads by then."""
    gone = freed = 0
    try:
        handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | (0 if follow else os.O_NOFOLLOW))
    except FileNotFoundError:  # no tmp yet
        return 0, 0
    except OSError as e:
        _log.warning("%s wasn't cleared, it's no folder of its own: %s", folder, e)
        return 0, 0
    try:
        for name in os.listdir(handle):
            if not ours.fullmatch(name):
                continue
            try:
                found = os.stat(name, dir_fd=handle, follow_symlinks=False)
                if stat.S_ISREG(found.st_mode):
                    os.remove(name, dir_fd=handle)
                    gone, freed = gone + 1, freed + found.st_size
            except OSError as e:
                _log.warning("A temporary file couldn't be removed: %s", e)
    except OSError as e:  # said here, so this run's lock (_when_alone) doesn't go with it
        _log.warning("%s wasn't cleared: %s", folder, e)
    finally:
        os.close(handle)
    return gone, freed


def _write_about(data_dir):
    """Writes the README where there's none, or an older one of ours; never over someone's own, nor through a link."""
    path = os.path.join(data_dir, README)
    try:
        if os.path.lexists(path):
            if not stat.S_ISREG(os.lstat(path).st_mode):
                return
            with open(path, encoding="utf-8", errors="replace", opener=_no_link) as f:
                there = f.read()
            if there == ABOUT or not there.startswith(ABOUT.split("\n", 1)[0]):  # up to date, or someone's own
                return
        with open(path, "w", encoding="utf-8", opener=_no_link) as f:
            f.write(ABOUT)
    except OSError as e:
        _log.warning("The data folder's %s couldn't be written: %s", README, e)


def _no_link(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW, 0o644)
