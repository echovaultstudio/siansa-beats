"""Discover, worked out here from a listener's own listening (0.91; the owner, 8 Dec: "with the goal of keeping Siansa
lightweight, the compute for discovery should happen on Beats… fetch this data on regular schedules and using the
listening data it has. So artists I have listened to more show up more in discovery for that month").

Once a night, for each listener whose app asked for Discover lately (or who asked here, on Listening), this works out:

- **the artists it goes on** (*seeds*): the listener's most played artists, the last :data:`MONTH_DAYS` days counting
  most and all their listening a little (:data:`ALL_TIME`), so an artist played a lot this month leads to more;
- **artists like yours**: the ones Deezer lists as related to the seeds that the library doesn't have, each scored by
  how much its seeds are played and how near it is to them;
- **new releases**: what the most played seeds put out in the last :data:`NEW_DAYS` days that the library lacks;
- **missing albums**: for each seed, how many of their albums and EPs the library has and the ones it lacks.

Everything says which music servers its seeds' songs are on (``servers``), so the app can leave out a server's music
(the kids') without anything being worked out again. Nothing is asked of Deezer but artists' names and Deezer's own
ids; no listens or library leave this service. The app shows what was kept and asks for a preview when one is played.
"""

import datetime
import json
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

from . import log
from .listens import zone

_log = log.get("discover")

DEEZER = "https://api.deezer.com/"
MONTH_DAYS = 30  # "this month": the listening that counts most
ALL_TIME = 0.3  # how much all the listening counts beside the month's, at most
SEEDS = 25  # artists of yours it goes on
RELATED_SEEDS = 15  # of them, the ones Deezer is asked about for related artists
ARTISTS = 18  # artists like yours kept
RELEASE_SEEDS = 12  # of them, the ones whose new releases are looked for
MISSING_SEEDS = 20  # and whose missing albums
NEW_DAYS = 90  # how long a release counts as new
NIGHT_HOUR = 3  # made again after this hour on the listener's clock, once a day
ASKED_DAYS = 14  # a listener whose app hasn't asked for this long isn't worked for
PAUSE = 0.15  # between two questions to Deezer: it takes 50 in 5 seconds
RETRY_SECONDS = 30 * 60  # after a run that failed (Deezer out of reach), before another is started
ASKED = "discover_asked"  # {user: when the app or the page last asked}
HIDDEN = "discover_hidden:"  # + user: artists they said aren't for them

SCHEMA = """
CREATE TABLE IF NOT EXISTS discover_kept (user TEXT PRIMARY KEY, made REAL, data TEXT);
"""


# ---- names ----

_LETTERS = str.maketrans({"æ": "ae", "Æ": "ae", "ø": "o", "Ø": "o", "œ": "oe", "Œ": "oe", "ß": "ss", "đ": "d", "Đ": "d",
                          "ł": "l", "Ł": "l", "þ": "th", "Þ": "th", "'": "", "’": "", "‘": "", "`": ""})


def name_key(text):
    """A name as it's compared: no case, accents, marks or apostrophes ("Sigur Rós – Ágætis" is "sigur ros agaetis",
    "Mirror's" is "mirrors")."""
    text = unicodedata.normalize("NFKD", (text or "").translate(_LETTERS))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return " ".join(re.sub(r"[^\w]+|_", " ", text).split())




def _without_extras(title, keep):
    """``title`` without its bracketed parts ("Album (Deluxe Edition) [2011]") and the space before each, but for those
    ``keep`` says yes to. Read once, left to right: a pattern doing this read a long run of spaces or of opening
    brackets again from every place in it."""
    closes = [at for at, letter in enumerate(title) if letter in ")]"]
    out, done, nth = [], 0, 0
    for at, letter in enumerate(title):
        if letter not in "([" or at < done:
            continue
        while nth < len(closes) and closes[nth] <= at:
            nth += 1
        if nth == len(closes):
            break  # nothing closes this bracket, nor any after it
        end = closes[nth] + 1
        before = title[done:at]
        extra = before[len(before.rstrip()):] + title[at:end]
        out.append(before.rstrip() + (" " + extra if keep(extra) else ""))
        done = end
    return "".join(out) + title[done:]
