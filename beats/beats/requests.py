"""The request log (0.95): one short line for each request an app makes, at the levels the log is set to.

- **info** (the usual level): each request from an app (the Siansa app, the TV, another app through the OpenSubsonic
  side) on one line: who, from what, what, its answer, its size and how long it took, "slow" when it was. Pictures are
  counted instead and said once a minute; the page's own questions every few seconds are left out, and the page's
  other requests too unless they change something.
- **debug**: every request, pictures and the page's too, with the request's id.
- **warn**: a request that failed on this side (5xx), and a path that keeps being slow, said once in a while and
  folded ("slow 11 times in the last 5 minutes"), not one warning a request. Not in the first two minutes after a
  start, while everything is first worked out.

Who: the listener (``?user=``, or the OpenSubsonic ``u``), else the address. From what: the app's own name for itself
(its ``User-Agent``, "Siansa/1.4.2 (Pixel 8)"), else nothing. The id: the app's ``X-Request-Id``, so a line here can
be found in the phone's log too.
"""

import threading
import time
import urllib.parse

from . import log

_log = log.get("requests")

SLOW = 1.0  # seconds: a request slower than this is marked slow
# These wait for the AI service, which takes a second or more at its best: slow from here on (1.7.3).
SLOW_AI = 5.0  # seconds
AI_PATHS = ("/api/v1/plan", "/api/v1/blend-pick")
SLOW_TIMES = 3  # a path slow this often in SLOW_WINDOW is warned about, once a window
SLOW_WINDOW = 300.0  # seconds
QUIET_START = 120.0  # seconds after the start in which slowness isn't warned about: everything is first worked out
PICTURES_EVERY = 60.0  # seconds: how often the pictures sent are said

# The page's own questions, asked every few seconds while it's open: debug only.
POLLED = ("/api/status", "/api/songs", "/api/libraries", "/api/log", "/api/bad-blends", "/api/health", "/api/listens/now")
# The apps' side: the Siansa app (v1), other apps through the OpenSubsonic side (/rest/).
APPS = ("/api/v1/", "/rest/")
PICTURES = ("/api/art/", "/rest/getCoverArt")


def kind_of(command, path, content_type=""):
    """``"picture"``, ``"polled"`` (the page's own questions), ``"app"`` or ``"page"``."""
    if path.startswith(PICTURES) or str(content_type or "").startswith("image/"):
        return "picture"
    if path.startswith(APPS):
        return "app"
    if command == "GET" and path.startswith(POLLED):
        return "polled"
    return "page"


def size_said(n):
    """``n`` bytes, short: "820 B", "12 kB", "4.2 MB"."""
    if n is None:
        return ""
    if n < 1000:
        return f"{n} B"
    if n < 1_000_000:
        return f"{n / 1000:.0f} kB"
    return f"{n / 1_000_000:.1f} MB"


def client_said(agent):
    """What an app calls itself, short: its ``User-Agent``'s first two parts ("Siansa/1.4.2 (Pixel 8)"); a library's
    own (okhttp, python-requests) and a browser's say nothing worth a line."""
    agent = (agent or "").strip()
    if not agent or agent.lower().startswith(("okhttp", "python-", "mozilla", "dalvik", "go-http", "curl")):
        return ""
    head, _, rest = agent.partition(" ")
    device = rest[1:rest.index(")")] if rest.startswith("(") and ")" in rest else ""
    return f"{head} ({device})" if device else head


def who_said(query, address):
    """The listener a request is for: ``?user=`` or the OpenSubsonic ``u``, else the address it came from."""
    params = urllib.parse.parse_qs(query or "")
    user = (params.get("user") or params.get("u") or [""])[0].strip()
    return user or address or "?"


