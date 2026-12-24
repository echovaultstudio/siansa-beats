"""On this day (1.5): what a listener played a year ago, and lately, as lists to play.

Four of them, in this order (:func:`looks_back`), each its songs most played first:

- ``day``, **A year ago today**: this date last year;
- ``year_ago``, **December, last year**: this month of last year;
- ``last_month``, **Last month**;
- ``last_year``, **Your 2025**: all of last year.

They come from the listening history alone (:mod:`beats.listens`), so a song needs no analysis to be in one, and hold
what was played, nothing added. A list with too few songs still in the library isn't made. The day turns on the
listener's own clock.

Each is kept as the mixes are (:meth:`beats.mixes.Mixes._keep`), so it plays days later and has a cover drawn here, in
the look of the daily mixes: the picture of the artist played most in it, and never the same artist's on two of them.

Until 1.5 the Siansa app worked these out itself, from the numbers of ``/api/v1/listens/top``.
"""

import bisect
import datetime
import threading
import time
import urllib.parse

from . import cover, log
from .listens import AT, CREDITS, MONTHS, SONG, zone

_log = log.get("mixes")

SONGS = 50  # songs in a list, the most played
A_FEW = 5  # the fewest songs a list is made of…
A_FEW_THAT_DAY = 3  # …and a single day's
PEOPLE = 4  # the artists named with a list, the most played
SPARE = 3  # looked at for each song wanted: some aren't in the library any more
KEPT = 32  # answers kept


def looks_back(day):
    """What there is to look back on from ``day`` (a date): ``[(id, first day, the day after its last)]``, in the
    order they're shown in. The 29th of February looks back on the 28th."""
    def month(back):
        year, index = divmod(day.year * 12 + day.month - 1 - back, 12)
        first = datetime.date(year, index + 1, 1)
        return first, (first + datetime.timedelta(days=31)).replace(day=1)
    a_year_ago = day.replace(year=day.year - 1, day=28 if (day.month, day.day) == (2, 29) else day.day)
    return [("day", a_year_ago, a_year_ago + datetime.timedelta(days=1)), ("year_ago", *month(12)), ("last_month", *month(1)),
            ("last_year", datetime.date(day.year - 1, 1, 1), datetime.date(day.year, 1, 1))]


def words(which, first):
    """How the list ``which`` (from ``first`` on) is named: ``(name, when it's from, what's in it)``."""
    month = MONTHS[first.month - 1]
    if which == "day":
        return "A year ago today", f"{first.day} {month} {first.year}", "What you played that day, the most played first."
    if which == "last_year":
        return f"Your {first.year}", str(first.year), "What you played most that year."
    return (f"{month}, last year" if which == "year_ago" else "Last month"), f"{month} {first.year}", "What you played most that month."


