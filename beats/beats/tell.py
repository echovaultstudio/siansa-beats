"""Help improve Siansa Beats (1.6.0): what went wrong or slow, sent to its makers' tracker (GlitchTip, errors.siansa.app)
while the switch is on (Settings › Maintenance). It's off until someone switches it on, and nothing is kept from
before: with it off, nothing is made and nothing is sent.

Four things are told, each kind so many times a day at most (:data:`MOST_A_DAY`), from a thread of its own, so nothing
waits for it. What can't be sent is dropped.

- **An error** the log has with its traceback (``_log.exception``, or ``exc_info``): something in the code that broke,
  not a server that didn't answer. The same one once a day. :func:`event` has the kind of error, the functions it went
  through with their files' names and line numbers, and the log line as it's written in the code ("The mixes for %s
  weren't made ahead"), without what was put in it. The error's own words go along only when Python, SQLite, NumPy or
  PyTorch wrote them (:data:`OWN_WORDS`), with addresses and files taken out: any other's could hold a song, a name or
  a server's answer.
- **A bad blend** marked in the app (:func:`blend`): how it was mixed and both songs' tempos and grids, as numbers.
- **A slow answer** (:meth:`Teller.slow`): a path that keeps being slow, without the ids in it, and how slow.
- **Trouble**: the service stopped twice on one song (most often out of memory), or the GPU asked for wasn't there.

With each go Siansa Beats' version, Python's, the system, CPU or GPU, the kinds of music server (``navidrome``,
``emby``, …) and a random id, made when it's switched on and forgotten when it's switched off, which tells one home with
an error ten times from ten homes with it. Never a song, an artist, a listener, a server's name or address.

To see that it works: ``docker exec siansa-beats python -m beats.tell`` sends a test, while it's on.
"""

import datetime
import errno
import json
import logging
import os
import platform
import queue
import re
import sqlite3
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import __version__, log

_log = log.get("tell")

HERE = os.path.dirname(os.path.abspath(__file__))

# Where errors are sent. The key in it only lets something be sent, and is meant to be public.
DSN = "https://9febd19d19e846c6ab4c782a7135baca@errors.siansa.app/2"
SETTING = "help_improve"  # {"id": the random id} while it's on, else nothing

A_DAY = 24 * 3600
MOST_A_DAY = {"error": 20, "blend": 30, "slow": 10, "trouble": 5}
WAITING = 20  # events waiting to be sent; more than that are dropped
SECONDS = 10
MOST_CAUSES, MOST_FRAMES, MOST_WORDS = 6, 60, 300

# The errors whose words Python itself, SQLite, NumPy or PyTorch wrote, about the code: never a server's or a song's.
OWN_WORDS = frozenset((
    "ArithmeticError", "AttributeError", "FloatingPointError", "ImportError", "IndexError", "MemoryError",
    "ModuleNotFoundError", "NameError", "NotImplementedError", "OverflowError", "RecursionError", "TypeError",
    "UnboundLocalError", "ZeroDivisionError", "sqlite3.DatabaseError", "sqlite3.IntegrityError", "sqlite3.OperationalError",
    "numpy._core._exceptions._ArrayMemoryError", "numpy.core._exceptions._ArrayMemoryError", "torch.cuda.OutOfMemoryError",
    "torch.OutOfMemoryError",
))
_WORD = re.compile(r"\S+")
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
_FILE = re.compile(r"(?:\b[A-Za-z]:)?[\\/][^\\/]*[\\/].*")  # to the line's end: a folder's name can have spaces in it
_TEXT = re.compile(r'"[^"]*"?')


def clean(words):
    """The first line of an error's own words, without secrets, addresses, files and quoted text."""
    text = log.redact(str(words).strip().split("\n", 1)[0])
    # Web and mail addresses, the whole word they're in.
    text = _WORD.sub(lambda word: "[address]" if "://" in word[0] or "@" in word[0] else word[0], text)
    text = _IP.sub("[address]", text)
    text = _FILE.sub("[file]", text)
    return _TEXT.sub("[text]", text)[:MOST_WORDS]