class Requests:
    """Says each request as the level asks (see the module), counts the pictures and folds the slow ones."""

    def __init__(self, now=time.monotonic, started=None, on_slow=None):
        self.now = now
        self.on_slow = on_slow  # told (command, path, times, fastest, slowest) with each warning of a slow path
        self.started = now() if started is None else started
        self.lock = threading.Lock()
        self.pictures = {"count": 0, "bytes": 0, "slowest": 0.0, "since": self.now()}
        self.slow = {}  # path: [times it was slow (now()), seconds each]
        self.warned = {}  # path: when it was last warned about

    def seen(self, command, target, code, took, size=None, address="", agent="", request_id="", content_type="",
             parts=None):
        """One request answered: ``target`` its path and query, ``code`` its status, ``took`` its seconds, ``size`` the
        answer's bytes (None when not known), ``parts`` where a slow one's time went (``{name: seconds}``)."""
        path, _, query = target.partition("?")
        if command == "GET" and path.startswith("/api/log"):
            return  # the page reading the log: a line about it would only fill the log with itself
        kind = kind_of(command, path, content_type)
        slow = took > (SLOW_AI if path in AI_PATHS else SLOW)
        line = self._line(command, target, code, took, size, address, query, agent, request_id, slow, parts)
        if code >= 500:
            _log.warning("%s", line)
        elif kind == "app" or (kind == "page" and command != "GET") or (code >= 400 and kind != "picture"):
            _log.info("%s", line)
        else:
            _log.debug("%s", line)
        with self.lock:
            if kind == "picture":
                if not self.pictures["count"]:  # the minute starts with the first picture, not the last time said
                    self.pictures["since"] = self.now()
                self.pictures["count"] += 1
                self.pictures["bytes"] += size or 0
                self.pictures["slowest"] = max(self.pictures["slowest"], took)
            if slow and kind != "polled":
                self._slow(command, path, took)
            self._say_pictures()

    def tick(self):
        """Says the pictures counted when a minute is up, though no request came since (called now and then)."""
        with self.lock:
            self._say_pictures()

    def _line(self, command, target, code, took, size, address, query, agent, request_id, slow, parts):
        who = who_said(query, address)
        client = client_said(agent)
        bits = [f"{who} · {client}" if client else who, f"{command} {log.redact(target)} → {code}"]
        if size is not None:
            bits.append(size_said(size))
        bits.append(f"{took:.1f} s" if took >= 0.1 else f"{took * 1000:.0f} ms")
        line = " · ".join(bits)
        if slow:
            line += " · slow"
            if parts:
                rest = took - sum(parts.values())
                spent = [(k, v) for k, v in [*parts.items(), ("the rest", rest)] if v >= 0.05]
                if spent:
                    line += " (" + ", ".join(f"{k} {v:.1f} s" for k, v in spent) + ")"
        if request_id:
            line += f" · id {request_id[:16]}"
        return line

    def _slow(self, command, path, took):
        now = self.now()
        times = [(t, s) for t, s in self.slow.get(path, []) if now - t <= SLOW_WINDOW] + [(now, took)]
        self.slow[path] = times
        if now - self.started < QUIET_START or len(times) < SLOW_TIMES:
            return
        if now - self.warned.get(path, -SLOW_WINDOW * 2) < SLOW_WINDOW:
            return
        self.warned[path] = now
        seconds = [s for _, s in times]
        _log.warning("%s %s was slow %d times in the last %d minutes (%.1f to %.1f s)", command, path, len(times),
                     SLOW_WINDOW // 60, min(seconds), max(seconds))
        if self.on_slow:
            self.on_slow(command, path, len(times), min(seconds), max(seconds))

    def _say_pictures(self):
        p = self.pictures
        if not p["count"] or self.now() - p["since"] < PICTURES_EVERY:
            return
        minutes = max(1, round((self.now() - p["since"]) / 60))
        _log.info("Pictures: %d sent in the last %s (%s, the slowest %.1f s)", p["count"],
                  "minute" if minutes == 1 else f"{minutes} minutes", size_said(p["bytes"]), p["slowest"])
        self.pictures = {"count": 0, "bytes": 0, "slowest": 0.0, "since": self.now()}
