"""Answers worked out now and then and handed out at once (:class:`Kept`): the counts and lists the page and the app ask
for often, and what's read from the whole library for them, are never waited for once they've been worked out."""

import contextlib
import threading
import time

from . import log

_log = log.get("server")


class Kept:
    """A value worked out now and then and handed out at once (a phone waited ~10 s for the genres while songs
    were being analysed, 10 Nov). The first ask works it out. Once ``changes()`` says the data changed, or it's older
    than ``seconds``, it's worked out again in a thread, waiting at most ``WAIT`` for it: a quiet database answers in
    time, so the answer is fresh; a busy one doesn't hold the page up, and the last answer is handed out meanwhile."""

    WAIT = 0.5
    # A changed answer that took SLOW seconds or more to work out isn't worked out again sooner than SPARE times
    # what it took, SPARED seconds at most (0.101.1: GET /api/status 1.2 s at every
    # ask). On a big library a count over all songs takes a second or so, and anything written anywhere set all of
    # them off again at each ask, two seconds apart: the database's readers were never free. A quicker one is
    # worked out at every change, as before. A twentieth of the time for each since 1.4.5: it was a tenth, and never
    # more than five seconds apart, and the seven of the status together still kept a processor busy all through an
    # analysis, which every other answer then waited behind.
    SLOW, SPARE, SPARED = 0.1, 20.0, 30.0
    # No more than this many are worked out at once: the store has four readers, and the rest stay free for the
    # quick reads every request makes.
    _room = threading.BoundedSemaphore(2)

    # While set for a thread (:meth:`hurried`), its asks don't wait at all: the Overview's status asks seven kept
    # answers one after the other, and waiting up to WAIT on each kept the page ~3.5 s.
    _hurry = threading.local()

    @classmethod
    @contextlib.contextmanager
    def hurried(cls):
        """Within it, a stale kept answer is handed out at once and worked out again behind it; what it yields lists
        the answers being worked out again, for :meth:`settle`."""
        before = getattr(cls._hurry, "on", False), getattr(cls._hurry, "started", None)
        cls._hurry.on, cls._hurry.started = True, []
        try:
            yield cls._hurry.started
        finally:
            cls._hurry.on, cls._hurry.started = before

    @classmethod
    def settle(cls, started, wait=None):
        """Waits for the answers in ``started`` together, at most ``wait`` (:data:`WAIT`) in all, not each."""
        wait = cls.WAIT if wait is None else wait
        end = time.monotonic() + wait
        for kept in started:
            # Not for one that took longer than the wait the last time, or has been at it for longer already
            # (0.101.1): it won't be there, and the wait was spent at every ask for nothing. Its new answer is in a
            # later one.
            if kept.took <= wait and not (kept._refreshing and time.monotonic() - kept._began > wait):
                kept._done.wait(max(0.0, end - time.monotonic()))

    def __init__(self, work, seconds, changes=lambda: 0, name=""):
        self.work, self.seconds, self.changes, self.name = work, seconds, changes, name
        self.value, self.at, self.seen = None, 0.0, None
        self.took = 0.0  # how long it took to work out, the last time
        self._began = 0.0  # when working it out again was asked for
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._refreshing = False

    def get(self):
        if self.value is None:
            with self._lock:
                if self.value is None:
                    seen, started = self.changes(), time.monotonic()
                    self.value, self.at, self.seen = self.work(), time.monotonic(), seen
                    self.took = self.at - started
            return self.value
        age = time.monotonic() - self.at
        spared = min(self.SPARED, self.SPARE * self.took) if self.took >= self.SLOW else 0.0
        changed = self.changes() != self.seen
        if age > self.seconds or (changed and age >= spared):
            if getattr(Kept._hurry, "on", False):
                self.refresh(wait=0.0)
                Kept._hurry.started.append(self)
            else:
                # Waited for only when it could be there in time and there's something new to wait for (0.101.2,
                # a real log: Genres took 1.5 s to open, half a second each for answers that take 0.8 and 3.5 s
                # to work out, and whose data hadn't changed: they had only got old).
                self.refresh(wait=self.WAIT if changed and self.took <= self.WAIT else 0.0)
        return self.value

    @property
    def fresh(self):
        """Whether the kept answer is of the data as it is now (nothing written since it was worked out)."""
        return self.value is not None and self.changes() == self.seen

    def refresh(self, wait=0.0):
        """Works it out again in a thread (one at a time), waiting at most ``wait`` seconds for it."""
        with self._lock:
            if not self._refreshing:
                self._refreshing, self._began = True, time.monotonic()
                self._done.clear()

                def run():
                    try:
                        with Kept._room:
                            seen, started = self.changes(), time.monotonic()
                            value = self.work()
                            self.value, self.at, self.seen = value, time.monotonic(), seen
                            self.took = self.at - started
                        if self.took >= self.SLOW and self.name:  # for the log at debug: which numbers are the slow ones
                            _log.debug("Worked out %s again in %.1fs (asked for %.1fs before)", self.name, self.took,
                                       started - self._began)
                    except Exception:
                        _log.exception("Working out a kept answer went wrong; the last one stays")
                    finally:
                        self._refreshing = False
                        self._done.set()

                threading.Thread(target=run, name="beats-kept", daemon=True).start()
        if wait:
            self._done.wait(wait)