def _kind(error):
    module = type(error).__module__
    return type(error).__qualname__ if module == "builtins" else f"{module}.{type(error).__qualname__}"


def words(error):
    """What may be told of ``error``'s words: "" when they could be about someone's music, servers or files."""
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {int(error.code)}"
    if isinstance(error, sqlite3.Error) or _kind(error) in OWN_WORDS:
        return clean(error)
    if isinstance(error, OSError) and isinstance(error.errno, int):
        return errno.errorcode.get(error.errno, "")  # ENOSPC: which file it was stays here
    return ""


def _ours(path):
    return os.path.abspath(path).startswith(HERE + os.sep)


def _file(path):
    """A code file's name from its package on (``beats/mixes.py``), never where it's installed."""
    if _ours(path):
        return "beats/" + os.path.relpath(os.path.abspath(path), HERE).replace(os.sep, "/")
    parts = str(path).replace("\\", "/").split("/")
    for root in ("site-packages", "dist-packages"):
        if root in parts:
            return "/".join(parts[len(parts) - parts[::-1].index(root):])
    return parts[-1]


def _chain(error):
    """``error`` and what caused it, the first cause first."""
    out = []
    while error is not None and not any(error is e for e in out) and len(out) < MOST_CAUSES:
        out.append(error)
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    return out[::-1]


def _frames(error):
    out = []
    for frame, line in traceback.walk_tb(error.__traceback__):
        path = frame.f_code.co_filename
        module = str(frame.f_globals.get("__name__") or "")
        if module == "__main__" and _ours(path):  # the module the service was started with
            module = _file(path).removesuffix(".py").replace("/", ".")
        out.append({"module": module, "function": frame.f_code.co_name, "filename": _file(path), "lineno": line,
                    "in_app": _ours(path)})
    return out[-MOST_FRAMES:]


def _place(chain):
    """Our own code nearest to where it broke, in its first cause first."""
    frames = [_frames(e) for e in chain]
    for own in (True, False):
        for each in frames:
            for f in reversed(each):
                if f["in_app"] or not own:
                    return f"{f['module']}.{f['function']}"
    return ""


def _base(level, group, sender, tags, at=None):
    """What every event has, in the tracker's own shape (Sentry's event format). ``group``: what makes two events the
    same thing."""
    when = datetime.datetime.fromtimestamp(time.time() if at is None else at, datetime.timezone.utc)
    return {
        "event_id": uuid.uuid4().hex, "timestamp": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": "python", "level": level, "release": f"siansa-beats@{__version__}",
        "fingerprint": list(group), "user": {"id": sender}, "tags": dict(tags or {}),
        "contexts": {"runtime": {"name": "Python", "version": platform.python_version()},
                     "os": {"name": platform.system(), "version": platform.machine()}},
    }


def event(error, said="", sender="", tags=None, at=None):
    """``error``, to send. ``said``: the log line as the code has it. ``tags``: what's told beside it (the device, the
    kinds of server)."""
    chain = _chain(error)
    place = _place(chain)
    return {
        **_base("error", (_kind(chain[0]), place), sender, tags, at),  # one entry for each thing that breaks
        "transaction": place, "extra": {"log": said} if said else {},
        "exception": {"values": [{"type": type(e).__qualname__, "module": type(e).__module__, "value": words(e),
                                  "stacktrace": {"frames": _frames(e)}} for e in chain]},
    }


def notice(message, group, sender="", tags=None, extra=None):
    """Something that isn't an error, to send: ``message`` its title, ``extra`` its numbers."""
    return {**_base("warning", group, sender, tags), "message": message, "extra": dict(extra or {})}


# A bad blend's numbers, from the app and from what's known here of each song. The app's own words on it ("why") and
# where in the song it was aren't among them.
BLEND_NUMBERS = ("overlap_ms", "bars", "from_bpm", "to_bpm", "from_rhythm", "to_rhythm", "speed", "from_lock_ms",
                 "to_lock_ms", "from_grid_off_ms", "to_grid_off_ms", "drums_apart_ms")
