"""Concerts by the artists each listener plays, near a town (0.93, the owner, 9 Dec: "we need to find a service with a
free api"; "build it temporarily … we might remove this feature entirely at any point").

From Google's event listings through SerpApi (serpapi.com, ``engine=google_events``), with the owner's own free key:
250 searches a month. Each night a few of a listener's most played artists are looked up in turn ("<artist> concerts
in <town>"), so the month's searches go round their top artists about once a week; what's found is kept until the
artist's next turn. The app reads it from ``GET /api/v1/concerts``.

Everything about it is here, in one table (``concerts_kept``) and one setting (``concerts``), so it can be taken out
whole: this file, its lines in server.py and api_v1.py, its card on the page, and its test.
"""

import datetime
import json
import re
from collections import Counter
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import log
from .discover import ASKED, ASKED_DAYS, MONTH_DAYS, NIGHT_HOUR, name_key, seeds
from .listens import SONG, style_name, zone

_log = log.get("concerts")

SERPAPI = "https://serpapi.com/search.json"
SETTING = "concerts"  # {"key": sealed, "town": "Helsinki", "month": "2026-12", "used": 31}
NEXT = "concerts_next:"  # + user: where in their artists the next night starts
BUDGET = 240  # searches a month (SerpApi's free plan has 250: a few left for trying the key)
ARTISTS = 40  # a listener's artists looked up in turn
KEEP_DAYS = 21  # what an artist's last look found is shown for at most this long
MOST = 150  # concerts given out at most (grouped by artist where they're shown)
PHOTOS_A_TURN = 10  # pictures asked for at most in one turn, of artists found playing before there were pictures
GENRE_DAYS = 90  # the genres of what was played lately …
GENRES = 3  # … the most played of them …
GENRE_ARTISTS = 15  # … and this many artists of the library in them, played less
RELATED = 15  # artists like yours, from Discover
LOOK_NOW = 3  # searches one press of Look now takes (the owner: "should be able to trigger it any time")
FAVOURITES_HOURS = 24  # the music server's favourites are read again after this long
# Artists not looked up (0.93.1, the owner: "some of my most played artists aren't even active anymore"): those
# MusicBrainz says have ended (a band split, an artist who died), and those whose last few looks found nothing, for a while.
MUSICBRAINZ = "https://musicbrainz.org/ws/2/artist/"
MB_AGAIN_DAYS = 90  # what MusicBrainz said is asked again after this long
MB_PAUSE = 1.1  # MusicBrainz takes one question a second
MB_A_NIGHT = 20  # artists asked about at most in one turn
EMPTY_LOOKS = 3  # looks in a row that found nothing …
QUIET_DAYS = 60  # … rest the artist this long

SCHEMA = """
CREATE TABLE IF NOT EXISTS concerts_kept (
    user TEXT, artist TEXT, checked INTEGER, data TEXT, PRIMARY KEY (user, artist)
);
CREATE TABLE IF NOT EXISTS concerts_artists (
    artist TEXT PRIMARY KEY, ended INTEGER, asked INTEGER, empty INTEGER DEFAULT 0, last INTEGER DEFAULT 0
);
"""