class OnThisDay:
    def __init__(self, mixes, now=time.time):
        self.mixes, self.store, self.listens, self.now = mixes, mixes.store, mixes.listens, now
        self._lock = threading.Lock()
        self._kept = {}  # what was asked -> its lists, while the listening they're made from stays as it is

    def make(self, user, tz=None, day=None, server=None, apart=None):
        """``user``'s lists on ``day`` (a date; today without one) on the clock of ``tz``, of the songs ``server`` has:
        ``{"user", "tz", "day", "lists": [{"id", "name", "about", "why", "from", "to" (seconds, up to it), "year",
        "month" (None for the whole year), "listens" (all of that time's), "songs": [{"id", "title", "artist", "album",
        "own", "plays"}], "people": [{"name", "plays", "last", "song"}], …as a mix, with its "key" and "cover"}]}``.
        ``apart``: the server's id where there are several, as each one's are kept apart; None with one."""
        user = self.listens.who(user)
        clock = zone(tz)
        day = day or datetime.datetime.fromtimestamp(self.now(), clock).date()
        book = self.listens.book(user) if user else None
        # Everything looked back on is over, so only a history brought in, a removed one or a changed library makes
        # other lists on the same day: how many listens there were before it, and the library they were read with.
        before = bisect.bisect_left(book.ats, self._second(day, clock)) if book else 0
        key = (user, str(tz or ""), day, server, before, book and book.library.version)
        with self._lock:
            lists = self._kept.get(key)
        if lists is None:
            started = time.monotonic()
            lists = self._make(book, day, clock, server) if before else []
            with self._lock:
                if len(self._kept) > KEPT:
                    self._kept.clear()
                self._kept[key] = lists
            _log.info("On this day for %s: %s in %.2fs", user or "nobody",
                      ", ".join(f"{m['name']} ({len(m['songs'])})" for m in lists) or "nothing to look back on", time.monotonic() - started)
        return {"user": user, "tz": tz, "day": day.isoformat(), "lists": self._given(user, day, apart, lists)}

    @staticmethod
    def _second(day, clock):
        """The second ``day`` starts at on ``clock``."""
        return int(datetime.datetime(day.year, day.month, day.day, tzinfo=clock).timestamp())

    def _given(self, user, day, apart, lists):
        """``lists`` as they're given out: each kept playable, with its key and where its cover is."""
        given = [dict(m, key=f"{day.isoformat()}-memory-{m['id']}" + (f"@{apart}" if apart else "")) for m in lists]
        shelves = [{"mixes": given}]
        self.mixes._keep(user, {"shelves": shelves})
        for m in given:
            design = m.pop("design")
            m["cover"] = "api/mixes/cover/" + urllib.parse.quote(m["key"], safe="") + "?" + urllib.parse.urlencode(
                {"user": user or "", "v": cover.version(design, m["name"])})
        self.mixes.covers_ahead(user, {"shelves": shelves})  # drawn before they're asked for
        return given

    def _make(self, book, day, clock, server):
        lists, shown = [], set()  # shown: the artists whose picture is on a cover already
        for which, first, end in looks_back(day):
            start, stop = self._second(first, clock), self._second(end, clock)
            rows = book.between(start, stop)
            played = self._songs(rows, server)
            if len(played) < (A_FEW_THAT_DAY if which == "day" else A_FEW):
                continue
            name, about, why = words(which, first)
            people = self._people(rows, played)
            faces = sorted(people, key=lambda p: p["name"].casefold() in shown)  # one already shown goes behind the others
            if faces:
                shown.add(faces[0]["name"].casefold())
            lists.append({
                "id": which, "name": name, "about": about, "why": why, "from": start, "to": stop, "year": first.year,
                "month": None if which == "last_year" else first.month, "listens": len(rows),
                "named": "sound", "covered": "beats", "cover_named": bool(cover.said(name)),
                "tags": [], "genres": [], "artists": [p["name"] for p in people[:PEOPLE]], "energy": None, "mood": None,
                "people": people[:PEOPLE], "own": len(played),
                "songs": [{"id": r["song"], "title": r["title"], "artist": r["artist"], "album": r["album"] or "", "own": True,
                           "plays": r["listens"]} for r in played],
                "design": {"look": cover.SHELVES["memory"], "songs": [p["song"] for p in faces][:cover.SONGS]},
            })
        return lists

    def _songs(self, rows, server):
        """The songs of ``rows`` that ``server`` has, the most played first, each once: a song listened to under two
        titles (an older tag, "Remastered") is one here."""
        found = {}
        for r in self.listens._top(rows, "songs", SONGS * SPARE):
            if r["song"]:
                found.setdefault(r["song"], dict(r, listens=0))["listens"] += r["listens"]
        here = self.store.item_ids(found, server)
        return sorted((r for r in found.values() if r["song"] in here), key=lambda r: -r["listens"])[:SONGS]

    @staticmethod
    def _people(rows, played):
        """The artists of the list's songs (``played``), the most played in ``rows`` first: ``[{"name", "plays",
        "last" (when last played then), "song" (their most played one in the list)}]``. A guest on a song counts as
        played too, but only an artist with a song of their own in the list is named."""
        place = {r["song"]: n for n, r in enumerate(played)}
        found = {}
        for r in rows:
            for nth, (akey, name) in enumerate(r[CREDITS]):
                one = found.setdefault(akey, {"name": name, "plays": 0, "last": 0, "song": None})
                one["plays"], one["last"] = one["plays"] + 1, r[AT]
                if nth == 0 and r[SONG] in place and (one["song"] is None or place[r[SONG]] < place[one["song"]]):
                    one["song"], one["name"] = r[SONG], name
        return sorted((p for p in found.values() if p["song"]), key=lambda p: (-p["plays"], p["name"].casefold()))