_OTHER_MUSIC = re.compile(r"\b(remix\w*|live|acoustic|instrumental\w*|demo\w*|unplugged|sessions?)\b", re.IGNORECASE)
# A word that numbers a sequel ("Greatest Hits II", "Vol. 2", "Part 3"): a word apart that is one is another album.
# Spellings of one such word are one word first ("Volume 2" is "Vol. 2").
_SAME = {"volume": "vol", "part": "pt", "chapter": "ch"}
_NUMBERING = re.compile(r"^(\d+|[ivx]+|vol|pt|ch|book)$")
# Words that say which release of an album it is, not which album: left out when two names are compared.
_EDITION = {"ep", "lp", "the", "a", "an", "and", "deluxe", "edition", "version", "remaster", "remastered", "expanded",
            "bonus", "anniversary", "mixed", "mix", "dj", "single", "album", "original", "explicit", "clean", "special",
            "collectors", "complete", "feat", "ft", "featuring"}


def words(title, artist=""):
    """The words that tell an album apart: its name without brackets (unless they say it's other music: remixes, a
    concert, an acoustic take), without its ``artist``'s own name and without the words that only say which release it
    is. Deezer's "fabric presents Chase & Status RTRN II FABRIC (Mixed)" and a library's "Fabric Presents RTRN II
    Fabric" are the same words."""
    def split(text):
        return [w for w in name_key((text or "").replace("&", " and ")).split() if w]
    own = set(split(artist))
    bare = _without_extras(title or "", _OTHER_MUSIC.search).strip() or title
    every = split(bare)
    kept = [w for w in every if w not in _EDITION and w not in own] or [w for w in every if w not in own] or every
    return frozenset(_SAME.get(w, w) for w in kept)


def had(title, artist, mine, songs=(), kind="single"):
    """Whether the library has ``title`` by ``artist``: one of its albums (``mine``) is the same words, or all of the
    shorter name's words (two at least) are in the longer, the words apart not saying it's other music or a sequel's
    number; or, for a single or an EP (``kind``), it's named after one of their songs the library has (``songs``): a
    single of a song on an album you own isn't missing, but a whole album named after its title track is."""
    theirs = words(title, artist)
    if not theirs:
        return False
    for m in mine:
        own = words(m, artist)
        apart = (own - theirs) | (theirs - own)
        if own == theirs or (min(len(own), len(theirs)) >= 2 and (own <= theirs or theirs <= own)
                             and not any(_OTHER_MUSIC.search(w) or _NUMBERING.match(w) for w in apart)):
            return True
    return kind != "album" and any(words(s, artist) == theirs for s in songs)


def missing(theirs, mine, artist="", songs=()):
    """The albums and EPs of ``theirs`` the library lacks, the newest first, and how many it has:
    ``(have, total, [album])``. An EP named after a song you have is a single of it, not counted at all."""
    seen, albums = set(), []
    for a in sorted((a for a in theirs if a["kind"] in ("album", "ep")), key=lambda a: a["released"], reverse=True):
        w = words(a["title"], artist)
        if w not in seen:
            seen.add(w)
            albums.append(a)
    def counted(a):
        w = words(a["title"], artist)
        return a["kind"] == "album" or not any(words(s, artist) == w for s in songs) or any(words(m, artist) == w for m in mine)
    counted = [a for a in albums if counted(a)]
    lacking = [a for a in counted if not had(a["title"], artist, mine, songs, a["kind"])]
    return len(counted) - len(lacking), len(counted), lacking


def fresh(theirs, mine, today, artist="", songs=()):
    """What of ``theirs`` came out in the last :data:`NEW_DAYS` days and the library lacks, singles too, newest first."""
    out, seen = [], set()
    for a in sorted(theirs, key=lambda a: a["released"], reverse=True):
        try:
            days = (today - datetime.date.fromisoformat(a["released"])).days
        except ValueError:
            continue
        w = words(a["title"], artist)
        if not 0 <= days <= NEW_DAYS or a["kind"] == "compile" or w in seen:
            continue
        seen.add(w)
        if not had(a["title"], artist, mine, songs, a["kind"]):
            out.append(a)
    return out


# ---- who it goes on ----

def seeds(month, every, most=SEEDS):
    """The artists it goes on, the most played first: ``month`` and ``every`` are ``[{"artist", "listens"}]`` of the
    last :data:`MONTH_DAYS` days and of all the listening. The month's share is the main part of an artist's weight
    and all time's adds up to :data:`ALL_TIME`, so this month's favourites lead and old ones still come."""
    top_m = max((r["listens"] for r in month), default=0) or 1
    top_a = max((r["listens"] for r in every), default=0) or 1
    found = {}
    for rows, top, share, field in ((month, top_m, 1.0, "month"), (every, top_a, ALL_TIME, "all")):
        for r in rows:
            k = name_key(r["artist"])
            if not k:
                continue
            seed = found.setdefault(k, {"name": r["artist"], "weight": 0.0, "month": 0, "all": 0})
            seed["weight"] += share * r["listens"] / top
            seed[field] = r["listens"]
    ranked = sorted(found.values(), key=lambda s: (-s["weight"], name_key(s["name"])))[:most]
    for s in ranked:
        s["weight"] = round(s["weight"], 4)
    return ranked