# Where a country is (0.93.1, the owner: "Should be possible to set this by continent… With your town first").
CONTINENTS = ("Europe", "North America", "South America", "Asia", "Oceania", "Africa")
_COUNTRIES = {
    "Europe": "Albania Andorra Austria Belarus Belgium Bosnia and Herzegovina Bulgaria Croatia Cyprus Czechia Czech Republic "
              "Denmark Estonia Finland France Germany Greece Hungary Iceland Ireland Italy Kosovo Latvia Liechtenstein Lithuania "
              "Luxembourg Malta Moldova Monaco Montenegro Netherlands North Macedonia Norway Poland Portugal Romania San Marino "
              "Serbia Slovakia Slovenia Spain Sweden Switzerland Ukraine United Kingdom UK England Scotland Wales Northern Ireland",
    "North America": "United States USA US Canada Mexico Cuba Jamaica Puerto Rico Costa Rica Panama Guatemala Dominican Republic",
    "South America": "Argentina Bolivia Brazil Chile Colombia Ecuador Paraguay Peru Uruguay Venezuela",
    "Asia": "China Hong Kong India Indonesia Israel Japan Malaysia Philippines Singapore South Korea Korea Taiwan Thailand "
            "Turkey Türkiye United Arab Emirates UAE Vietnam Saudi Arabia Qatar",
    "Oceania": "Australia New Zealand",
    "Africa": "Egypt Kenya Morocco Nigeria South Africa Tunisia Ghana",
}
_PLACES = {}
for _continent, _names in _COUNTRIES.items():
    for _country in re.findall(r"Bosnia and Herzegovina|Czech Republic|North Macedonia|San Marino|United Kingdom|Northern Ireland|"
                               r"United States|Costa Rica|Puerto Rico|Dominican Republic|South America|Hong Kong|South Korea|"
                               r"United Arab Emirates|Saudi Arabia|New Zealand|South Africa|\S+", _names):
        _PLACES[_country.casefold()] = _continent


def continent_of(country):
    """The continent of a listing's place's last part ("Finland", "Germany"); a US state ("TX") is North America;
    None when it isn't known."""
    country = (country or "").strip()
    known = _PLACES.get(country.casefold())  # first: "UK" is a country, not a state (Gitar)
    if known:
        return known
    return "North America" if re.fullmatch(r"[A-Z]{2}", country) else None


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_DAY = re.compile(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})\b")
_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([AaPp][Mm])?\b")


def when(start_date, said, today):
    """The day and time of a listing: Google gives "Mar 14" and "Sat, Mar 14, 8 – 11 PM", without the year. It's the
    next March 14th from ``today`` (a day just gone is still this year's). ``("2027-03-14", "20:00")``, or None."""
    found = _DAY.search(start_date or "") or _DAY.search(said or "")
    if not found or found.group(1).lower() not in _MONTHS:
        return None
    month, day = _MONTHS[found.group(1).lower()], int(found.group(2))
    try:
        date = datetime.date(today.year, month, day)
        if date < today - datetime.timedelta(days=1):
            date = datetime.date(today.year + 1, month, day)
    except ValueError:
        return None
    # Its start, after the day: "8 – 11 PM" starts at 8 PM (the first time takes the next one's AM or PM).
    clock = ""
    rest = said or ""
    found_day = _DAY.search(rest)
    times = list(_TIME.finditer(rest[found_day.end():] if found_day else rest))
    if times:
        first = times[0]
        half = next((t.group(3) for t in times if t.group(3)), None)
        if half:
            hour = int(first.group(1)) % 12 + (12 if half.lower() == "pm" else 0)
            clock = f"{hour:02d}:{int(first.group(2) or 0):02d}"
    return date.isoformat(), clock


def theirs(artist, title):
    """Whether a listing is ``artist``'s: their name, as whole words, in its title ("Sleep Token – Even In Arcadia
    Tour"). A search for an artist near a town also finds the town's other evenings."""
    key = name_key(artist)
    return bool(key) and re.search(r"(^| )" + re.escape(key) + r"( |$)", name_key(title)) is not None


def concerts_of(artist, results, today, like="", town="", area=""):
    """``artist``'s concerts in SerpApi's ``events_results``, as the app shows them: ``{"id", "artist", "name", "date",
    "time", "venue", "city", "country", "link", "like", "near"}``. ``near``: in ``town``. With an ``area`` (a continent)
    only those there are kept, the town's too; without one, only the town's."""
    out = []
    for e in results or []:
        title = str(e.get("title") or "")
        if not theirs(artist, title):
            continue
        day = when((e.get("date") or {}).get("start_date"), (e.get("date") or {}).get("when"), today)
        if day is None:
            continue
        address = [str(a) for a in (e.get("address") or []) if a]
        venue = str((e.get("venue") or {}).get("name") or (address[0] if address else ""))
        place = address[-1] if len(address) > 1 else ""
        city, _, country = place.partition(", ")
        near = bool(town) and name_key(town) in {name_key(city), name_key(place)}
        if town and not near and (not area or continent_of(country) != area):
            continue
        tickets = [t.get("link") for t in (e.get("ticket_info") or []) if t.get("link")]
        link = tickets[0] if tickets else (e.get("link") or (e.get("venue") or {}).get("link"))
        out.append({"id": f"{name_key(artist)}|{day[0]}|{name_key(venue)}", "artist": artist,
                    "name": "" if name_key(title) == name_key(artist) else title, "date": day[0], "time": day[1],
                    "venue": venue, "city": city, "country": country, "link": link, "like": like, "near": near})
    return out