SONG_NUMBERS = ("bpm", "intro_bpm", "outro_bpm", "beats_per_bar", "main_share", "bpm_fit", "grid_bpm", "on_grid",
                "grid_drift", "grid_share", "bar_share", "phrase_bars")
_LABEL = re.compile(r"[a-z]+(?:[ ,-]+[a-z]+){0,9}")


def _numbers(given, names):
    return {k: given[k] for k in names if isinstance(given.get(k), (int, float)) and not isinstance(given.get(k), bool)}


def _label(given):
    """How a blend was made, in the app's few plain words ("bass swap on the bar"); "other" for anything else."""
    text = str(given or "").strip()
    return text if len(text) <= 80 and _LABEL.fullmatch(text) else "other"


def blend(technique, details, songs):
    """What's told of a bad blend: ``(how it was made, the numbers)``. ``songs``: what's known here of the song going
    out and the one coming in (a result, or None)."""
    details = details if isinstance(details, dict) else {}
    numbers = _numbers(details, BLEND_NUMBERS)
    if details.get("eq_style"):
        numbers["eq_style"] = _label(details["eq_style"])
    for side, song in zip(("from", "to"), songs):
        numbers[side] = _numbers(song or {}, SONG_NUMBERS)
    return _label(technique), numbers


def path_said(path):
    """A path without what's asked about in it: ``/api/songs/<id>/marks`` as ``/api/songs/*/marks``. Only short plain
    words stay, and never what follows ``/server/`` (a server's name)."""
    out, before = [], ""
    for part in str(path).split("/")[1:8]:
        plain = re.fullmatch(r"[a-z][a-z-]{0,19}|v1", part) or (before == "rest" and re.fullmatch(r"[A-Za-z]{1,40}(\.view)?", part))
        out.append(part if plain and before != "server" else "*")
        before = part
    return "/" + "/".join(out)


def address(dsn):
    """Where events go, from a project's DSN (``https://key@host/project``)."""
    parts = urllib.parse.urlsplit(dsn)
    host = parts.hostname + (f":{parts.port}" if parts.port else "")
    return f"{parts.scheme}://{host}/api{parts.path}/store/?" + urllib.parse.urlencode({"sentry_key": parts.username})


def post(url, what):
    """Sends one event. Raises ``OSError`` when it wasn't taken."""
    request = urllib.request.Request(url, data=json.dumps(what).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "SiansaBeats"})
    with urllib.request.urlopen(request, timeout=SECONDS) as answer:
        answer.read()