def rank(related, weights, mine, most=ARTISTS):
    """Artists like yours from ``related`` (``{seed: [Deezer artist, nearest first]}``): each scored by its seeds'
    ``weights`` and how near it is to each (the first of a seed's list counts whole, the last hardly), the library's
    (``mine``: name keys) and the seeds themselves left out. ``[{…artist, "because": [seeds, the strongest first],
    "score"}]``."""
    scores, because, artist = {}, {}, {}
    for seed, found in related.items():
        weight = weights.get(seed, 0)
        for i, a in enumerate(found):
            k = name_key(a["name"])
            if not k or k in mine or k in weights:
                continue
            part = weight * (1 - i / max(1, len(found)))
            scores[k] = scores.get(k, 0) + part
            because.setdefault(k, {})[seed] = because.get(k, {}).get(seed, 0) + part
            artist.setdefault(k, a)
    out = []
    for k in sorted(scores, key=lambda k: (-scores[k], k)):
        a = artist[k]
        if not a.get("photo"):
            continue  # Deezer's blank: not one to show
        out.append({**a, "because": [s for s, _ in sorted(because[k].items(), key=lambda p: -p[1])],
                    "score": round(scores[k], 4)})
        if len(out) >= most:
            break
    return out


def visible(data, hidden):
    """What's kept, without the artists the listener said aren't for them."""
    if not data:
        return data
    gone = {name_key(h) for h in hidden}
    return {**data, "artists": [a for a in data.get("artists", []) if name_key(a["name"]) not in gone]}


# ---- Deezer ----