def interleave(first, second, every):
    """``first`` with one of ``second`` after each ``every`` of it, the rest of either after."""
    out, j = [], 0
    for i, item in enumerate(first, 1):
        out.append(item)
        if i % every == 0 and j < len(second):
            out.append(second[j])
            j += 1
    return out + list(second[j:])


class Concerts:
    """Concerts for each listener asked for lately (``discover_asked``), looked up a few artists a night."""

    def __init__(self, store, listens, vault, opener=None, now=time.time, pause=MB_PAUSE, discover=None, servers=None):
        self.store, self.listens, self.vault, self.now, self.pause = store, listens, vault, now, pause
        self.discover, self.servers = discover, servers  # artists like yours; the music servers' favourites
        self.open = opener or urllib.request.urlopen
        self._lock = threading.Lock()
        self.error = None
        self.looking = False
        with store._write():
            store.db.executescript(SCHEMA)
            # Each artist's picture (0.93.3, the owner: "No picture"), from Deezer as Discover finds it.
            if "photo" not in {r[1] for r in store.db.execute("PRAGMA table_info(concerts_artists)")}:
                store.db.execute("ALTER TABLE concerts_artists ADD COLUMN photo TEXT")

    # ---- settings ----

    def _saved(self):
        saved = self.store.setting(SETTING) or {}
        return saved if isinstance(saved, dict) else {}

    def status(self, tz=None):
        """``{"on", "town", "used", "budget", "error"}``: never the key."""
        s = self._saved()
        month = self._month()
        used = s.get("used", 0) if s.get("month") == month else 0
        spent = "This month's searches are used up: looked for again next month" if used >= BUDGET else None
        return {"on": bool(s.get("key") and s.get("town")), "town": s.get("town") or "", "key": bool(s.get("key")),
                "area": s.get("area") or "", "areas": list(CONTINENTS),
                "used": used, "budget": BUDGET, "error": self.error or spent, "looking": self.looking,
                "today": not self.due(tz)}  # tonight's turn is done

    def set(self, key=None, town=None, forget=False, area=None):
        """Keeps the SerpApi ``key`` (sealed), the ``town`` and the ``area`` (a continent, or "" for the town only);
        ``forget`` takes them away, and what was found."""
        s = dict(self._saved())
        if forget:
            self.store.set_setting(SETTING, {k: v for k, v in s.items() if k in ("month", "used")})
            with self.store._write():
                self.store.db.execute("DELETE FROM concerts_kept")
            self.error = None
            return self.status()
        if key is not None and str(key).strip():
            s["key"] = self.vault.seal(str(key).strip())
        if town is not None:
            if name_key(town) != name_key(s.get("town") or ""):  # another town: what was found is for the old one
                with self.store._write():
                    self.store.db.execute("DELETE FROM concerts_kept")
            s["town"] = str(town).strip()
        if area is not None:
            area = area if area in CONTINENTS else ""
            if area != (s.get("area") or ""):  # looked for elsewhere now: what was found was for the old area
                with self.store._write():
                    self.store.db.execute("DELETE FROM concerts_kept")
            s["area"] = area
        self.store.set_setting(SETTING, s)
        self.error = None
        return self.status()

    def _month(self):
        return datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc).strftime("%Y-%m")

    def _spend(self):
        """One search taken from the month's :data:`BUDGET`; False when it's spent."""
        s = dict(self._saved())
        if s.get("month") != self._month():
            s["month"], s["used"] = self._month(), 0
        if s.get("used", 0) >= BUDGET:
            return False
        s["used"] = s.get("used", 0) + 1
        self.store.set_setting(SETTING, s)
        return True

    # ---- looking ----

    def search(self, key, artist, town, area=""):
        """One search: near ``town``, or across ``area`` (a continent) when one's set."""
        query = urllib.parse.urlencode({"engine": "google_events", "q": f"{artist} concerts in {area or town}", "api_key": key})
        try:
            with self.open(urllib.request.Request(f"{SERPAPI}?{query}", headers={"User-Agent": "SiansaBeats"}), timeout=30) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise PermissionError("SerpApi didn't take the key") from e
            if e.code == 429:
                raise PermissionError("SerpApi's searches for the month are used up") from e
            raise
        if data.get("error") and "hasn't returned any results" not in str(data["error"]):
            raise RuntimeError(str(data["error"]))
        return data.get("events_results") or []

    def shares(self, users, today):
        """How many searches each of ``users`` gets tonight (Gitar's finding): what's left of the month spread over the
        nights left in it, so the month never runs out early; taken in turn when there are fewer than listeners."""
        s = self._saved()
        left = BUDGET - (s.get("used", 0) if s.get("month") == self._month() else 0)
        nights = (datetime.date(today.year + (today.month == 12), today.month % 12 + 1, 1) - today).days
        tonight = max(0, left) // max(1, nights)
        out = {u: tonight // len(users) for u in users}
        extra = tonight % len(users)
        start = today.toordinal() % len(users)
        for i in range(extra):
            out[users[(start + i) % len(users)]] += 1
        return out

    # ---- who's still playing ----

    def _artist(self, artist):
        rows = self.store._rows("SELECT ended, asked, empty, last FROM concerts_artists WHERE artist=?", (name_key(artist),))
        return dict(rows[0]) if rows else {"ended": None, "asked": 0, "empty": 0, "last": 0}

    def _keep_artist(self, artist, **changed):
        row = {**self._artist(artist), **changed}
        with self.store._write():
            self.store.db.execute(  # its picture kept as it is
                "INSERT INTO concerts_artists (artist, ended, asked, empty, last) VALUES (?, ?, ?, ?, ?) ON CONFLICT (artist) DO UPDATE "
                "SET ended=excluded.ended, asked=excluded.asked, empty=excluded.empty, last=excluded.last",
                (name_key(artist), row["ended"], row["asked"], row["empty"], row["last"]))

    def ended(self, artist):
        """Whether MusicBrainz says ``artist`` has ended (a band that split, an artist who died): the best match with
        their name, else not ended. ``None`` when it couldn't be asked."""
        query = urllib.parse.urlencode({"query": f'artist:"{artist}"', "fmt": "json", "limit": 5})
        try:
            with self.open(urllib.request.Request(f"{MUSICBRAINZ}?{query}", headers={"User-Agent": "SiansaBeats (https://siansa.app)"}), timeout=20) as r:
                data = json.loads(r.read().decode("utf-8"))
        except (OSError, ValueError) as e:
            _log.debug("MusicBrainz wasn't asked about %s: %s", artist, e)
            return None
        same = [a for a in data.get("artists") or [] if name_key(a.get("name")) == name_key(artist) and int(a.get("score") or 0) >= 90]
        return bool(same and (same[0].get("life-span") or {}).get("ended"))

    def skipped(self, artist, asking):
        """Whether ``artist`` isn't looked up tonight: ended, or resting after :data:`EMPTY_LOOKS` empty looks.
        ``asking``: how many more MusicBrainz may be asked about this turn (a list, so it's counted down)."""
        known = self._artist(artist)
        if known["ended"] is None or known["asked"] < self.now() - MB_AGAIN_DAYS * 86400:
            if asking[0] > 0:
                asking[0] -= 1
                if self.pause and asking[1]:
                    time.sleep(self.pause)
                asking[1] = True
                said = self.ended(artist)
                if said is not None:
                    self._keep_artist(artist, ended=int(said), asked=int(self.now()))
                    known["ended"] = int(said)
        if known["ended"]:
            return True
        return known["empty"] >= EMPTY_LOOKS and known["last"] >= self.now() - QUIET_DAYS * 86400

    def _looked(self, artist, found):
        """After a look: an artist found playing starts over; an empty look counts towards a rest. One found playing
        gets their picture, once."""
        known = self._artist(artist)
        empty = 0 if found else (0 if known["empty"] >= EMPTY_LOOKS else known["empty"]) + 1
        self._keep_artist(artist, empty=empty, last=int(self.now()))
        if found and self.photo(artist) is None:
            self.find_photo(artist)

    def photo(self, artist):
        """``artist``'s picture's address: "" when Deezer had none, None when it wasn't asked yet."""
        rows = self.store._rows("SELECT photo FROM concerts_artists WHERE artist=?", (name_key(artist),))
        return rows[0]["photo"] if rows else None

    def find_photo(self, artist):
        """Asks Deezer for ``artist``'s picture (through Discover's client, at its pace) and keeps it."""
        deezer = getattr(self.discover, "deezer", None)
        if deezer is None:
            return
        try:
            found = deezer.find(artist)
        except Exception as e:  # noqa: BLE001 - without a picture: asked again at the artist's next turn
            _log.debug("Concerts: no picture of %s: %s", artist, e)
            return
        with self.store._write():
            self.store.db.execute("UPDATE concerts_artists SET photo=? WHERE artist=?", ((found or {}).get("photo") or "", name_key(artist)))

    def artists(self, user):
        """``user``'s artists to look up, ``[(name, like)]``: their most played (this month's weighted with all their
        listening) and their music server's favourites, then artists of their library in the genres they played most
        lately and artists like theirs (Discover's), taken in turn (0.93.1, the owner: "worth looking at top genres …
        and artists related around those genres"; "favourite artists from navidrome"). ``like``: who a related one is
        like; "" for their own and their library's."""
        now = int(self.now())
        month = self.listens.top(user, "artists", now - MONTH_DAYS * 86400, now + 1, limit=80)
        every = self.listens.top(user, "artists", 0, now + 1, limit=80)
        top = [s["name"] for s in seeds(month, every, most=ARTISTS)]
        favourites = self.favourites(user)
        played = {name_key(n) for n in top + favourites}
        # In your library, so shown as yours ("You play them"); the genre only picks them.
        genre = [(n, "") for n, _ in self.genre_artists(user) if name_key(n) not in played]
        related = [(n, like) for n, like in self.related(user) if name_key(n) not in played]
        yours = interleave([(n, "") for n in top], [(n, "") for n in favourites], 2)
        out, seen = [], set()
        for name, like in interleave(interleave(yours, genre, 2), related, 3):
            if name_key(name) not in seen:
                seen.add(name_key(name))
                out.append((name, like))
        return out

    def favourites(self, user):
        """The artists ``user`` marked as favourites on the music servers they sign in to here (by the same user
        name): read once a day, kept between."""
        if self.servers is None:
            return []
        kept = self.store.setting("concerts_favourites:" + user) or {}
        if kept.get("at", 0) >= self.now() - FAVOURITES_HOURS * 3600:
            return kept.get("names") or []
        names = []
        for server in self.servers.all():
            if str(server.get("user") or "").casefold() != str(user or "").casefold():
                continue
            try:
                names += self.servers.client(server["id"]).favourite_artists()
            except Exception as e:  # noqa: BLE001 - a server out of reach: its favourites next time
                _log.info("Concerts: %s's favourites weren't read: %s", server.get("name") or server["id"], e)
        names = list(dict.fromkeys(n for n in names if n))
        self.store.set_setting("concerts_favourites:" + user, {"at": int(self.now()), "names": names})
        return names

    def genre_artists(self, user):
        """``[(artist, genre)]``: artists of the library in the :data:`GENRES` genres ``user`` played most in the last
        :data:`GENRE_DAYS` days, the ones with the most songs in them first, taken from each genre in turn."""
        _, styles_of = self.listens.song_facts()
        now = int(self.now())
        played = Counter(styles_of.get(r[SONG]) for r in self.listens.book(user).between(now - GENRE_DAYS * 86400, now + 1))
        played.pop(None, None)
        tops = [g for g, _ in played.most_common(GENRES)]
        if not tops:
            return []
        artist_of = {r["id"]: r["artist"] for r in self.store._rows("SELECT id, artist FROM songs")}
        by_genre = {g: Counter() for g in tops}
        for song, style in styles_of.items():
            if style in by_genre and artist_of.get(song):
                by_genre[style][artist_of[song]] += 1
        lists = [[(a, style_name(g)) for a, _ in by_genre[g].most_common(GENRE_ARTISTS)] for g in tops]
        out = []
        for i in range(GENRE_ARTISTS):
            out += [lst[i] for lst in lists if i < len(lst)]
        return out[:GENRE_ARTISTS]

    def related(self, user):
        """``[(artist, who they're like)]``: Discover's artists like ``user``'s, as it worked them out last night."""
        if self.discover is None:
            return []
        _, data = self.discover.kept(user)
        return [(a["name"], (a.get("because") or [""])[0]) for a in (data or {}).get("artists") or []][:RELATED]

    def night(self, tz=None, top=False, only=None, share=None):
        """Tonight's turn: the month's searches shared out over its days and the listeners asked for lately, each
        looking up their next artists. ``only`` and ``share``: one listener's next ``share`` artists (Look now). How
        many were looked up. Why it does nothing is said in the log."""
        s = self._saved()
        if not (s.get("key") and s.get("town")):
            _log.info("Concerts: off, as no town or SerpApi key is set (Listening › Settings › Concerts)")
            return 0
        if not self._lock.acquire(blocking=False):
            _log.info("Concerts: already looking")
            return 0
        try:
            key, town, area = self.vault.open(s["key"]), s["town"], s.get("area") or ""
            asked = self.store.setting(ASKED) or {}
            users = [u for u, at in asked.items() if at >= self.now() - ASKED_DAYS * 86400]
            if only is not None:
                users = [self.listens.who(only)]
            if not users:
                _log.info("Concerts: nobody to look up for yet (the app or the page asks for a listener's Discover first)")
                return 0
            today = datetime.datetime.fromtimestamp(self.now(), zone(tz or "UTC")).date()
            shares = {u: share for u in users} if share is not None else self.shares(users, today)
            looked, failed = 0, None
            asking = [MB_A_NIGHT, False]  # MusicBrainz questions left this turn, and whether one was asked (Gitar: per turn)
            for user in users:
                names = self.artists(user)
                if not names or not shares.get(user):
                    _log.info("Concerts: none to look up for %s %s", user or "the listener",
                              "tonight (the month's searches are shared out)" if names else "(no listens yet)")
                    continue
                # From the most played ([top], Look now) or where the turn left off.
                start = 0 if top else int(self.store.setting(NEXT + user) or 0) % len(names)
                taken, i = 0, 0
                try:
                    while taken < shares[user] and i < len(names):
                        artist, like = names[(start + i) % len(names)]
                        i += 1
                        if self.skipped(artist, asking):  # ended, or resting: no search spent on them
                            continue
                        if not self._spend():
                            self.error = "This month's searches are used up: looked for again next month"
                            return looked
                        taken += 1
                        try:
                            found = concerts_of(artist, self.search(key, artist, town, area), today, like, town, area)
                        except PermissionError:
                            raise
                        except (RuntimeError, OSError, ValueError) as e:  # this artist's search failed: on to the next (Gitar)
                            _log.warning("Concerts: %s wasn't looked up: %s", artist, e)
                            failed = f"{artist} wasn't looked up: {e}"
                            continue
                        with self.store._write():
                            self.store.db.execute("INSERT OR REPLACE INTO concerts_kept (user, artist, checked, data) VALUES (?, ?, ?, ?)",
                                                  (user, name_key(artist), int(self.now()), json.dumps(found)))
                        self._looked(artist, found)
                        looked += 1
                finally:
                    # Where the next turn starts, whatever happened: an artist that fails never holds the turn up. Look
                    # now leaves the turn where it was.
                    if not top:
                        self.store.set_setting(NEXT + user, (start + i) % len(names))
            # Pictures of artists found playing before they had one (0.93.3).
            missing = self.store._rows("SELECT DISTINCT k.data, a.artist FROM concerts_kept k LEFT JOIN concerts_artists a ON a.artist = k.artist "
                                       "WHERE k.data != '[]' AND a.photo IS NULL LIMIT ?", (PHOTOS_A_TURN,))
            for r in missing:
                first = json.loads(r["data"] or "[]")
                if first:
                    if r["artist"] is None:
                        self._keep_artist(first[0]["artist"])
                    self.find_photo(first[0]["artist"])
            self.error = failed
            _log.info("Concerts: %d artist(s) looked up near %s", looked, town)
            return looked
        except PermissionError as e:
            self.error = str(e)
            _log.warning("Concerts: %s", e)
            return 0
        finally:
            self._lock.release()

    def due(self, tz=None):
        """Whether tonight's turn hasn't been taken yet: once a day, after :data:`NIGHT_HOUR` on the listener's clock."""
        here = zone(tz or "UTC")
        now = datetime.datetime.fromtimestamp(self.now(), here)
        night = now.replace(hour=NIGHT_HOUR, minute=30, second=0, microsecond=0)
        if now < night:
            night -= datetime.timedelta(days=1)
        return (self.store.setting("concerts_last") or 0) < night.timestamp()

    def look_now(self, user="", tz=None, background=True):
        """``user``'s next :data:`LOOK_NOW` artists looked up now, in the background (the owner: "should be able to
        trigger it any time… I need to test it first"): the most played first, then on in turn, as the nights go on.
        Any time, from the month's searches; the night still takes its turn. False when it's off or already looking."""
        if not self.status()["on"] or self._lock.locked():
            return False
        self.looking = True

        def run():
            try:
                self.night(tz, only=user, share=LOOK_NOW)
            except Exception:  # noqa: BLE001 - said in the log; the page shows what's kept
                _log.exception("Concerts weren't looked up")
            finally:
                self.looking = False
        if background:
            threading.Thread(target=run, name="concerts-now", daemon=True).start()
        else:
            run()
        return True

    def nightly(self, tz=None):
        # Off (no key or town yet): nothing is marked done, so saving them is followed by a turn within minutes.
        # While Look now is looking, the night waits for the next tick rather than being marked done unrun (Gitar).
        if not self.status()["on"] or not self.due(tz) or self._lock.locked():
            return 0
        self.store.set_setting("concerts_last", int(self.now()))
        return self.night(tz)

    # ---- answered ----

    def answer(self, user, tz=None):
        """``user``'s concerts still to come, soonest first: ``{"on", "town", "concerts", "checked", "artists"}``."""
        status = self.status(tz)
        user = self.listens.who(user)
        today = datetime.datetime.fromtimestamp(self.now(), zone(tz or "UTC")).date().isoformat()
        rows = self.store._rows("SELECT artist, checked, data FROM concerts_kept WHERE user=? AND checked >= ?",
                                (user, int(self.now()) - KEEP_DAYS * 86400))
        found = {}
        for r in rows:
            for c in json.loads(r["data"] or "[]"):
                if c.get("date", "") >= today:
                    found.setdefault(c["id"], c)
        # The town's first, then the rest of the area, each soonest first (the owner: "With your town first").
        concerts = sorted(found.values(), key=lambda c: (not c.get("near", True), c["date"], c.get("time") or ""))[:MOST]
        photos = {r["artist"]: r["photo"] for r in self.store._rows("SELECT artist, photo FROM concerts_artists WHERE photo != ''")}
        concerts = [{**c, "photo": photos.get(name_key(c["artist"]))} for c in concerts]
        return {"on": status["on"], "town": status["town"], "area": status["area"], "source": "google", "error": status["error"],
                "checked": len(rows), "concerts": concerts}