class Teller(logging.Handler):
    """Listens to the log for errors and is told of the rest; sends them while :attr:`on`."""

    def __init__(self, store, dsn=DSN):
        super().__init__(logging.ERROR)
        self.store, self.url = store, address(dsn)
        self.tags = {}  # sent with each error: set ahead, so nothing is looked up as something breaks
        self._waiting = queue.Queue(WAITING)
        self._told = {}  # what was sent, and when: the same again says nothing new
        self._lock = threading.Lock()
        self._thread = None
        # In memory: something that breaks may be the database itself.
        self.sender = str((store.setting(SETTING) or {}).get("id") or "")

    @property
    def on(self):
        return bool(self.sender)

    def switch(self, on):
        """On, with a new random id; off, with the id and what's waiting forgotten."""
        if bool(on) != self.on:
            sender = uuid.uuid4().hex if on else ""
            self.store.set_setting(SETTING, {"id": sender} if on else None)
            self.sender = sender
            if not on:
                with self._lock:
                    self._told.clear()
                self._drop()
        return self.on

    def _drop(self):
        while True:
            try:
                self._waiting.get_nowait()
            except queue.Empty:
                return
            self._waiting.task_done()

    def emit(self, record):
        sender = self.sender
        error = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
        if not sender or error is None:
            return
        try:
            tell = event(error, record.msg if isinstance(record.msg, str) else "", sender, self.tags, record.created)
            self._put("error", tuple(tell["fingerprint"]), sender, tell)
        except Exception as e:  # telling of an error never makes another one
            _log.debug("An error couldn't be told: %s", type(e).__name__)

    def blend(self, technique, details, songs):
        """A blend marked as bad in the app (:func:`blend`). Each one is told: they're the numbers to learn from.
        ``songs``: a function that gives what's known of both, asked only while this is on."""
        def make(sender):
            label, numbers = blend(technique, details, songs())
            return uuid.uuid4().hex, notice(f"Bad blend: {label}", ("bad blend", label), sender,
                                            {**self.tags, "technique": label}, numbers)
        self._tell("blend", make)

    def slow(self, command, path, times, fastest, slowest):
        """A path that keeps being slow (:meth:`beats.requests.Requests`): once a day each."""
        def make(sender):
            what = f"{command} {path_said(path)}"
            return what, notice(f"Slow: {what}", ("slow", what), sender, self.tags,
                                {"times": times, "fastest_s": round(fastest, 1), "slowest_s": round(slowest, 1)})
        self._tell("slow", make)

    def trouble(self, message, **numbers):
        """Something that's wrong without an error to show. ``message`` is written in the code, never made of data."""
        self._tell("trouble", lambda sender: (message, notice(message, ("trouble", message), sender, self.tags, numbers)))

    def _tell(self, kind, make):
        sender = self.sender
        if not sender:
            return
        try:
            what, tell = make(sender)
            self._put(kind, what, sender, tell)
        except Exception as e:  # noqa: BLE001 - what it was told for goes on as ever
            _log.debug("Something couldn't be told: %s", type(e).__name__)

    def _put(self, kind, what, sender, tell):
        """Has ``tell`` sent, unless the same was today, or enough of its kind."""
        now = time.time()
        with self._lock:
            self._told = {k: at for k, at in self._told.items() if 0 <= now - at < A_DAY}
            if (kind, what) in self._told or sum(k[0] == kind for k in self._told) >= MOST_A_DAY[kind]:
                return
            try:
                self._waiting.put_nowait((sender, tell))
            except queue.Full:
                return
            self._told[(kind, what)] = now
        self._start()

    def _start(self):
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._send, name="tell", daemon=True)
                self._thread.start()

    def _send(self):
        while True:
            sender, tell = self._waiting.get()
            try:
                if sender == self.sender:  # not switched off meanwhile
                    post(self.url, tell)
                    _log.info("Told Siansa Beats' makers what went wrong (Help improve Siansa Beats is on)")
            except Exception as e:  # noqa: BLE001 - whatever stops it, the next one is tried as ever
                _log.debug("What went wrong wasn't sent: %s", e)
            finally:
                self._waiting.task_done()

    def wait(self, seconds=5.0):
        """Gives what's waiting a moment to be sent, before the service ends."""
        until = time.monotonic() + seconds
        while self._waiting.unfinished_tasks and time.monotonic() < until:
            time.sleep(0.05)


def main(env=None, out=sys.stdout, dsn=DSN):
    """Sends a test, when Help improve Siansa Beats is on."""
    path = os.path.join((os.environ if env is None else env).get("DATA_DIR", "/data"), "beats.db")
    try:
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        db = sqlite3.connect(path, timeout=30)
        try:
            row = db.execute("SELECT value FROM settings WHERE key=?", (SETTING,)).fetchone()
        finally:
            db.close()
    except (OSError, sqlite3.Error) as e:
        print(f"Couldn't read Siansa Beats' database: {e}", file=out)
        return 1
    sender = ((json.loads(row[0]) if row else None) or {}).get("id")
    if not sender:
        print("Help improve Siansa Beats is off: switch it on first, under Settings › Maintenance.", file=out)
        return 1
    try:
        try:
            raise NotImplementedError("A test from python -m beats.tell")
        except NotImplementedError as e:
            post(address(dsn), event(e, "A test", sender))
    except OSError as e:
        print(f"The test couldn't be sent: {e}", file=out)
        return 1
    print("Sent a test error to errors.siansa.app.", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