class Deezer:
    """Deezer's public catalogue: no account or key. Only artists' names and Deezer's own ids are sent."""

    def __init__(self, opener=None, pause=PAUSE):
        self.open = opener or urllib.request.urlopen
        self.pause = pause
        self._last = 0.0
        self._gate = threading.Lock()  # one pace for every thread that asks

    def get(self, path):
        with self._gate:
            wait = self._last + self.pause - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
        request = urllib.request.Request(DEEZER + path, headers={"User-Agent": "Siansa-Beats"})
        with self.open(request, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8"))
        if isinstance(data, dict) and data.get("error"):
            raise RuntimeError("Deezer: " + str((data["error"] or {}).get("message") or "error"))
        return data

    @staticmethod
    def _artist(a):
        photo = a.get("picture_big") or a.get("picture_medium") or ""
        real = photo.startswith("https://") and "/artist//" not in photo
        return {"id": a.get("id"), "name": a.get("name") or "", "photo": photo if real else None,
                "albums": a.get("nb_album") or 0, "fans": a.get("nb_fan") or 0, "link": a.get("link")}

    def find(self, name):
        """The Deezer artist with this name (any case or accents), or None."""
        q = urllib.parse.quote(name)
        k = name_key(name)
        found = [self._artist(a) for a in self.get(f"search/artist?q={q}&limit=5").get("data", [])]
        return next((a for a in found if name_key(a["name"]) == k), None)

    def related(self, artist_id, limit=20):
        return [self._artist(a) for a in self.get(f"artist/{int(artist_id)}/related?limit={limit}").get("data", [])
                if a.get("id") and a.get("name")]

    def albums(self, artist_id, limit=100):
        out = []
        for a in self.get(f"artist/{int(artist_id)}/albums?limit={limit}").get("data", []):
            if not a.get("id") or not a.get("title"):
                continue
            day = a.get("release_date") or ""
            cover = a.get("cover_medium") or a.get("cover") or ""
            out.append({"id": a["id"], "title": a["title"],
                        "released": day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and day != "0000-00-00" else "",
                        "kind": (a.get("record_type") or "album").lower(),
                        "cover": cover if cover.startswith("https://") else None, "link": a.get("link")})
        return out

    def preview(self, kind, item_id):
        """Thirty seconds of an artist's most played song, or of an album's first: ``{"title", "url"}``, or None.
        Asked for when it's played: Deezer's addresses for them only last a while."""
        path = f"artist/{int(item_id)}/top?limit=5" if kind == "artist" else f"album/{int(item_id)}/tracks?limit=5"
        for t in self.get(path).get("data", []):
            url = t.get("preview") or ""
            if url.startswith("https://"):
                return {"title": t.get("title") or "", "url": url}
        return None


# ---- the work ----

class Discover:
    """Discover for each listener, worked out once a night and kept (``discover_kept``)."""

    def __init__(self, store, listens, deezer=None, now=time.time, background=True):
        self.store, self.listens, self.now = store, listens, now
        self.deezer = deezer or Deezer()
        self.background = background
        self.working = set()
        self.failed_at = {}  # {user: when their last run failed}: not tried again before RETRY_SECONDS
        self._lock = threading.Lock()
        self._one = threading.Lock()  # listeners are worked out one after another, never side by side
        with store._write():
            store.db.executescript(SCHEMA)

    # ---- asked ----

    def asked(self, user):
        """The app or the page asked for ``user``'s Discover: they're worked for each night from now on."""
        user = self.listens.who(user)
        seen = self.store.setting(ASKED) or {}
        if seen.get(user, 0) < self.now() - 3600:  # written at most once an hour
            seen[user] = int(self.now())
            self.store.set_setting(ASKED, seen)
        return user

    def hide(self, user, name):
        """``name`` isn't for ``user``: never shown to them again."""
        user = self.listens.who(user)
        hidden = self.store.setting(HIDDEN + user) or []
        if name_key(name) not in {name_key(h) for h in hidden}:
            self.store.set_setting(HIDDEN + user, (hidden + [name])[-500:])

    # ---- kept ----

    def kept(self, user):
        rows = self.store._rows("SELECT made, data FROM discover_kept WHERE user=?", (user,))
        return (rows[0]["made"], json.loads(rows[0]["data"])) if rows else (None, None)

    def answer(self, user, tz=None):
        """What's kept for ``user``: ``{"made", "working", "seeds", "artists", "releases", "missing"}``. Worked out
        now in the background when nothing is kept yet, or it's from before last night."""
        user = self.asked(user)
        made, data = self.kept(user)
        if (made is None or self.due(made, tz)) and self.start(user) and not self.background:
            made, data = self.kept(user)
        hidden = self.store.setting(HIDDEN + user) or []
        return {"user": user, "made": made, "working": user in self.working, **(visible(data, hidden) or
                {"seeds": [], "artists": [], "releases": [], "missing": []})}

    def due(self, made, tz=None):
        """Whether what was made at ``made`` is from before the last night's :data:`NIGHT_HOUR` on ``tz``'s clock."""
        here = zone(tz or "UTC")
        now = datetime.datetime.fromtimestamp(self.now(), here)
        night = now.replace(hour=NIGHT_HOUR, minute=0, second=0, microsecond=0)
        if now < night:
            night -= datetime.timedelta(days=1)
        return made < night.timestamp()

    def start(self, user):
        """Works ``user``'s Discover out in the background, unless it's already being worked out or its last run failed
        less than :data:`RETRY_SECONDS` ago. One listener at a time: Deezer's pace is shared."""
        with self._lock:
            if user in self.working or self.now() - self.failed_at.get(user, -RETRY_SECONDS) < RETRY_SECONDS:
                return False
            self.working.add(user)

        def work():
            try:
                with self._one:
                    self.work(user)
                self.failed_at.pop(user, None)
            except Exception:  # noqa: BLE001 - kept as it was; tried again after RETRY_SECONDS
                self.failed_at[user] = self.now()
                _log.exception("Discover for %s wasn't worked out", user or "the listener")
            finally:
                with self._lock:
                    self.working.discard(user)
        if self.background:
            threading.Thread(target=work, name="discover", daemon=True).start()
        else:
            work()
        return True

    def nightly(self, tz=None):
        """Each listener asked for in the last :data:`ASKED_DAYS` days whose Discover is from before last night gets
        it worked out again. How many were started."""
        seen = self.store.setting(ASKED) or {}
        started = 0
        for user, at in seen.items():
            if at < self.now() - ASKED_DAYS * 86400:
                continue
            made, _ = self.kept(user)
            if made is None or self.due(made, tz):
                started += self.start(user)
        return started

    # ---- what the library has ----

    def library(self):
        """``{artist key: {"servers": {server}, "albums": {name}, "songs": {title}}}`` of every song here."""
        out = {}
        rows = self.store._rows("SELECT s.artist, s.album, s.title, l.server FROM songs s LEFT JOIN links l ON l.song_id=s.id")
        for r in rows:
            k = name_key(r["artist"])
            if not k:
                continue
            a = out.setdefault(k, {"servers": set(), "albums": set(), "songs": set()})
            if r["server"]:
                a["servers"].add(r["server"])
            if r["album"]:
                a["albums"].add(r["album"])
            if r["title"]:
                a["songs"].add(r["title"])
        return out

    def work(self, user):
        """Works out and keeps ``user``'s Discover. What was kept."""
        started = time.monotonic()
        now = int(self.now())
        month = self.listens.top(user, "artists", now - MONTH_DAYS * 86400, now + 1, limit=80)
        every = self.listens.top(user, "artists", 0, now + 1, limit=80)
        chosen = seeds(month, every)
        lib = self.library()
        for s in chosen:
            s["servers"] = sorted(lib.get(name_key(s["name"]), {}).get("servers", ()))
        servers_of = {s["name"]: s["servers"] for s in chosen}
        weights = {name_key(s["name"]): s["weight"] for s in chosen}
        ids, asked, failed = {}, 0, 0

        def deezer_id(name):
            nonlocal asked, failed
            if name not in ids:
                asked += 1
                try:
                    found = self.deezer.find(name)
                except Exception as e:  # noqa: BLE001 - that artist is left out
                    _log.info("Deezer didn't find %s: %s", name, e)
                    found, failed = None, failed + 1
                ids[name] = found and found["id"]
            return ids[name]

        related, related_ok, related_broken, albums_ok, albums_broken = {}, 0, 0, 0, 0
        for s in chosen[:RELATED_SEEDS]:
            i = deezer_id(s["name"])
            if not i:
                continue
            try:
                asked += 1
                related[name_key(s["name"])] = self.deezer.related(i)
                related_ok += 1
            except Exception as e:  # noqa: BLE001
                related_broken += 1
                _log.info("No related artists of %s from Deezer: %s", s["name"], e)
        if chosen and failed and not any(ids.values()):
            raise RuntimeError("Deezer couldn't be reached: what was kept stays")
        names = {name_key(s["name"]): s["name"] for s in chosen}
        artists = rank(related, weights, set(lib))
        for a in artists:
            a["because"] = [names[k] for k in a["because"]]
            a["servers"] = sorted({sv for b in a["because"] for sv in servers_of.get(b, ())})

        today = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date()
        releases, lacking = [], []
        for n, s in enumerate(chosen[:max(RELEASE_SEEDS, MISSING_SEEDS)]):
            i = deezer_id(s["name"])
            if not i:
                continue
            try:
                asked += 1
                theirs = self.deezer.albums(i)
                albums_ok += 1
            except Exception as e:  # noqa: BLE001
                albums_broken += 1
                _log.info("No albums of %s from Deezer: %s", s["name"], e)
                continue
            mine = lib.get(name_key(s["name"]), {})
            albums, songs = mine.get("albums", ()), mine.get("songs", ())
            if n < RELEASE_SEEDS:
                releases += [{**a, "artist": s["name"], "servers": s["servers"]} for a in fresh(theirs, albums, today, s["name"], songs)]
            if n < MISSING_SEEDS:
                have, total, gone = missing(theirs, albums, s["name"], songs)
                if total:
                    lacking.append({"artist": s["name"], "deezer": i, "have": have, "total": total,
                                    "servers": s["servers"], "albums": gone})
        # Deezer went away partway (or refused on its quota), in either part: what was kept stays, rather than empty lists.
        if (related_broken and not related_ok) or (albums_broken and not albums_ok):
            raise RuntimeError(f"Deezer stopped answering after the artists were found ({related_broken + albums_broken} questions failed)")
        releases.sort(key=lambda r: r["released"], reverse=True)
        data = {"seeds": chosen, "artists": artists, "releases": releases[:40], "missing": lacking}
        with self.store._write():
            self.store.db.execute("INSERT OR REPLACE INTO discover_kept VALUES (?, ?, ?)", (user, self.now(), json.dumps(data)))
        _log.info("Discover for %s: %d artists like theirs, %d new releases, %d artists' missing albums, from %d of "
                  "theirs (%d questions to Deezer, %.0f s)", user or "the listener", len(artists), len(releases),
                  len(lacking), len(chosen), asked, time.monotonic() - started)
        return data
