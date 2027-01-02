"""Mixes made for a listener from their own listening (0.53): no sunny mixes when it's dark outside, and mixes
made here from when, what and how the listener listens.

The app's mixes for the time of day were a fixed list by the clock. These are made from what Siansa Beats keeps:

- **when you listen**: every listen's hour and day, on the listener's own clock. The week is cut in ten *slots*: five
  parts of the day (:data:`PARTS`) on weekdays and at the weekend. A slot's songs are the ones played in it, a recent
  listen counting for more (``half_life`` days halve it: :mod:`beats.mix_settings`) and a listen from the same weeks of an earlier year for a
  little more again (:data:`SEASON_DAYS`, :data:`SEASON_WEIGHT`): December sounds like last December;
- **what you listen to**: the slot's songs fall into a few groups that sound alike (their MusiCNN vectors, the same the
  similar songs come from). Each group is a mix: some of its own songs, and around them songs that sound like them and
  weren't played lately (``fresh_days``), at most :data:`PER_ARTIST` by one artist;
- **what it's like outside**: where the sun is, worked out from the day and the place (the time zone's city, or a
  latitude and longitude from the app): no weather service is asked. In the dark the calmer, darker groups come
  first; the less is known of a slot, the more the hour and the daylight count (:data:`LEAN`);
- **what each is called**: by turns from the moment, its sound or who's in it (0.61): "Rainy Folk", "Smoky Indie
  Rock", "Loathe, Spiritbox & more", no first word twice on a page. Only the mixes of now, made again as the moment
  changes, are named for it (the weather the app says, the dark, the day, the part of the day, the season).

A slot with too little listening (:data:`ENOUGH` songs) borrows from that part of the day on any day, then from all
the listening; with none at all the mixes are made from the library, so there is always something to play.

Beside the slot's mixes: the listener's all-time groups ("Made for you"), **On repeat** (the most played of the last
``repeat_days`` days), **Rediscover** (played often, not for ``forgotten_days`` days) and **New for you**
(never played, close to what is). Each Made for you cover shows one of the mix's artists, another from day to day
(:meth:`Mixes._faces`).

A mix is the same all day: what's picked by chance is picked by the day's date, and what's made is kept until the
part of the day, the light or the date changes (or the library or the listening grows by much: :meth:`Mixes._grown`),
not every time a song is heard. A skip isn't a listen (the app sends finished listens only); since 0.64 the app says
which songs were left before they counted, and they count against a song (:data:`SKIP_OUT`, ``_played``).

**Names** (0.54): with an AI service set up (:mod:`beats.ai`), the mixes of a kind of music are named by it, from
their description only ("Velvet Undertow"); the names are kept for the day and the mix shows its sound's name until
they come, so nothing waits on the AI. On repeat, Rediscover and New for you keep their names.

**What's in it** (0.55: a brief line under a mix, from the AI model): each mix has ``about``, a line on its sound ("Wiry guitars and restless drums") from the AI with its
name, else from its sound ("Calm ambient, mostly instrumental"). ``why`` (the artists it's like) stays for the mix's
own page.

**Kept** (0.55: a mix played from Home should still play days later, from the recent plays): every mix
given out is kept, its songs and its words, for :data:`KEEP_DAYS` days (set on the page, 1 to :data:`KEEP_MOST`), by
its ``key``, which no other mix has: the day, and for the mixes of now the part of the week too.

**Ahead** (0.54): :meth:`Mixes.ahead` makes the next part of the day's mixes (and names them) a few minutes before it
starts, for every listener the app has asked for, so the app finds them made.

Plain Python and numpy, on :mod:`beats.sound`'s matrix and :mod:`beats.listens`' books.
"""

import datetime
import hashlib
import json
import math
import os
import random
import sqlite3
import threading
import time
import urllib.parse

import numpy as np

from . import cover
from . import mix_settings

from . import genres as genres_module
from . import log
from .listens import AT, SONG, zone
from .sound import unit

_log = log.get("mixes")

# part of the day: (key, as it's said, first hour, hour it ends before)
PARTS = (("early", "early morning", 5, 9), ("morning", "morning", 9, 12), ("afternoon", "afternoon", 12, 17),
         ("evening", "evening", 17, 22), ("night", "night", 22, 5))
DAYS = ("weekdays", "weekend")
SEASON_DAYS = 30  # a listen within this many days of today's date in an earlier year…
SEASON_WEIGHT = 0.35  # …counts this much more, however old
ENOUGH = 25  # songs a slot needs to stand on its own
A_FEW = 8  # the fewest songs anything is made from, and the fewest a mix has
SKIP_OUT = 0.5  # skipped this much (one skip, until it has faded by half): the song isn't brought as a new find
SIZE = 40  # songs in a mix
FAMILIAR = 0.4  # the share of a mix that's the listener's own songs of that group
PER_ARTIST = 2
# The covers drawn ahead for the mixes of now (0.90), each its size, whether the name is on it (1.4) and its colour: for the
# page, for the Siansa app (the pictures alone, 1.4.3) and for the app as it was before that.
COVERS_AHEAD = ((300, True, ""), (300, False, ""), (640, True, ""), (640, False, ""), (300, False, "none"), (640, False, "none"))
COVERS_LOOKED = ((300, False, ""),)  # of another time's mixes, made for the page's look (0.101): the one size it shows
# How much the hour and the daylight move a group up or down, by what the mixes are made from: the less Siansa Beats
# knows of the slot, the more they count.
LEAN = {"slot": 0.15, "part": 0.35, "all": 0.6, "library": 0.8}
# The energy that suits each part of the day when nothing else says, from 0 (the library's calmest) to 1.
SUITS = {"early": 0.3, "morning": 0.5, "afternoon": 0.6, "evening": 0.5, "night": 0.25}
DARK_SUITS = -0.12  # in the dark, a little calmer still
# A group's name: its energy (rows: low, middle, high) and its valence (columns: dark, middle, bright).
NAMES = (("Hushed", "Calm", "Gentle"), ("Moody", "Easy", "Warm"), ("Driving", "Lively", "Upbeat"))
# More words for each, so a page doesn't say "Hushed" four times (0.61: names were too much alike): a mix takes the first its page hasn't used yet.
MORE_NAMES = (
    (("Hushed", "Shadowed", "Smoky", "Brooding"), ("Calm", "Soft", "Unhurried", "Still"), ("Gentle", "Tender", "Airy", "Glowing")),
    (("Moody", "Restless", "Dusky", "Low-lit"), ("Easy", "Steady", "Laid-back", "Rolling"), ("Warm", "Breezy", "Golden", "Bright")),
    (("Driving", "Heavy", "Relentless", "Fierce"), ("Lively", "Punchy", "Charged", "Kinetic"), ("Upbeat", "Euphoric", "Bouncy", "Sparkling")),
)
# What it's like right now, for the names of the mixes of now (0.61: the weather, the place and the season count):
# those are made again when the part of the day, the light or the weather changes, so a name
# can say it. The mixes made for all day never do.
WEATHER = {"rain": "Rainy", "snow": "Snowy", "storm": "Stormy", "fog": "Foggy", "cloudy": "Grey-sky", "clear": "Clear-sky",
           "hot": "Heatwave", "cold": "Frosty"}
# What the listener is doing and the light they're in, as the app reads them (1.7: its Movement and Light, each only
# when switched on): how much livelier (or calmer) the mixes of now lean than the hour alone would have them, on the
# scale of :data:`SUITS`. A run wants the liveliest of what's played now first; a dark room the calmest.
MOVING = {"still": 0.0, "walking": 0.1, "running": 0.3}
ROOM = {"dark": -0.08, "dim": 0.0, "bright": 0.04}
# Which songs a mix of now takes, by the moment (1.7): where the sky, the daylight and the room put the mood wanted
# (0 the library's darkest … 1 its brightest; 0.5 says nothing), and how far from the moment's energy or mood a song
# may be before it's left out: of a kind of music played now, a sunny morning leaves the darkest out, a run the slowest.
SKY = {"clear": 0.12, "hot": 0.08, "cloudy": -0.04, "rain": -0.08, "fog": -0.08, "storm": -0.1}
BRIGHT_PARTS = ("early", "morning")  # with the sun up, these want it brighter still
SUN_UP = 0.08
ROOM_MOOD = {"dark": -0.06, "bright": 0.04}
FAR = 0.4
# A mix picked for a sound in words (1.8, :meth:`Mixes.pick`): how many times its size of the songs nearest the words
# it picks from, and what its "why" says the moment leaned it to.
PICK_FROM = 8
MOVING_PICK = {"walking": "a little livelier for a walk", "running": "livelier for a run"}
ROOM_PICK = {"dark": "calmer for a dark room", "bright": "a little brighter for a bright room"}
WEATHER_PICK = {"clear": "brighter for a clear sky", "hot": "brighter for the heat", "cloudy": "a little darker for a grey sky",
                "rain": "darker for the rain", "fog": "darker for the fog", "storm": "darker for the storm"}
# Today's mix (1.8, :meth:`Mixes.today`): made of this many of the kinds of music that suit the moment best, in turns.
TODAY_KINDS = 3
TODAY_ROUNDS = 4  # how often it goes round them, at most, to fill the mix
MOVING_TITLE = {"walking": "walk", "running": "run"}  # the end of its title: "Sunday morning run"
MOVING_WORDS = {"walking": "Walking", "running": "Running"}  # for a name of a mix of now; sitting still names none
MOMENT_LASTS = 30 * 60  # seconds what the app said of them holds: after that nobody is taken to be running still
SEASONS = ("Winter", "Spring", "Summer", "Autumn")  # by month, December to February first; turned round in the south
MOMENTS = {"early": "Early", "morning": "Morning", "afternoon": "Afternoon", "evening": "Evening", "night": "Late-night"}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
LOW, HIGH = 0.42, 0.58  # where low ends and high starts, as a share of the library
NAMED_FOR = 0.6  # a name says a genre only when this much of the mix is in it
AI_WAIT = 12  # seconds the app's ask waits for the AI's names of new mixes before it gets their own
NAMES_REMEMBERED = 14  # days of the AI's names it's told not to give again
# A mix the AI gave no name that could be used (or none at all: it failed) is asked for again after this many seconds,
# twice as long after each such try, up to the most (#308: nothing kept that it had been asked, so every look at the
# mixes and every minute's round asked again, and a model run at home was never left to rest).
NAME_AGAIN, NAME_AGAIN_MOST = 10 * 60, 6 * 3600
PIN = "mix_pin:"  # + the listener: {"at"}, the moment their mixes are made for while they choose how often (0.86)
BREAK_HOURS = 2  # no listen for this long is a break: coming back after one is when new mixes may come
AHEAD_MINUTES = 10  # the next part of the day's mixes are made this long before it starts
KEEP_DAYS = 7  # how long a mix given out is kept, unless the page says otherwise (setting "mixes_keep_days")
KEEP_MOST = 90
KEEP_SETTING = "mixes_keep_days"
RESTED = 5  # days an artist shown on a Made for you cover makes way for the mix's others
# The fixed mixes' lines.
ABOUT = {"repeat": "Your most played, lately", "rediscover": "Old favourites, back again", "new": "Fresh finds near your taste",
         "sound": "The sound of what you play most",
         "deep": "Unplayed songs from albums you love", "forgotten": "Artists you used to play a lot"}
# Your sound's other mixes (0.65: Deep cuts, Forgotten artists).
SOUND_OF = 150  # Your sound's middle is that of this many songs, the most listened to
LOVED_TRACKS = 3  # an album is loved with this many of its songs played…
LOVED_PLAYS = 6  # …this many times in all
DEEP_PER_ALBUM = 3  # unplayed songs from one album, at most
ARTIST_PLAYS = 10  # an artist forgotten had at least this many listens…
FORGOTTEN_ARTISTS = 8  # …and this many of them come back in one mix
PER_FORGOTTEN = 4  # songs of each: their most played, and one they never played
SCHEMA = """
CREATE TABLE IF NOT EXISTS kept_mixes (
    user TEXT, key TEXT, name TEXT, about TEXT, why TEXT, songs TEXT, made REAL, PRIMARY KEY (user, key)
);
CREATE INDEX IF NOT EXISTS kept_mixes_by_made ON kept_mixes (made);
-- The AI's name and cover design for a mix (0.90): kept, so a restart asks for none of them again.
CREATE TABLE IF NOT EXISTS mix_names (
    user TEXT, day INTEGER, mix_id TEXT, signature TEXT, name TEXT, design TEXT, PRIMARY KEY (user, day, mix_id, signature)
);
"""
KEPT = 64  # answers kept
SAME = 0.5  # two groups are one when their centres are nearer than this share of their songs' own distance to them
REACH = 1.3  # a mix reaches this far past where most of its group's songs are (REACH_OF of them), and no further
REACH_OF = 0.9
GROUP = 12  # songs per group, at least, when deciding how many groups to look for
KIND = 40  # songs played, for each mix of its own kept apart when two sound alike (0.60.6)


def part_of(hour):
    """The part of the day ``hour`` is in: its key."""
    for key, _, first, end in PARTS:
        if first <= hour < end or (first > end and (hour >= first or hour < end)):
            return key
    return "night"


def moment_words(part, weekday, month, light=None, weather=None, south=False, movement=None):
    """Words for what it's like now, the likeliest first, for the names of the mixes of now (0.61): a walk or a run
    (1.7, when the app says), the weather (when the app says), the dark, a Friday or the weekend's day, the part of
    the day, then the season."""
    words = []
    if movement in MOVING_WORDS:
        words.append(MOVING_WORDS[movement])
    if weather in WEATHER:
        words.append(WEATHER[weather])
    if light == "dark" and part in ("early", "morning", "afternoon"):
        words.append("Dark-morning" if part != "afternoon" else "Dark-afternoon")
    elif light == "dark" and part == "evening":
        words.append("After-dark")
    if weekday >= 4:
        words.append(WEEKDAYS[weekday] + ("-night" if part in ("evening", "night") else ""))
    words.append(MOMENTS.get(part, "Now"))
    season = (month % 12) // 3
    words.append(SEASONS[(season + 2) % 4 if south else season])
    return words


def today_title(part, hour, weekday, light=None, weather=None, movement=None, sound=None):
    """Today's mix's title (1.8), from the moment it's made for: "Rainy Sunday evening", "Dark Monday morning", "Friday
    afternoon run". After midnight it's still the night of the day before. ``sound`` is a word for how the mix sounds, in
    place of the weather's or the light's: another pick for the same moment (1.8.2), "Smoky Sunday evening"."""
    day = WEEKDAYS[(weekday - 1) % 7 if part == "night" and hour < 12 else weekday]
    first = sound or WEATHER.get(weather) or ("Dark" if light == "dark" and part in ("early", "morning", "afternoon") else None)
    when = {"early": "early morning"}.get(part, part)
    return " ".join(word for word in (first, day, when, MOVING_TITLE.get(movement)) if word)


def one_row(shelves, chosen):
    """``shelves`` as the listener chose to have them on Home (0.62): as they are, or all their mixes in one row in
    For now's place (its key, so the app shows it there and its other two rows stay away), no more than they asked
    for. The mixes are the same ones either way: their ids, names and keys don't change."""
    if not chosen.get("together") or not shelves:
        return shelves
    mixes = [m for shelf in shelves for m in shelf["mixes"]][:chosen["together_count"]]
    first = next((s for s in shelves if s["key"] == "now"), shelves[0])
    return [dict(first, key="now", title="Your mixes", mixes=mixes)] if mixes else []


def days_of(weekday):
    """"weekdays" or "weekend" for a day of the week (0 Monday … 6 Sunday)."""
    return DAYS[1] if weekday >= 5 else DAYS[0]


def said(part):
    return next(name for key, name, _, _ in PARTS if key == part)


def hours(part):
    """"05:00–09:00"."""
    first, end = next((f, e) for key, _, f, e in PARTS if key == part)
    return f"{first:02d}:00–{end:02d}:00"


# ---- the sun ----

_places = None


def place(tz_name):
    """``(latitude, longitude)`` of the city a time zone is named after ("Europe/Helsinki": 60.17, 24.97), from the
    zone tables that come with the zones; None when they don't say."""
    global _places
    if _places is None:
        found = {}
        for text in _zone_tables():
            for line in text.splitlines():
                cells = line.split("\t")
                if line.startswith("#") or len(cells) < 3:
                    continue
                spot = _coordinates(cells[1])
                if spot:
                    found.setdefault(cells[2], spot)
        _places = found
    return _places.get(tz_name or "")


def _zone_tables():
    for name in ("zone1970.tab", "zone.tab"):
        try:
            from importlib import resources

            yield resources.files("tzdata").joinpath("zoneinfo", name).read_text(encoding="utf-8")
            continue
        except Exception:  # noqa: S110 - no tzdata package here: the system's zones
            pass
        try:
            with open(os.path.join("/usr/share/zoneinfo", name), encoding="utf-8") as file:
                yield file.read()
        except OSError:
            pass


def _coordinates(text):
    """``+6010+02458`` (degrees and minutes, ISO 6709) as ``(60.17, 24.97)``."""
    cut = max(text.rfind("+"), text.rfind("-"))
    if cut <= 0:
        return None

    def degrees(part, whole):
        sign = -1.0 if part[0] == "-" else 1.0
        digits = part[1:]
        if not digits.isdigit() or len(digits) < whole + 2:
            return None
        value = int(digits[:whole]) + int(digits[whole:whole + 2]) / 60.0
        if len(digits) >= whole + 4:
            value += int(digits[whole + 2:whole + 4]) / 3600.0
        return sign * value

    lat, lon = degrees(text[:cut], 2), degrees(text[cut:], 3)
    return (round(lat, 2), round(lon, 2)) if lat is not None and lon is not None else None


def elevation(lat, lon, at):
    """How high the sun stands at ``(lat, lon)`` at ``at`` (seconds since 1970), in degrees over the horizon: the
    almanac's short formula, right to a fraction of a degree."""
    d = (at - 946728000) / 86400.0  # days since 1 January 2000, noon UTC
    g = math.radians((357.528 + 0.9856003 * d) % 360)
    lam = math.radians((280.460 + 0.9856474 * d) % 360 + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    eps = math.radians(23.439 - 0.0000004 * d)
    ascension = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    declination = math.asin(math.sin(eps) * math.sin(lam))
    sidereal = math.radians(((18.697374558 + 24.06570982441908 * d) % 24) * 15 + lon)
    hour_angle = sidereal - ascension
    phi = math.radians(lat)
    return math.degrees(math.asin(math.sin(phi) * math.sin(declination) + math.cos(phi) * math.cos(declination) * math.cos(hour_angle)))


RISEN = -0.833  # the sun's upper edge at the horizon, through the air
DUSK = -6.0  # civil twilight: under this it's dark


def daylight(lat, lon, at, tz_name=None):
    """What it's like outside at ``at``: ``{"light": "dark", "twilight" or "light", "elevation", "sunrise", "sunset"
    ("08:21" on the clock of ``tz_name``; None on a day the sun doesn't rise or doesn't set), "said"}``."""
    tz = zone(tz_name)
    now = datetime.datetime.fromtimestamp(at, tz)
    start = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    high = elevation(lat, lon, at)
    rise = sets = None
    before = elevation(lat, lon, start) > RISEN
    for minute in range(5, 24 * 60 + 5, 5):
        up = elevation(lat, lon, start + minute * 60) > RISEN
        if up != before:
            clock = datetime.datetime.fromtimestamp(start + minute * 60 - 150, tz).strftime("%H:%M")
            if up and rise is None:
                rise = clock
            elif not up and sets is None:
                sets = clock
        before = up
    light = "light" if high > RISEN else "twilight" if high > DUSK else "dark"
    clock = now.strftime("%H:%M")
    if light == "light":
        text = f"Light outside until {sets}" if sets else "Light outside all day"
    elif rise is None and sets is None:
        text = "The sun doesn't rise today"
    elif rise and clock < rise:
        text = ("Getting light" if light == "twilight" else "Dark outside") + f": the sun rises at {rise}"
    else:
        text = ("Getting dark" if light == "twilight" else "Dark outside") + (f": the sun set at {sets}" if sets else "")
    return {"light": light, "elevation": round(high, 1), "sunrise": rise, "sunset": sets, "said": text}


# ---- groups of songs that sound alike ----

def two_halves(vectors, weights):
    """``vectors`` in two halves of the same size, the rows of each: split along the line between the heaviest song and
    the one least like it, so each half holds the songs nearer one end. For a group that can't be told apart any other
    way (0.67.2): the same song many times, or one song apart from all the rest."""
    first = int(np.argmax(weights))
    other = int(np.argmin(vectors @ vectors[first]))
    order = np.argsort(-(vectors @ (vectors[first] - vectors[other])), kind="stable")
    half = len(order) // 2
    return [np.sort(order[:half]), np.sort(order[half:])]


def groups(vectors, weights, k, rounds=12, least=1, halve=True):
    """``vectors`` (rows of length one) in at most ``k`` groups that sound alike, the songs with more ``weights``
    pulling harder: ``[rows of each group]``, the heaviest group first. The same every time: it starts from the
    heaviest song and then, each time, the song least like any start so far. Groups that sound alike are joined, but
    never to fewer than ``least`` (0.60.6: the listener asked for that many mixes); ``halve`` is off when a group is
    being halved for that, so it can't ask for its own halves."""
    n = len(vectors)
    k = max(1, min(k, n))
    starts = [int(np.argmax(weights))]
    while len(starts) < k:
        nearest = (vectors @ vectors[starts].T).max(axis=1)
        nearest[starts] = np.inf
        starts.append(int(np.argmin(nearest)))
    centres = vectors[starts].copy()
    belongs = np.zeros(n, int)
    for _ in range(rounds):
        now = np.argmax(vectors @ centres.T, axis=1)
        if _ and np.array_equal(now, belongs):
            break
        belongs = now
        for g in range(k):
            own = belongs == g
            if own.any():
                centres[g] = unit((vectors[own] * weights[own, None]).sum(axis=0))[0]
    # A group of a song or two is no mix: its songs join the group they're most like.
    sizes = np.bincount(belongs, minlength=k)
    big = [g for g in range(k) if sizes[g] >= min(4, max(1, n // k))] or [int(np.argmax(sizes))]
    if len(big) < k:
        belongs = np.array(big)[np.argmax(vectors @ centres[big].T, axis=1)]
    out = [np.flatnonzero(belongs == g) for g in big]
    # Two halves of one kind of music are one group: their centres are nearer each other than their own songs are
    # to them (SAME of that). The nearest two first, until none are.
    while len(out) > max(1, least):
        middles = [unit((vectors[rows] * weights[rows, None]).sum(axis=0))[0] for rows in out]
        spread = [float((1.0 - vectors[rows] @ middle).mean()) for rows, middle in zip(out, middles)]
        apart, a, b = min((1.0 - float(middles[a] @ middles[b]), a, b) for a in range(len(out)) for b in range(a + 1, len(out)))
        if apart >= SAME * max(1e-6, (spread[a] + spread[b]) / 2):
            break
        out[a] = np.sort(np.concatenate([out[a], out[b]]))
        del out[b]
    # Still fewer than asked for (a group too small to be a mix joined another): the biggest is halved, while it has
    # songs enough for two.
    # Not when this is itself the halving (``halve``): a half too small to be a mix joins the other, leaving the one
    # group that was to be halved, which then asked for its own halves without end (0.67.2, 30 Nov: a
    # RecursionError). Such a group is cut in two down its middle instead.
    while halve and len(out) < least:
        biggest = max(range(len(out)), key=lambda g: len(out[g]))
        rows = out[biggest]
        if len(rows) < 8:
            break
        halves = groups(vectors[rows], weights[rows], 2, least=2, halve=False)
        if len(halves) < 2:
            halves = two_halves(vectors[rows], weights[rows])
        out[biggest:biggest + 1] = [rows[h] for h in halves]
    return sorted(out, key=lambda rows: -float(weights[rows].sum()))


# ---- the mixes ----

class Mixes:
    def __init__(self, store, sound, listens, traits=None, arousal=None, now=time.time, ai=None, background=True):
        self.store, self.sound, self.listens, self.traits, self.arousal, self.now = store, sound, listens, traits, arousal, now
        self.ai, self.background = ai, background
        self._lock = threading.Lock()
        self._kept = {}  # what was asked -> its answer, while nothing it's made from changed
        self._names = {}  # (listener, day, mix id, its songs) -> the AI's name for it
        self._weather = {}  # listener -> the last weather word the app said (0.61.3)
        self._today_word = {}  # listener -> the sound word in the title of their last other pick of Today's mix (1.8.2)
        self._moment = {}  # listener -> (movement, room, when the app said them) (1.7)
        # Made again by hand (0.60.4: a button to make the mixes again after changing how they're made):
        # listener -> (the day, how many times), so the same day's mixes are picked anew; a new day starts afresh.
        self._again = {}
        self._fronts = {}  # (listener, server) -> {day: {times made again: the artists in front on the Made for you covers}}
        self._naming = set()  # what's being named now
        # (listener, day, mix id, its songs) -> (when it's asked for again, how often it was, which AI was asked): the
        # AI gave it no name that could be used (#308)
        self._unnamed = {}
        self._drawing = {}  # (listener, the mixes, the sizes) -> the covers last drawn ahead for them
        self._draw_lock = threading.Lock()  # one cover drawn at a time: twelve at once were each slower
        self._last_art = None  # (a mix's songs, a style) -> its pictures, for the same mix's next size
        self._by = None  # (the songs they're of, the library's albums, its artists): see _albums
        self.cover_dir = None  # where drawn covers are kept (the data folder's mix-covers; in memory alone without)
        self._remembered = False  # whether the AI's kept names were read
        self.asked = {}  # listener -> (tz, lat, lon, server, size): how the app last asked, to make theirs ahead
        # listener -> (tz, lat, lon, server, size): how the page last looked at another time of day (0.101), to have
        # every other time's mixes made before it looks again
        self.looked = {}
        self._looks_made = {}  # (listener, how it was asked) -> what every other time's set was last made for, whole
        self._kept_dropped = 0  # how many times the kept sets were all dropped (too many of them)
        self._drawn = {}  # (a cover's version, size, its art) -> its JPEG, drawn once
        self.art = None  # beats.art.Art, set by the service: a mix's covers are made from its own pictures (0.87)
        with store._write():
            store.db.executescript(SCHEMA)
            if "cover" not in {r[1] for r in store.db.execute("PRAGMA table_info(kept_mixes)")}:
                store.db.execute("ALTER TABLE kept_mixes ADD COLUMN cover TEXT")  # 0.85: the design of a mix's cover
        self._scale = None  # (the store's energy_changes it was read at, energies sorted, valences sorted, {song: (energy, valence)})

    def listeners(self):
        """Who mixes can be made for: the listeners, most listens first."""
        return [u["user"] for u in self.listens.users() if u["listens"]]

    def make(self, user, tz=None, at=None, server=None, lat=None, lon=None, part=None, days=None, size=SIZE, weather=None,
             movement=None, room=None):
        """The mixes for ``user`` at ``at`` (now) on the clock of ``tz``: ``{"user", "at", "tz", "part", "days",
        "said", "hours", "basis", "based", "listens", "songs", "daylight", "shelves": [{"key", "title", "note",
        "mixes": [{"id", "name", "why", "tags", "artists", "energy", "mood", "own", "songs": [{"id", "title",
        "artist", "album", "own"}]}]}]}``. ``part`` and ``days`` ask for another slot than ``at``'s (the page's look
        at another time); ``lat`` and ``lon`` say where the listener is, instead of the time zone's city. ``movement``
        (:data:`MOVING`) and ``room`` (:data:`ROOM`) say what the listener is doing and the light they're in, as the
        app reads them: the mixes of now lean by them (1.7)."""
        user = self.listens.who(user)
        self.say_moment(user, movement, room)
        at = int(at if at is not None else self.now())
        # The moment they're made for: now, or an earlier one while the listener's mixes aren't due to change (0.86).
        made_for = self._when(user, at) if part is None and days is None else at
        if part in SUITS:  # a look at another time: remembered, so the other times are made ahead the same way
            with self._lock:
                if len(self.looked) > 50:
                    self.looked.clear()
                self.looked[user] = (tz, lat, lon, server, size)
        # A look at another time than now (the page's) never waits for the AI's names (0.89.1: going
        # through the times of day took six to nine seconds each): the answer says they're on their way.
        kept, light = self._made(user, tz, made_for, server, lat, lon, part, days, size, weather, wait_names=part not in SUITS)
        answer = self._answer(user, at, made_for, tz, kept)
        if part is None and days is None:  # the mixes of now: their covers drawn before they're asked for
            self.covers_ahead(user, answer)
        return answer

    def say_moment(self, user, movement=None, room=None):
        """What the app says ``user`` is doing (``movement``) and the light they're in (``room``), kept for
        :data:`MOMENT_LASTS`: whoever asks for their mixes meanwhile, the page too, gets the set that leans by it, as
        with the weather's word (0.61.3). An ask that says neither leaves what was said standing until it's old."""
        movement, room = movement if movement in MOVING else None, room if room in ROOM else None
        if movement is None and room is None:
            return
        with self._lock:
            if len(self._moment) > 50:
                self._moment.clear()
            self._moment[user] = (movement, room, self.now())

    def _moment_of(self, user):
        """``(movement, room)`` as the app last said them for ``user``, each None when it didn't or it's too long ago."""
        with self._lock:
            movement, room, said_at = self._moment.get(user, (None, None, 0))
        return (movement, room) if self.now() - said_at < MOMENT_LASTS else (None, None)

    def _answer(self, user, at, made_for, tz, kept):
        """What's said of the mixes ``kept``: named, kept playable, each with where its cover is."""
        # Whether the AI is still naming this day's mixes, asked before their names are put in: its names are kept
        # before it's done, so done now means they're in. Asked after, a naming that ended in between said done
        # without its names (the mixes test that failed on slow runners).
        with self._lock:
            naming = any(token[0] == user and token[1] == kept["day"] for token in self._naming)
        answer = {"user": user, "at": at, "made_for": made_for, "tz": tz, "keep_days": self.keep_days(), **self._named(user, kept)}
        if not self.settings(user)["ai_names"]:  # names from the sound only, as the listener chose
            answer["shelves"] = [dict(sh, mixes=[dict(m, name=m["sound_name"], about=m["sound_about"], named="sound", cover_named=bool(cover.said(m["sound_name"]))) for m in sh["mixes"]])
                                 for sh in answer["shelves"]]
        for sh in answer["shelves"]:
            for m in sh["mixes"]:
                m.pop("sound_name", None)
                m.pop("sound_about", None)
                m.pop("moment", None)
        self._keep(user, answer)
        for sh in answer["shelves"]:
            for m in sh["mixes"]:  # the design stays here: the answer says where the picture is
                design = m.pop("design")
                m["cover"] = "api/mixes/cover/" + urllib.parse.quote(m["key"], safe="") + "?" + urllib.parse.urlencode(
                    {"user": user or "", "v": cover.version(design, m["name"])})
        answer["naming"] = naming  # still naming: asked again shortly, they have its names
        return answer

    def _art_of(self, song_ids, look):
        """A mix's own pictures, from the music server through :mod:`beats.art` (kept in the data folder once
        fetched), as many different ones as ``look`` is drawn from (:data:`beats.cover.NEEDS`): ``{"covers": [...],
        "artists": [...]}``, or None without any, or without Pillow. ``song_ids``: the songs to ask by, in order."""
        if self.art is None or not song_ids:
            return None
        want = dict(zip(("cover", "artist"), cover.NEEDS[look]))
        got, seen = {"cover": [], "artist": []}, set()
        try:
            for song_id in song_ids:
                if all(len(got[kind]) >= want[kind] for kind in got):
                    break
                for kind in ("cover", "artist"):  # the cover first: a server gives it again where it has no artist's picture
                    if kind == "artist" and len(got[kind]) >= want[kind]:
                        continue
                    found = self.art.get(kind, song_id, 640)
                    mark = hashlib.sha256(found[0]).hexdigest() if found else None
                    if not mark or mark in seen:
                        continue
                    seen.add(mark)
                    picture = cover.load(found[0]) if len(got[kind]) < want[kind] else None
                    if picture is not None:
                        got[kind].append(picture)
        except Exception:  # noqa: BLE001 - the server's away: the cover without its pictures
            _log.exception("A mix's pictures couldn't be had for its cover")
        return {"covers": got["cover"], "artists": got["artist"]} if got["cover"] or got["artist"] else None

    def _when(self, user, at, asked=True):
        """The moment ``user``'s mixes are made for when they're asked for at ``at``. ``at`` itself unless the listener
        chose how often new ones come (0.86): then the moment of the set they have, until a new one is due.

        - ``renew_hours``: a set stays at least that many hours.
        - ``renew_listening``: and a new one comes only when they're back after a break, no listen for
          :data:`BREAK_HOURS` hours, and they've listened to something since the set they have was made. So a set
          never changes in the middle of listening, and none is made while they're away.

        ``asked`` false is the making ahead, which never starts a new set: None when there's no set to keep ready."""
        chosen = self.settings(user)
        hours, listening = chosen["renew_hours"], chosen["renew_listening"]
        if not hours and not listening:
            return at
        pin = self.store.setting(PIN + (user or ""))
        held = pin["at"] if isinstance(pin, dict) and isinstance(pin.get("at"), (int, float)) and pin["at"] <= at else None
        if held is not None:
            due = at - held >= hours * 3600
            if due and listening:
                last = self.store._rows("SELECT MAX(at) AS last FROM listens WHERE user=?", (user,))[0]["last"]
                due = last is not None and last >= held and at - last >= BREAK_HOURS * 3600
            if not due or not asked:
                return int(held)
        elif not asked:
            return None
        self.store.set_setting(PIN + (user or ""), {"at": int(at)})
        _log.info("New mixes for %s from now (%s)", user or "nobody",
                  " and ".join(filter(None, [f"at most every {hours} h" if hours else "", "back after a break" if listening else ""])))
        return at

    def cover(self, user, key, size=300, named=True, colours="", tiny=False):
        """The cover of ``user``'s kept mix ``key`` as JPEG bytes, ``size`` a side (one of :data:`beats.cover.SIZES`);
        None when no such mix is kept, or without Pillow. Drawn once for each look and size. Without its name on
        it when not ``named`` (0.86.1), for where the name stands beside it; ``colours`` as :func:`beats.cover.colour`
        reads them (1.4), "none" for the pictures alone (1.4.3); ``tiny`` for one shown small (1.4)."""
        found = self.kept(user, key)
        if not found:
            return None
        design = found[0].get("cover") or {}
        if design.get("look") not in cover.LOOKS:  # kept before 1.4, with a style of its own
            design = {"look": cover.look_of(None, key), "songs": found[0]["songs"][:cover.SONGS]}
        size = min(cover.SIZES, key=lambda s: abs(s - int(size)))
        name = found[0]["name"] if named else None
        colours = cover.colour(colours)
        # Drawn once for a mix, its look and its size (0.89.1), and kept in the data folder (0.90: covers
        # flashed as they were drawn again and again): a restart draws none again, and a
        # cover asked for again is a file read. Other pictures on the music server show in the next mixes.
        token = (user, key, cover.version(design, name), size, colours, tiny)
        with self._lock:
            drawn = self._drawn.get(token)
        if drawn is not None:
            return drawn
        # In colours of its own it's kept in memory alone: there are as many of those as a client asks for, and the folder
        # is on the same disk as the database.
        path = self.cover_dir and colours in ("", "glow", "none") and os.path.join(self.cover_dir, hashlib.sha256(repr(token).encode()).hexdigest()[:32] + ".jpg")
        # One that's there already is read, never waited for behind the ones being drawn (1.9.1).
        drawn = self._cover_file(path)
        if drawn:
            return self._hold(token, drawn)
        with self._draw_lock:
            with self._lock:
                drawn = self._drawn.get(token)  # drawn while this ask waited
            if drawn is None:
                drawn = self._cover_file(path)
            if drawn is None:
                drawn = cover.draw(design, name, size, art=self._art_once(design["songs"], design["look"]), colours=colours, tiny=tiny)
                if drawn and path:
                    try:
                        os.makedirs(self.cover_dir, exist_ok=True)
                        with open(path + ".part", "wb") as out:
                            out.write(drawn)
                        os.replace(path + ".part", path)
                    except OSError:
                        _log.warning("A mix's cover couldn't be kept in %s", self.cover_dir)
            return self._hold(token, drawn)

    def _hold(self, token, drawn):
        """Keeps a cover in memory, and gives it back."""
        with self._lock:
            if len(self._drawn) > 600:
                self._drawn.clear()
            self._drawn[token] = drawn
        return drawn

    @staticmethod
    def _cover_file(path):
        """The cover kept at ``path``, or None when there's none."""
        if not path or not os.path.exists(path):
            return None
        try:
            with open(path, "rb") as kept:
                return kept.read() or None
        except OSError:
            return None

    def _art_once(self, songs, look):
        """A mix's pictures for its cover, the last mix's kept: its other sizes are drawn from the same."""
        mark = (tuple(songs), look)
        if self._last_art is None or self._last_art[0] != mark:
            self._last_art = (mark, self._art_of(songs, look))
        return self._last_art[1]

    def covers_ahead(self, user, answer, sizes=COVERS_AHEAD):
        """Draws the covers of ``answer``'s mixes in the background (0.90), in
        the sizes the page and the Siansa app ask for (``sizes``: each with its name on it or not, and its colour), so they're
        there before anyone looks. Not while the AI is still naming them: a cover drawn then would be drawn again. Mixes made
        again under the same keys (another light, other songs) have theirs drawn too (1.12.1): each cover's address says
        which it is."""
        keys = tuple(m["key"] for shelf in answer["shelves"] for m in shelf["mixes"])
        covers = tuple(m["cover"] for shelf in answer["shelves"] for m in shelf["mixes"])
        token = (user, keys, sizes)
        with self._lock:
            if answer.get("naming") or not keys or not self.cover_dir or self._drawing.get(token) == covers:
                return None
            if len(self._drawing) > 200:
                self._drawing.clear()
            self._drawing[token] = covers

        def work():
            started, drawn = time.monotonic(), 0
            try:
                for key in keys:
                    for size, named, colours in sizes:
                        before = len(self._drawn)
                        self.cover(user, key, size, named, colours)
                        drawn += len(self._drawn) > before
                if drawn:
                    _log.info("Covers ready for %d mixes of %s (%d drawn or read in %.1fs)", len(keys), user or "nobody", drawn, time.monotonic() - started)
            except Exception:  # noqa: BLE001 - drawn when asked for, then
                _log.exception("The mixes' covers weren't drawn ahead")
                with self._lock:
                    if self._drawing.get(token) is covers:  # not what another set's drawing left there meanwhile
                        del self._drawing[token]
        if self.background:
            thread = threading.Thread(target=work, name="mix-covers", daemon=True)
            thread.start()
            return thread
        work()

    def tidy_covers(self):
        """Lets go of covers kept longer than the mixes are."""
        if not self.cover_dir or not os.path.isdir(self.cover_dir):
            return 0
        gone, oldest = 0, time.time() - (self.keep_days() + 1) * 86400
        for name in os.listdir(self.cover_dir):
            path = os.path.join(self.cover_dir, name)
            try:
                if os.path.getmtime(path) < oldest:
                    os.remove(path)
                    gone += 1
            except OSError:
                pass
        return gone

    def _made(self, user, tz, at, server, lat, lon, part, days, size, weather=None, wait_names=True):
        """The mixes of that slot, made or kept; and the light they were made for."""
        local = self.listens._local(tz)
        year, month, day, hour, weekday, ordinal = local(at)
        slot_part = part if part in SUITS else part_of(hour)
        slot_days = days if days in DAYS else days_of(weekday)
        if part in SUITS and part != part_of(hour):  # another time of today: an hour inside it, for the sun
            first = next(f for key, _, f, _ in PARTS if key == part)
            at += ((first + 1 - hour) % 24) * 3600 if first > hour else -((hour - first - 1) % 24) * 3600
        spot = (float(lat), float(lon)) if lat is not None and lon is not None else place(tz)
        chosen = self.settings(user)
        sun = daylight(spot[0], spot[1], at, tz) if spot else None
        # The listener's own size, from the page or the app's settings; the app's ask only when they set none.
        size = max(A_FEW, min(100, int(chosen["size"] if chosen["size"] != mix_settings.SETTINGS["size"][0] else size)))
        self.sound._load()
        # The last word the app said of the weather is kept, so a set made by anyone's ask is named and filled the same
        # way (0.61.3: Siansa Beats and the app showed different mixes: the app's asks with the weather and its page's
        # without got two sets). A sky that wants another mood (1.7, :data:`SKY`) makes another set, for whoever asks.
        if weather in WEATHER:
            self._weather[user] = weather
        weather = self._weather.get(user)
        # What the listener is doing counts for the mixes of now only: a look at another time of day is of that time.
        # An ask that names the slot it is now is of now too, and gets the set an ask that names none does.
        of_now = slot_part == part_of(hour) and slot_days == days_of(weekday)
        movement, room = self._moment_of(user) if of_now else (None, None)
        key = (user, tz, server, ordinal, slot_part, slot_days, spot and (round(spot[0], 1), round(spot[1], 1)),
               sun and sun["light"], size, self._grown(user), mix_settings.signature(chosen), self._times_again(user, ordinal),
               movement, room, SKY.get(weather, 0.0))
        with self._lock:
            kept = self._kept.get(key)
        if kept is None:
            started = time.monotonic()
            with self.sound.still():  # the same songs from its first step to its last, whatever is analysed meanwhile
                kept = self._make(user, tz, at, server, slot_part, slot_days, sun, size, local, ordinal, chosen, self._times_again(user, ordinal),
                                  weather, bool(spot and spot[0] < 0), movement, room)
            with self._lock:
                if len(self._kept) > KEPT:
                    self._kept.clear()
                    self._looks_made.clear()  # the sets made ahead went with them: made again at the next round
                    self._kept_dropped += 1
                self._kept[key] = kept
            _log.info("Mixes for %s, %s on %s: %d made from %s in %.1fs", user or "nobody", said(slot_part), slot_days,
                      sum(len(s["mixes"]) for s in kept["shelves"]), kept["basis"], time.monotonic() - started)
        # Which server's songs they're of (0.91.3):
        # mixes made ahead from another server's library had the same keys, so one server's mix was kept and its
        # cover drawn under another's name.
        kept = {**kept, "server": server}
        if self.ai is not None and self.ai.ready and chosen["ai_names"]:
            # Waited for a little (0.61.2): the first answer had the mixes' own names, the AI's only the next time
            # the app asked ("Hushed Folk" was seen beside the AI's "Kinetic Luster").
            naming = self._name_soon(user, ordinal, kept)
            if naming is not None and wait_names:
                naming.join(AI_WAIT)
        return kept, sun and sun["light"]

    def _grown(self, user):
        """What the mixes are made from, roughly: the songs whose sound is known (by the thousand) and the listener's
        listens (by the 500). Made again when either moves on, not at every listen."""
        return (len(self.sound.ids) // 1000, (self.listens.count(user) // 500) if user else 0)

    # ---- names from the AI ----

    def _named(self, user, kept):
        """``kept`` with the AI's names and lines put in where it gave them: each mix has ``named`` ("ai" or "sound")
        and its ``key``."""
        self._remember()
        shelves = []
        day = datetime.date.fromordinal(kept["day"]).isoformat()
        # No two mixes the listener sees together share a name (0.60.5: mixes were often named
        # the same): the fixed ones keep theirs, an AI name already used gives way to the mix's own name from its sound,
        # and that, if it's taken too, gets a number.
        seen = {m["name"].casefold() for shelf in kept["shelves"] for m in shelf["mixes"] if not m.get("signature")}
        for shelf in kept["shelves"]:
            mixes = []
            for m in shelf["mixes"]:
                given = self._names.get((user, kept["day"], m["id"], m["signature"])) if m.get("signature") else None
                # The mixes of now are for one part of the week; the others are the same all day.
                key = f"{day}-{kept['part']}-{kept['days']}-{m['id']}" if m["id"].startswith("now-") else f"{day}-{m['id']}"
                if kept.get("server"):  # one server's songs: its own mixes, kept apart from every other server's
                    key += "@" + kept["server"]
                name, about, named = (given or {}).get("name") or m["name"], (given or {}).get("about") or m["about"], "ai" if given else "sound"
                if m.get("signature"):
                    if name.casefold() in seen and given:
                        _log.info("The AI's name %r for %s is taken: its own, %r", name, m["id"], m["name"])
                        name, about, named = m["name"], m["about"], "sound"
                    name = _unused(name, seen)
                    seen.add(name.casefold())
                mixes.append({k: v for k, v in m.items() if k != "signature"} |
                             {"sound_name": m["name"], "sound_about": m["about"], "key": key, "name": name, "about": about, "named": named,
                              # Its cover: its group's look, from its own songs' pictures (1.4).
                              "design": m.get("design") or cover.design(cover.look_of(shelf["key"], m["id"]), m["songs"]), "covered": "beats",
                              "cover_named": bool(cover.said(name))})
            shelves.append(dict(shelf, mixes=mixes))
        shelves = one_row(shelves, self.settings(user))
        return {k: v for k, v in kept.items() if k not in ("day", "server")} | {"shelves": shelves}

    # ---- the listener's choices ----

    def settings(self, user):
        """What ``user`` chose to go into their mixes (:mod:`beats.mix_settings`), every setting."""
        return mix_settings.load(self.store, self.listens.who(user))

    def again(self, user, at=None, tz=None):
        """Makes ``user``'s mixes again now, picked anew for the same day and settings: how many times today."""
        user = self.listens.who(user)
        ordinal = self.listens._local(tz)(int(at if at is not None else self.now()))[5]
        with self._lock:
            day, times = self._again.get(user, (ordinal, 0))
            times = times + 1 if day == ordinal else 1
            self._again[user] = (ordinal, times)
            # Tomorrow's, made ahead: their covers go by today's, which are others now.
            self._kept = {k: v for k, v in self._kept.items() if k[0] != user or k[3] <= ordinal}
            # Made again by hand: the AI is asked at once, whatever it left unnamed before (#308).
            self._unnamed = {k: v for k, v in self._unnamed.items() if k[0] != user}
        self.store.set_setting(PIN + (user or ""), None)  # made again by hand: a new set from now, whatever the schedule
        _log.info("Mixes for %s made again by hand (%d today)", user or "nobody", times)
        return times

    def _times_again(self, user, ordinal):
        day, times = self._again.get(user, (ordinal, 0))
        return times if day == ordinal else 0

    def set_settings(self, user, given):
        """Changes ``user``'s choices by ``given``; their mixes are made again at the next ask."""
        user = self.listens.who(user)
        chosen = mix_settings.save(self.store, user, given)
        _log.info("Mix settings for %s: %s", user or "nobody",
                  ", ".join(f"{k} {v}" for k, v in chosen.items() if v != mix_settings.defaults()[k]) or "as they come")
        return chosen

    def _left_out(self, chosen):
        """Whether a row of the sound is one the listener left out (a genre or an artist of theirs): a function,
        remembering what it found for the songs it was asked about."""
        genres = {g.lower() for g in chosen["leave_genres"]}
        artists = {a.lower() for a in chosen["leave_artists"]}
        if not genres and not artists:
            return lambda row: False
        seen = {}

        def out(row):
            found = seen.get(row)
            if found is None:
                found = (self.sound.rows[row]["artist"] or "").lower() in artists
                if not found and genres:
                    found = bool(genres & self._genres_of_row(row))
                seen[row] = found
            return found
        return out

    def _genres_of_row(self, row):
        """A song's genres, lower case: by its sound (a style and the family above it), and its tags."""
        song_id = self.sound.ids[row]
        names = set()
        for label, _ in self.store.heard_of([song_id], genres_module.HEARD_MIN, 3).get(song_id, ()):
            family, _, name = label.partition("---")
            names |= {family.lower(), (name or family).lower()}
        for g in self.store._genres_of([song_id]).get(song_id, ()):
            names.add(str(g["label"]).lower())
        return names

    # ---- kept for days ----

    def keep_days(self):
        """How many days a mix given out is kept (the page's setting)."""
        try:
            return max(1, min(KEEP_MOST, int(self.store.setting(KEEP_SETTING, KEEP_DAYS))))
        except (TypeError, ValueError):
            return KEEP_DAYS

    def set_keep_days(self, days):
        days = max(1, min(KEEP_MOST, int(days)))
        self.store.set_setting(KEEP_SETTING, days)
        self._tidy()
        return days

    def _keep(self, user, answer):
        """Keeps the mixes of ``answer`` (new ones, and ones whose name, line, songs or cover changed), and lets go of
        old ones. What's kept is read from the table each time (1.7.2): remembered here instead, a mix whose write
        failed, or that was let go of while it was still given out, counted as kept, and its cover was not found."""
        given = {m["key"]: m for shelf in answer["shelves"] for m in shelf["mixes"]}
        if not given:
            return
        there = {r["key"]: (r["name"], r["about"], r["cover"], r["songs"]) for r in self.store._rows(
            f"SELECT key, name, about, cover, songs FROM kept_mixes WHERE user=? AND made >= ? AND key IN ({','.join('?' * len(given))})",
            (user, self._kept_since(), *given))}
        rows = []
        for key, m in given.items():
            design = json.dumps(m.get("design"), separators=(",", ":")) if m.get("design") else None
            songs = json.dumps([s["id"] for s in m["songs"]])
            if there.get(key) != (m["name"], m["about"], design, songs):
                rows.append((user, key, m["name"], m["about"], m["why"], songs, self.now(), design))
        if not rows:
            return
        # The old ones go first: one still given out is kept anew, from today, not changed and then let go of.
        self._tidy()
        since = self._kept_since()
        with self.store._write():
            # A mix kept before keeps the day it was first made: it's let go of that many days after. One that's old but
            # still there (:meth:`_tidy`) is kept anew.
            self.store.db.executemany(
                "INSERT INTO kept_mixes (user, key, name, about, why, songs, made, cover) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                # Its songs too (0.91.3): a mix made again later that day has other songs, and its cover is drawn from them.
                "ON CONFLICT (user, key) DO UPDATE SET name=excluded.name, about=excluded.about, why=excluded.why, "
                "songs=excluded.songs, cover=excluded.cover, "
                "made=CASE WHEN kept_mixes.made < ? THEN excluded.made ELSE kept_mixes.made END", [(*row, since) for row in rows])

    def _kept_since(self):
        """A mix kept before this second is an old one."""
        return self.now() - self.keep_days() * 86400

    def _tidy(self):
        # Mixes made ahead are as much older than their day, and the day the clocks go back has an hour more: kept that
        # much longer, so the covers of a day go by the same days before to its last minute (:meth:`_faces_shown`).
        with self.store._write():
            self.store.db.execute("DELETE FROM kept_mixes WHERE made < ?", (self._kept_since() - AHEAD_MINUTES * 60 - 3600,))

    def kept(self, user, key=None, server=None):
        """``user``'s kept mixes, the newest first (or the one by ``key``): ``[{"key", "name", "about", "why", "made",
        "songs": [song ids here]}]``. Without a ``key``, only those made from ``server``'s songs (0.91.3: each server's
        mixes are kept apart, their keys ending in ``@server``; none without one, as with a single server)."""
        user = self.listens.who(user)
        sql, args = "SELECT key, name, about, why, songs, made, cover FROM kept_mixes WHERE user=? AND made >= ?", \
            [user, self._kept_since()]
        if key is not None:
            sql, args = sql + " AND key=?", args + [key]
        return [dict(r, songs=json.loads(r["songs"] or "[]"), made=int(r["made"]), cover=json.loads(r["cover"]) if r["cover"] else None)
                for r in self.store._rows(sql + " ORDER BY made DESC, key", args)
                if key is not None or (r["key"].partition("@")[2] or None) == (server or None)]

    def _remember(self):
        """The AI's names kept in the store, read once (0.90): a restart asks the AI for none again."""
        if self._remembered:
            return
        self._remembered = True
        try:
            rows = self.store._rows("SELECT user, day, mix_id, signature, name FROM mix_names")
        except sqlite3.OperationalError:
            return
        with self._lock:
            for r in rows:
                key = (r["user"], r["day"], r["mix_id"], r["signature"])
                if r["name"]:
                    self._names.setdefault(key, json.loads(r["name"]))

    def _asks(self):
        """Which AI is asked: its service, address and model. Another one is asked at once, whatever the last gave."""
        settings = getattr(self.ai, "settings", None)
        if not callable(settings):
            return None
        chosen = settings()
        return chosen.get("provider"), chosen.get("address"), chosen.get("model")

    def _name_soon(self, user, day, kept):
        """Has the AI name the mixes of a kind of music that have no name yet, in the background (at once without it).
        One it gave no name that could be used waits before it's asked for again (:data:`NAME_AGAIN`)."""
        self._remember()
        unnamed = [m for shelf in kept["shelves"] for m in shelf["mixes"]
                   if m.get("signature") and (user, day, m["id"], m["signature"]) not in self._names]
        if not unnamed:
            return
        asks, now = self._asks(), self.now()
        with self._lock:
            waits = {m["id"]: self._unnamed.get((user, day, m["id"], m["signature"])) for m in unnamed}
        wanted = [m for m in unnamed if not waits[m["id"]] or waits[m["id"]][0] <= now or waits[m["id"]][2] != asks]
        token = (user, day, tuple(m["signature"] for m in wanted))
        with self._lock:
            if not wanted or token in self._naming:
                return
            self._naming.add(token)

        def work():
            try:
                described = [{"id": m["id"], "genres": m["genres"][:2], "artists": m["artists"][:3], "tags": m["tags"],
                              "energy": _word(m["energy"], ("calm", "steady", "high-energy")),
                              "mood": _word(m["mood"], ("dark", "even", "bright")), "moment": m.get("moment")} for m in wanted]
                # The names its mixes have had in the last two weeks and the fixed ones, so the AI gives none of them
                # again (0.61.2: unique names).
                with self._lock:
                    given = [n["name"] for (u, d, _, _), n in self._names.items() if u == user and day - NAMES_REMEMBERED <= d <= day and n.get("name")]
                fixed = [m["name"] for shelf in kept["shelves"] for m in shelf["mixes"] if not m.get("signature")]
                try:
                    names = self.ai.name_mixes(described, taken=given + fixed)
                except Exception:  # noqa: BLE001 - whatever it failed at, the mixes keep their own names and wait like the rest
                    _log.exception("The AI's names for %d mixes for %s failed", len(wanted), user or "nobody")
                    names = {}
                again = None
                with self._lock:
                    if len(self._names) > 4000:
                        self._names.clear()
                    if len(self._unnamed) > 4000:
                        self._unnamed.clear()
                    for old in [k for k in self._unnamed if k[0] == user and k[1] < day - 1]:  # days gone by
                        del self._unnamed[old]
                    for m in wanted:
                        key = (user, day, m["id"], m["signature"])
                        if m["id"] in names:
                            self._names[key] = names[m["id"]]
                            self._unnamed.pop(key, None)
                        else:  # asked and nothing to use: not again until its wait is over
                            before = self._unnamed.get(key)
                            tries = (before[1] if before and before[2] == asks else 0) + 1
                            wait = min(NAME_AGAIN * 2 ** (tries - 1), NAME_AGAIN_MOST)
                            self._unnamed[key] = (now + wait, tries, asks)
                            again = wait if again is None else min(again, wait)  # the soonest of them, for the log
                with self._lock:
                    rows = [(user, day, m["id"], m["signature"],
                             json.dumps(self._names[k]), None)
                            for m in wanted for k in [(user, day, m["id"], m["signature"])] if k in self._names]
                if rows:
                    with self.store._write():
                        self.store.db.executemany("INSERT OR REPLACE INTO mix_names VALUES (?, ?, ?, ?, ?, ?)", rows)
                        self.store.db.execute("DELETE FROM mix_names WHERE day < ?", (day - NAMES_REMEMBERED - 1,))
                left = len(wanted) - len(names)
                if names:
                    _log.info("The AI named %d of %d mixes for %s%s", len(names), len(wanted), user or "nobody",
                              f"; the other {left} asked for again in {again // 60} minutes at the earliest" if left and again else "")
                else:  # said, so a page with only the mixes' own names can be told apart from the AI being off
                    _log.info("The AI gave no names that could be used for %d mixes for %s; they keep their own, asked for again in %d "
                              "minutes at the earliest", len(wanted), user or "nobody", (again or NAME_AGAIN) // 60)
            finally:
                with self._lock:
                    self._naming.discard(token)
        if self.background:
            thread = threading.Thread(target=work, name="mix-names", daemon=True)
            thread.start()
            return thread
        work()

    # ---- made ahead ----

    def remember(self, user, tz, lat=None, lon=None, server=None, size=SIZE, weather=None):
        """How the app asked for ``user``'s mixes (the weather it said too): theirs are made ahead the same way."""
        user = self.listens.who(user)
        with self._lock:
            if len(self.asked) > 50:
                self.asked.clear()
            self.asked[user] = (tz, lat, lon, server, size, weather)

    def ahead(self, minutes=AHEAD_MINUTES, default_tz=None, servers=(None,)):
        """Makes, for each listener the app has asked for (else the one with most listens), the mixes of now and of
        ``minutes`` from now: when the part of the day or the light is about to change, the next ones are ready (and
        named) before the app asks. How many were made fresh."""
        with self._lock:
            asked = list(self.asked.items())
        if not asked:
            first = next(iter(self.listeners()), None)
            # One for each server (0.86.2: kept by listener, only the last server's were made).
            asked = [(first, (default_tz, None, None, server, SIZE, None)) for server in servers] if first is not None else []
        made = 0
        for user, (tz, lat, lon, server, size, *rest) in asked:
            # A listener who chose how often (0.86) has the set they have kept ready, and no other made for them.
            held = self._when(self.listens.who(user), int(self.now()), asked=False)
            for at in ((self.now(), self.now() + minutes * 60) if held == int(self.now()) else (held,) if held is not None else ()):
                before = len(self._kept)
                try:
                    who = self.listens.who(user)
                    kept, _ = self._made(who, tz or default_tz, int(at), server, lat, lon, None, None, size, rest[0] if rest else None,
                                         wait_names=False)
                    # Their covers too (0.90), once the AI has named them: this minute, or the next time round.
                    self.covers_ahead(who, self._answer(who, int(at), int(at), tz or default_tz, kept))
                except Exception:  # noqa: BLE001 - made again when asked; never stops the loop
                    _log.exception("The mixes for %s weren't made ahead", user or "nobody")
                    continue
                made += len(self._kept) > before
        return made

    def looks_ahead(self, default_tz=None, servers=(None,), rest=0.5, listener=None):
        """Makes the mixes of every other time of day, on weekdays and at the weekend, for the page's look at them
        (0.101: the Mixes page was slow, as each time of day looked at was made on
        the spot, one to four seconds, and its names and covers came up to twenty seconds later). For each listener
        whose other times the page has looked at, the way it asked; before any look, for ``listener`` (the one the
        page shows first; else the one with most listens) the way the page asks first. How many sets were made fresh.

        One after the other, each waiting for the AI's names of its own (so the AI is asked one thing at a time), then
        its covers at the page's size. A set that's still there costs nothing; a new day, new listening or a changed
        setting makes the sets anew here, not when someone looks.

        A round with nothing to do costs next to nothing (Gitar's review of #249: each set's own check reads the
        settings and counts the listens before it finds the set kept, twelve times a minute): what the sets were last
        made for, whole, is kept per listener, and while that stands (the day, the part of it, the light, the
        listening, the settings) no set is asked for at all."""
        with self._lock:
            looked = list(self.looked.items())
        if not looked:
            first = listener if listener is not None and self.listens.count(listener) else next(iter(self.listeners()), None)
            looked = [(first, (default_tz, None, None, server, SIZE)) for server in servers] if first is not None else []
        made = 0
        for user, (tz, lat, lon, server, size) in looked:
            who = self.listens.who(user)
            at = int(self.now())
            _, _, _, hour, weekday, _ = self.listens._local(tz or default_tz)(at)
            # Today's kind of day first, from this time of day on: the ones most likely looked at next.
            parts = [key for key, *_ in PARTS]
            turn = parts.index(part_of(hour))
            chosen = self.settings(who)
            spot = (float(lat), float(lon)) if lat is not None and lon is not None else place(tz or default_tz)
            sun = daylight(spot[0], spot[1], at, tz or default_tz) if spot else None
            asked = (who, tz or default_tz, lat, lon, server, size)
            mark = (self.listens._local(tz or default_tz)(at)[5], part_of(hour), sun and sun["light"], self._grown(who),
                    tuple(sorted((k, tuple(v) if isinstance(v, list) else v) for k, v in chosen.items())),
                    self._times_again(who, self.listens._local(tz or default_tz)(at)[5]),
                    bool(self.ai is not None and self.ai.ready), bool(self.cover_dir))
            with self._lock:
                if self._looks_made.get(asked) == mark:
                    continue
            whole, dropped = True, self._kept_dropped
            order = [(part, days) for days in sorted(DAYS, key=lambda d: d != days_of(weekday)) for part in parts[turn:] + parts[:turn]]
            for part, days in order:
                before = len(self._kept)
                try:
                    kept, _ = self._made(who, tz or default_tz, at, server, lat, lon, part, days, size, None, wait_names=True)
                    answer = self._answer(who, at, at, tz or default_tz, kept)
                    self.covers_ahead(who, answer, sizes=COVERS_LOOKED)
                    whole = whole and not answer.get("naming")  # still being named: its covers are for the next round
                except Exception:  # noqa: BLE001 - made when it's looked at, then; never stops the loop
                    _log.exception("The %s mixes on %s for %s weren't made ahead", part, days, user or "nobody")
                    whole = False
                    continue
                if len(self._kept) > before:
                    made += 1
                    if rest:
                        time.sleep(rest)  # a breath between sets: the page's own questions come first
            with self._lock:
                if len(self._looks_made) > 50:
                    self._looks_made.clear()
                # Not when the kept sets were dropped while this round ran (Gitar's review of #249): the ones made
                # before that are gone, and the next round makes them again.
                if whole and self._kept_dropped == dropped:
                    self._looks_made[asked] = mark
                else:
                    self._looks_made.pop(asked, None)
        return made

    # ---- what the listener played ----

    def _played(self, user, at, server, local, ordinal, chosen=None, out=lambda row: False):
        """The listener's listens of songs whose sound is known (and that ``server`` has), by row of the sound's
        matrix: ``{"slots": {(part, days): {row: weight}}, "parts": {part: {…}}, "all": {…}, "last": {row: at},
        "count": {row: listens}, "recent": {row: listens in the last ``repeat_days`` days}, "listens": how many,
        "skipped": {row: how much it was skipped}}``. Each whole skip (:meth:`_skipped`) halves what the song's listens
        weigh, so a song skipped as often as it's played sinks, and one skipped once in a hundred listens hardly
        moves."""
        chosen = chosen or mix_settings.defaults()
        half_life, repeat_days = chosen["half_life"], chosen["repeat_days"]
        index, mask = self.sound.index, self.sound._mask(server)
        slots, parts, everything, last, count, recent = {}, {}, {}, {}, {}, {}
        first_of_year, listens = {}, 0
        today = datetime.date.fromordinal(ordinal)
        day_of_year = today.timetuple().tm_yday
        for r in self.listens.book(user).rows if user else ():
            row = index.get(r[SONG]) if r[SONG] else None
            if row is None or (mask is not None and not mask[row]) or r[AT] > at or out(row):
                continue
            year, _, _, hour, weekday, day = local(r[AT])
            age = max(0, ordinal - day)
            weight = 0.5 ** (age / half_life)
            if age > 300 and chosen["season"]:  # the same weeks of an earlier year
                start = first_of_year.get(year)
                if start is None:
                    start = first_of_year[year] = datetime.date(year, 1, 1).toordinal()
                apart = abs(day - start + 1 - day_of_year)
                if min(apart, 365 - apart) <= SEASON_DAYS:
                    weight += SEASON_WEIGHT
            part = part_of(hour)
            for into in (slots.setdefault((part, days_of(weekday)), {}), parts.setdefault(part, {}), everything):
                into[row] = into.get(row, 0.0) + weight
            count[row] = count.get(row, 0) + 1
            if age <= repeat_days:
                recent[row] = recent.get(row, 0) + 1
            if r[AT] > last.get(row, 0):
                last[row] = r[AT]
            listens += 1
        skipped = self._skipped(user, at, local, ordinal, chosen)
        for row, weight in skipped.items():
            less = 0.5 ** weight
            for into in (*slots.values(), *parts.values(), everything):
                if row in into:
                    into[row] *= less
        return {"slots": slots, "parts": parts, "all": everything, "last": last, "count": count, "recent": recent,
                "listens": listens, "skipped": skipped}

    def _skipped(self, user, at, local, ordinal, chosen):
        """How much the listener skipped each song (0.64), by row: a skip weighs 1 on the day and fades as a listen does
        (half after ``half_life`` days). Nothing when skips don't count for them."""
        index, skipped = self.sound.index, {}
        for song, when in (self.listens.skips(user) if user and chosen["skips"] else ()):
            row = index.get(song)
            if row is not None and when <= at:
                skipped[row] = skipped.get(row, 0.0) + 0.5 ** (max(0, ordinal - local(when)[5]) / chosen["half_life"])
        return skipped

    # ---- what a group of songs is like ----

    def _scales(self):
        """Every song's energy and valence, and each sorted, to say where a mix stands in the library."""
        seen = self.store.energy_changes
        if self._scale is None or self._scale[0] != seen:
            try:
                rows = self.store._rows("SELECT song_id, value, valence FROM arousal WHERE value IS NOT NULL")
            except sqlite3.OperationalError:  # no such table: a store nothing has scored the energy of
                rows = []
            self._scale = (seen, np.sort([r["value"] for r in rows]),
                           np.sort([r["valence"] for r in rows if r["valence"] is not None]),
                           {r["song_id"]: (r["value"], r["valence"]) for r in rows})
        return self._scale[1:]

    def _like(self, rows, weights=None):
        """What the songs ``rows`` are like together: ``{"energy", "mood" (0 the library's lowest … 1; None unknown),
        "genres": [most first], "tags": […], "artists": [the three most in it]}``."""
        ids = [self.sound.ids[row] for row in rows]
        weights = np.ones(len(rows)) if weights is None else np.asarray(weights, float)
        energies, valences, of = self._scales()

        def share(which, sorted_values):
            pairs = [(np.searchsorted(sorted_values, of[i][which]) / len(sorted_values), w) for i, w in zip(ids, weights)
                     if i in of and of[i][which] is not None]
            return round(float(sum(p * w for p, w in pairs) / sum(w for _, w in pairs)), 3) if len(pairs) >= 3 and len(sorted_values) else None

        energy, mood = share(0, energies), share(1, valences)
        # The genre most of its songs are in by their sound; else by their tags.
        tally = {}
        heard = self.listens.heard_styles(ids)
        for song_id, weight in zip(ids, weights):
            label = heard.get(song_id)
            if label:
                name = label.partition("---")[2] or label
                tally[name] = tally.get(name, 0.0) + weight
        if not tally:
            tags = self.store._genres_of(ids)
            for song_id, weight in zip(ids, weights):
                for g in [g for g in tags.get(song_id, ()) if g["source"] == "tag"][:1]:
                    tally[g["label"]] = tally.get(g["label"], 0.0) + weight
        genres = [name for name, _ in sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))][:3]
        # How much of it is in its first genre (0.61.5: a mix may hold several genres,
        # but then it isn't named after one).
        sure = round(tally[genres[0]] / sum(tally.values()), 3) if genres else 0.0
        tags = []
        traits = self.traits.of(ids) if self.traits is not None else {}
        if len(traits) >= 3:
            mean = lambda t: sum(v[t] for v in traits.values()) / len(traits)  # noqa: E731
            if mean("voice") < 0.35:
                tags.append("Mostly instrumental")
            elif mean("voice") > 0.8:
                tags.append("Sung")
            for trait, word in (("acoustic", "Acoustic"), ("electronic", "Electronic"), ("danceable", "Danceable")):
                if mean(trait) > 0.6:
                    tags.append(word)
        artists = {}
        for row, weight in zip(rows, weights):
            name = self.sound.rows[row]["artist"] or ""
            if name:
                artists[name] = artists.get(name, 0.0) + weight
        return {"energy": energy, "mood": mood, "genres": genres, "sure": sure, "tags": tags,
                "artists": [name for name, _ in sorted(artists.items(), key=lambda kv: (-kv[1], kv[0]))][:3]}

    def _sound_word(self, user, like, rng):
        """A word for how a mix of ``like`` sounds, for the title of another pick of Today's mix (1.8.2); never the one
        ``user``'s last had. None when its energy isn't known."""
        if like is None or like["energy"] is None:
            return None
        words = [w for w in _sound_words(like) if w != self._today_word.get(user)]
        self._today_word[user] = word = rng.choice(words)
        return word

    @staticmethod
    def _name(like, taken, used=None, moment=None, turn=0):
        """A mix's name: never one of ``taken``, its first word none of ``used`` (the page's other names') where it
        can (0.61). Made by turns, so a row isn't all alike: from the moment (``moment``: words for now, the weather,
        the light, the day or the season: "Rainy Folk", "Late-night Metalcore"; the mixes of now only), from its
        sound ("Smoky Alternative Rock"); never from who's in it."""
        used = used if used is not None else set()

        genre = (like["genres"] or [None])[0] if like.get("sure", 1.0) >= NAMED_FOR else None
        sound = _sound_words(like)
        # Never who's in it (0.61.2).
        ways = ["moment", "sound"] if moment else ["sound"]
        ways = ways[turn % len(ways):] + ways[:turn % len(ways)]
        name = None
        for way in ways:
            if way == "moment":
                word = next((w for w in moment if w.casefold() not in used), None)
                if word:  # a mix of genres is named for the moment alone (0.61.5)
                    name = f"{word} {genre}" if genre else f"{word} mix"
            elif way == "sound" and (sound or genre):
                word = next((w for w in sound if w.casefold() not in used), None)
                if word or not sound:
                    name = " ".join(x for x in (word, genre) if x) if genre else f"{word} mix"
            if name and name not in taken:
                break
            name = None
        if name is None:  # every way taken: the old name, with a number where it's needed
            word = (sound or [None])[0]
            name = " ".join(w for w in (word, genre) if w) or "Mix"
            if genre is None and word:
                name = f"{word} mix"
        number = 2
        while name in taken:
            name = f"{name.rstrip(' 0123456789')} {number}"
            number += 1
        taken.add(name)
        used.add(name.split(",")[0].split(" ")[0].casefold())
        return name

    # ---- a mix's songs ----

    def _fill(self, centre, own, stale, server, size, rng, taken=(), familiar=FAMILIAR, reach=None, per_artist=PER_ARTIST,
              out=lambda row: False, lately=None, far=None, miss=None, near=None):
        """Up to ``size`` songs around ``centre``: ``familiar`` of them from ``own`` (the listener's rows of this
        group, the heaviest first), the rest the nearest songs not in ``stale`` (played or skipped lately), in turns,
        none further off than ``reach`` (a mix is of one kind: a small library gives a shorter mix, not another
        kind's songs); ``[(row, own)]``. The songs in ``lately`` (``{row: when}``, played in the listener's "leave
        out" days) aren't taken from ``own`` either (0.64.1): the mix then has fewer the listener knows and more
        around them, and only a mix that would come out short takes some, the longest unplayed first.

        ``far`` and ``miss`` are the moment's (1.7; see :meth:`_moment_fit`): a song ``far(row)`` from it isn't taken,
        and of those around the centre the third that ``miss`` it most make way for the others. A mix that would come
        out short takes the far ones after all, the nearest the moment first.

        ``near`` gives the songs to pick from (``[(row, distance)]``, nearest first) in place of the ones around
        ``centre``, which is then None: a mix picked for words (:meth:`pick`), with ``own`` among them. Such a pick
        counts an artist's songs over all its steps: the songs that fill a place left open never take it past
        ``per_artist``."""
        lately = lately or {}
        if near is None:
            near = self.sound.near(centre, server, wanted=min(len(self.sound.ids), size * 8 + 50))
        if reach is not None:
            near = [f for f in near if f[1] <= reach]
        near = [f for f in near if not out(f[0])]
        own = [row for row in own if not out(row)]
        apart, own_apart = [], []
        if far is not None:
            apart = [f for f in near if far(f[0])]
            near = [f for f in near if not far(f[0])]
            own_apart = [row for row in own if far(row)]
            own = [row for row in own if not far(row)]
        waiting = sorted((row for row in own if row in lately), key=lambda row: (lately[row], row))
        own = [row for row in own if row not in lately]
        wanted = min(len(own), round(size * familiar))
        pool = list(own[:wanted * 2])
        mine = sorted(rng.sample(pool, wanted), key=pool.index) if wanted else []
        avoid = set(mine) | set(stale) | set(taken)
        around = [(row, d) for row, d in near if row not in avoid][:max(0, size - wanted) * 3]
        if miss is not None and len(around) > size - wanted:  # the ones that fit the moment least make way
            keep = max(size - wanted, len(around) * 2 // 3)
            fits = set(sorted(range(len(around)), key=lambda i: (miss(around[i][0]), i))[:keep])
            around = [f for i, f in enumerate(around) if i in fits]
        fresh = sorted(rng.sample(around, min(len(around), size - wanted)), key=lambda f: f[1])
        distance = {row: d for row, d in near}
        if centre is None:  # picked from the songs given: each has its distance, the ones far from the moment too
            distance.update(apart)
        away = lambda row: distance[row] if row in distance else 1.0 - float(self.sound.matrix[row] @ centre)  # noqa: E731
        found, mine_left, fresh_left = [], list(mine), list(fresh)
        while mine_left or fresh_left:  # one of the listener's own, then two around it
            if mine_left:
                row = mine_left.pop(0)
                found.append((row, away(row)))
            found += [fresh_left.pop(0) for _ in range(min(2, len(fresh_left)))]
        picked = self.sound._pick(found, size, taken=set(taken), per_artist=per_artist)
        joined = (lambda: [row for row, _ in picked]) if centre is None else (lambda: ())  # whose artists count on
        if len(picked) < size:  # an artist too often, a song twice: the next nearest fill the places
            have = {row for row, _ in picked}
            picked += self.sound._pick([f for f in near if f[0] not in have and f[0] not in avoid], size - len(picked),
                                       taken=have | set(taken), per_artist=per_artist, with_them=joined())
        mine = set(mine)
        if len(picked) < size and waiting:  # a library too small to do without them: the longest unplayed first
            have = {row for row, _ in picked}
            short = size - len(picked)
            oldest = [row for row in waiting if row not in have and row not in taken][:short * 3]
            some = sorted(rng.sample(oldest, min(len(oldest), short)), key=oldest.index)  # another few each day
            more = self.sound._pick([(row, away(row)) for row in some],
                                    short, taken=have | set(taken), per_artist=per_artist, with_them=joined())
            picked += more
            mine |= {row for row, _ in more}
        if len(picked) < size and (apart or own_apart):  # too few fit the moment: the nearest to it of the rest, not a short mix
            have = {row for row, _ in picked}
            theirs = set(own_apart)  # the listener's own among them too; the ones played lately after the others
            rest = [f for f in apart if f[0] not in have and f[0] not in avoid]
            rest += [(row, away(row)) for row in own_apart
                     if row not in have and row not in taken and all(row != f[0] for f in rest)]
            rest.sort(key=lambda f: (f[0] in lately, miss(f[0]) if miss else 0.0, f[1]))
            more = self.sound._pick(rest, size - len(picked), taken=have | set(taken), per_artist=per_artist, with_them=joined())
            picked += more
            mine |= {row for row, _ in more if row in theirs}
        return [(row, row in mine) for row, _ in picked]

    def pick(self, user, vector, tz=None, at=None, server=None, size=None, weather=None, movement=None, room=None,
             exclude=(), seed=None):
        """A mix for a sound in words, picked for ``user`` and the moment (1.8): ``{"user", "at", "size", "seed",
        "own", "why", "songs": [{"id", "title", "artist", "album", "own"}]}``. ``vector`` is the description
        (:meth:`beats.words.Words.embed`, steered or not). The songs to pick from are the nearest the words
        (:data:`PICK_FROM` times ``size`` of them, of ``server``'s), and the pick among them is a mix's
        (:meth:`_fill`), by the listener's own settings: what they left out stays out, songs played in their "leave
        out" days and songs skipped lately wait, "by one artist" and "songs you know" hold. The moment leans it as it
        does the mixes of now, by what the app reads (``movement``, ``room``, ``weather``) and a morning's sun; the
        hour's own energy doesn't, since the words already say what the hour wants. ``exclude`` (song ids) are left
        out; ``seed`` gives another pick for another number and the same pick for the same one (the day's without).
        With no listens it's a pick from the songs nearest the words alone; a pick that would come out short takes
        songs played lately after all, as a mix does."""
        user = self.listens.who(user)
        at = int(at if at is not None else self.now())
        local = self.listens._local(tz)
        _, _, _, hour, _, ordinal = local(at)
        chosen = self.settings(user)
        size = max(1, min(100, int(size or chosen["size"])))
        seed = ordinal if seed is None else seed
        spot = place(tz)
        sun = daylight(spot[0], spot[1], at, tz) if spot and chosen["daylight"] else None
        self.sound._load()
        if weather not in WEATHER:
            weather = None
        movement, room = movement if movement in MOVING else None, room if room in ROOM else None
        with self.sound.still():
            out = self._left_out(chosen)
            played = self._played(user, at, server, local, ordinal, chosen, out)
            taken = {self.sound.index[song] for song in exclude if song in self.sound.index}
            near = [f for f in self.sound.worded(vector, size * PICK_FROM + 50, server) if not out(f[0])]
            lately = {row: when for row, when in played["last"].items() if at - when < chosen["fresh_days"] * 86400}
            passed = {row for row, weight in played["skipped"].items() if weight >= SKIP_OUT}
            # The listener's own among them: the ones they've played, the nearest the words first.
            # Three times the size of them at most, so the ones played lately that a short pick falls back on (the
            # longest unplayed first) are still songs near the words.
            own = [row for row, _ in near if row in played["count"] and row not in passed and row not in taken][:size * 3]
            # Livelier or calmer than the words alone, by what the listener is doing and the light they're in;
            # sitting still in a dim room says nothing.
            lean = MOVING.get(movement, 0.0) + ROOM.get(room, 0.0)
            energy = min(1.0, max(0.0, 0.5 + lean)) if abs(lean) > 1e-9 else None
            mood = 0.5 + SKY.get(weather, 0.0) + ROOM_MOOD.get(room, 0.0)
            if sun and sun["light"] == "light" and part_of(hour) in BRIGHT_PARTS:
                mood += SUN_UP
            mood = min(1.0, max(0.0, mood)) if abs(mood - 0.5) > 1e-9 else None
            far, miss = self._moment_fit(energy, mood)
            rng = random.Random(int(hashlib.sha256(f"{user}|pick|{seed}".encode()).hexdigest()[:12], 16))
            # Every song they've played is kept from the new ones, so "songs you know" is the share it says.
            picked = self._fill(None, own, set(played["count"]) | passed, server, size, rng, taken=taken,
                                familiar=chosen["familiar"] / 100, per_artist=chosen["per_artist"], out=out, lately=lately,
                                far=far, miss=miss, near=near)
            if len(picked) < size:  # too few new to them near the words: more of the ones they know, the nearest first
                have, distance = {row for row, _ in picked}, dict(near)
                rest = [(row, distance[row]) for row in own if row not in have and row not in lately]
                picked += [(row, True) for row, _ in self.sound._pick(rest, size - len(picked), taken=have | taken,
                                                                       per_artist=chosen["per_artist"], with_them=have)]
            songs = [{"id": self.sound.ids[row], "title": self.sound.rows[row]["title"] or "",
                      "artist": self.sound.rows[row]["artist"] or "", "album": self.sound.rows[row]["album"] or "",
                      "own": row in played["count"]} for row, _ in picked]
        known = sum(1 for s in songs if s["own"])
        late = any(row in lately for row, _ in picked)  # a short pick took some played lately after all: not said then
        leans = [words for words in (MOVING_PICK.get(movement), ROOM_PICK.get(room), WEATHER_PICK.get(weather)) if words]
        why = ("No song near these words is here yet." if not songs else
               f"The nearest to the words, {known} of {len(songs)} that you know"
               + (f", none you played in the last {chosen['fresh_days']} days" if lately and chosen["fresh_days"] and not late else "")
               + (", leaning " + _and(leans) if leans else "") + ".")
        _log.info("A pick for %s by words: %d songs (%d known) from the %d nearest", user or "nobody", len(songs), known, len(near))
        return {"user": user, "at": at, "size": size, "seed": seed, "own": known, "why": why, "songs": songs}

    def today(self, user, tz=None, at=None, server=None, size=None, weather=None, movement=None, room=None, exclude=(),
              seed=None):
        """Today's mix (1.8): one mix for ``user`` and the moment, with nobody saying how it should sound. ``{"user",
        "at", "part", "size", "seed", "own", "title", "about", "why", "songs": [{"id", "title", "artist", "album",
        "own"}]}``. It's made from what the mixes of now are (:meth:`_basis`), but across kinds of music where each of
        those is of one: the :data:`TODAY_KINDS` that suit the hour, the light and the moment best (:meth:`_kinds`), a
        few songs of each in turns. The listener's own settings hold as in any mix. ``title`` says the moment, ``about``
        what's in it. ``exclude`` (song ids) are left out; ``seed`` gives another pick for another number and the same
        for the same one (the day's and its part's without). Another pick's title says how it sounds too (1.8.2), so
        two made for one moment aren't called the same."""
        user = self.listens.who(user)
        another = seed is not None
        at = int(at if at is not None else self.now())
        local = self.listens._local(tz)
        _, _, _, hour, weekday, ordinal = local(at)
        part, days = part_of(hour), days_of(weekday)
        chosen = self.settings(user)
        size = max(1, min(100, int(size or chosen["size"])))
        seed = ordinal if seed is None else seed
        spot = place(tz)
        sun = daylight(spot[0], spot[1], at, tz) if spot and chosen["daylight"] else None
        weather = weather if weather in WEATHER else None
        movement, room = movement if movement in MOVING else None, room if room in ROOM else None
        rng = random.Random(int(hashlib.sha256(f"{user}|today|{part}|{seed}".encode()).hexdigest()[:12], 16))
        self.sound._load()
        with self.sound.still():
            out = self._left_out(chosen)
            played = self._played(user, at, server, local, ordinal, chosen, out)
            basis, weights, based = self._basis(played, part, days, chosen)
            mask = self.sound._mask(server)
            have = np.flatnonzero(mask) if mask is not None else np.arange(len(self.sound.ids))
            ranked, far, miss = self._kinds(basis, weights, have, chosen, rng, out, sun, part, weather, movement, room)
            kinds = ranked[:TODAY_KINDS]
            lately = {row: when for row, when in played["last"].items() if at - when < chosen["fresh_days"] * 86400}
            stale = set(lately) | {row for row, weight in played["skipped"].items() if weight >= SKIP_OUT}
            taken = {self.sound.index[song] for song in exclude if song in self.sound.index}
            picked = []
            # A share of each kind; then round again for what a kind had too few of, or one artist too many.
            for _ in range(TODAY_ROUNDS):
                for n, (_, own, centre, _, reach) in enumerate(kinds):
                    left = size - len(picked)
                    share = min(left, -(-left // (len(kinds) - n)))
                    if share <= 0:
                        break
                    have_them = {row for row, _ in picked}
                    # An artist with as many songs in it as one may have, from any of the kinds, has no more.
                    names = [self.sound._signature(row)[1] for row in have_them]
                    full = {name for name in names if names.count(name) >= chosen["per_artist"]}
                    past = lambda row, full=full: out(row) or self.sound._signature(row)[1] in full  # noqa: E731
                    theirs = [row for row in map(int, own) if not past(row)] if weights is not None else []
                    some = self._fill(centre, theirs, stale, server, share, rng,
                                      taken=taken | have_them, familiar=chosen["familiar"] / 100, reach=reach,
                                      per_artist=chosen["per_artist"], out=past, lately=lately, far=far, miss=miss)
                    mine = dict(some)
                    picked += [(row, mine[row]) for row, _ in
                               self.sound._pick([(row, 0.0) for row, _ in some], share, taken=taken | have_them,
                                                per_artist=chosen["per_artist"], with_them=have_them)]
            # In turns, so it's one mix and not three after each other.
            kind_of = {row: int(np.argmax([float(self.sound.matrix[row] @ k[2]) for k in kinds])) for row, _ in picked}
            turns = [[p for p in picked if kind_of[p[0]] == n] for n in range(len(kinds))]
            order = sorted(((i + 0.5) / len(turn), n, i) for n, turn in enumerate(turns) for i in range(len(turn)))
            picked = [turns[n][i] for _, n, i in order]
            like = self._like([row for row, _ in picked]) if picked else None
            songs = [{"id": self.sound.ids[row], "title": self.sound.rows[row]["title"] or "",
                      "artist": self.sound.rows[row]["artist"] or "", "album": self.sound.rows[row]["album"] or "",
                      "own": row in played["count"]} for row, _ in picked]
        known = sum(1 for s in songs if s["own"])
        genres = list(dict.fromkeys(k[3]["genres"][0].lower() for k in kinds if k[3]["genres"]))
        feel = _word(like["energy"], ("Calm", "Steady", "High-energy")) if like else None
        about = " ".join(x for x in (feel, _and(genres) or "music") if x) if songs else ""
        leans = [words for words in (MOVING_PICK.get(movement), ROOM_PICK.get(room), WEATHER_PICK.get(weather)) if words]
        fresh = lately and not any(row in lately for row, _ in picked)
        sound = self._sound_word(user, like, rng) if another else None
        why = ("Too few songs' sound is known yet to make a mix (Overview shows how far that is)." if not songs else
               based + f" {known} of {len(songs)} are songs you know"
               + (f", none you played in the last {chosen['fresh_days']} days" if fresh else "")
               + (". It's " + _and(leans) if leans else "") + ".")
        _log.info("Today's mix for %s, %s on %s: %d songs (%d known) from %d kinds, made from %s", user or "nobody", said(part),
                  days, len(songs), known, len(kinds), basis)
        return {"user": user, "at": at, "part": part, "size": size, "seed": seed, "own": known,
                "title": today_title(part, hour, weekday, sun and sun["light"], weather, movement, sound),
                "about": about[:1].upper() + about[1:], "why": why, "songs": songs}

    def _moment_fit(self, energy, mood):
        """How a song fits a moment that wants ``energy`` and ``mood`` (each 0 … 1 of the library's, or None when the
        moment says nothing of it): ``(far, miss)``, for :meth:`_fill`. ``miss(row)`` is how far off the song is, and
        ``far(row)`` whether that's further than :data:`FAR` in either. A song nothing has scored yet is neither."""
        if energy is None and mood is None:
            return None, None
        energies, valences, of = self._scales()
        seen = {}

        def off(row):
            if row not in seen:
                pair = of.get(self.sound.ids[row])
                seen[row] = tuple(
                    abs(float(np.searchsorted(sorted_values, pair[which]) / len(sorted_values)) - wanted)
                    if wanted is not None and pair is not None and pair[which] is not None and len(sorted_values) else 0.0
                    for which, wanted, sorted_values in ((0, energy, energies), (1, mood, valences)))
            return seen[row]

        return (lambda row: max(off(row)) > FAR), (lambda row: sum(off(row)))

    def _mix(self, mix_id, picked, why, taken, name=None, like=None, used=None, moment=None, turn=0):
        rows = [row for row, _ in picked]
        like = like or self._like(rows)
        # What the AI's name is kept by (none for a mix with a name of its own): the same songs the same day.
        signature = None if name else hashlib.sha256(",".join(sorted(self.sound.ids[row] for row in rows)).encode()).hexdigest()[:16]
        return {"id": mix_id, "name": name or self._name(like, taken, used, moment, turn), "signature": signature, "why": why,
                "about": ABOUT.get(mix_id) or _about(like), "tags": like["tags"],
                "genres": like["genres"], "artists": like["artists"], "energy": like["energy"], "mood": like["mood"],
                "own": sum(1 for _, own in picked if own),
                "songs": [{"id": self.sound.ids[row], "title": self.sound.rows[row]["title"] or "",
                           "artist": self.sound.rows[row]["artist"] or "", "album": self.sound.rows[row]["album"] or "",
                           "own": own} for row, own in picked]}

    def _faces(self, user, server, ordinal, mixes, again=0):
        """Gives each of the Made for you ``mixes`` its cover's ``design``, with another artist in front than on the
        days before: the artist with most songs was nearly always the listener's favourite of that kind, so a cover
        never changed. In front come the artists of the listener's own songs in it, those not on another of today's
        covers first, then those shown the longest ago (not in :data:`RESTED` days, or never, is the same), by the
        day's chance among equals. Made again by hand (``again`` times today), those in front earlier today come after
        the others: which they were is remembered until a restart, as ``again`` is."""
        shown = self._faces_shown(user, server, ordinal)
        today = set()
        with self._lock:
            fronts = dict(self._fronts.get((user, server), {}).get(ordinal, {}))
        earlier = {artist: n for n in sorted(fronts) if n < again for artist in fronts[n]}  # the last time each was
        for m in mixes:
            first = {}  # each artist's first song here, one of the listener's own where there is one
            for s in sorted(m["songs"], key=lambda s: not s["own"]):
                first.setdefault((s["artist"] or s["id"]).casefold(), s)

            def place(artist, first=first):
                chance = hashlib.sha256(f"{user}|{ordinal}|{artist}".encode()).hexdigest()
                return not first[artist]["own"], artist in today, earlier.get(artist, -1), shown.get(artist, 0), chance
            order = sorted(first, key=place)
            today.update(order[:1])
            m["design"] = {"look": cover.SHELVES["daily"], "songs": [first[artist]["id"] for artist in order[:cover.SONGS]]}
        with self._lock:  # read anew: another thread may have added its own meanwhile
            # Each day's own: tomorrow's mixes are made before today is over. Days gone by are let go of.
            days = {day: kept for day, kept in self._fronts.get((user, server), {}).items() if day >= ordinal - 1}
            fronts = days.get(ordinal, {})
            self._fronts[user, server] = {**days, ordinal: {**fronts, again: fronts.get(again, set()) | today}}

    def _faces_shown(self, user, server, ordinal):
        """``{artist: day}``: who was in front on the Made for you covers of the :data:`RESTED` days before ``ordinal``,
        and the last day they were. Only whole days that are still kept count, so the answer is the same all day."""
        shown = {}
        for day in range(ordinal - min(RESTED, self.keep_days() - 1), ordinal):
            start = f"{datetime.date.fromordinal(day).isoformat()}-daily-"
            for r in self.store._rows("SELECT key, cover FROM kept_mixes WHERE user=? AND key >= ? AND key < ?", (user, start, start + "~")):
                songs = json.loads(r["cover"])["songs"] if r["cover"] else []
                row = self.sound.index.get(songs[0]) if songs else None
                if row is not None and (r["key"].partition("@")[2] or None) == (server or None):
                    shown[(self.sound.rows[row]["artist"] or songs[0]).casefold()] = day
        return shown

    def _albums(self):
        """``({album: [rows]}, {artist: [rows]})`` of the library, each in lower case (an album by its album artist,
        else its artist), made again when the songs change."""
        songs = self.sound.songs
        of = (songs.line, songs.touched, len(songs.ids))
        if self._by is None or self._by[0] != of:
            albums, artists = {}, {}
            for row, r in enumerate(songs.rows):
                artist = (r.get("artist") or "").strip().casefold()
                if r.get("album"):
                    albums.setdefault(((r.get("album_artist") or r.get("artist") or "").strip().casefold(), r["album"].strip().casefold()), []).append(row)
                if artist:
                    artists.setdefault(artist, []).append(row)
            self._by = (of, albums, artists)
        return self._by[1], self._by[2]

    def _your_sound(self, chosen, played, at, server, size, seed, taken, used, out, passed, before):
        """Your sound's other mixes (0.65): Deep cuts and Forgotten artists, each when it's switched on
        and there are songs enough. ``before``: More of you's mixes made already, whose songs these leave out."""
        mask = self.sound._mask(server)
        ok = lambda row: (mask is None or mask[row]) and not out(row)  # noqa: E731
        count, mixes = played["count"], []
        in_before = {self.sound.index[s["id"]] for m in before for s in m["songs"] if s["id"] in self.sound.index}
        per_artist = chosen["per_artist"]

        # Deep cuts: the songs never played from albums the listener loves.
        if chosen["deep"]:
            albums, _ = self._albums()
            loved = []
            for album, rows in albums.items():
                heard = [row for row in rows if row in count]
                plays = sum(count[row] for row in heard)
                if len(heard) >= LOVED_TRACKS and plays >= LOVED_PLAYS:
                    loved.append((plays, album, rows))
            loved.sort(key=lambda a: (-a[0], a[1]))
            rng, picked = seed("deep"), []
            for _, _, rows in loved:
                unplayed = [row for row in rows if row not in count and row not in passed and row not in in_before and ok(row)]
                picked += sorted(rng.sample(unplayed, min(len(unplayed), DEEP_PER_ALBUM)))
                if len(picked) >= size * 2:
                    break
            picked = self.sound._pick([(row, 0.0) for row in picked], size, per_artist=max(per_artist, DEEP_PER_ALBUM))
            if len(picked) >= A_FEW:
                mixes.append(self._mix("deep", [(row, False) for row, _ in picked], "Songs you haven't played from albums you love.", taken, name="Deep cuts", used=used))

        # Forgotten artists: artists played a lot once and not for a long while; their most played, and one more.
        if chosen["forgotten"]:
            _, artists = self._albums()
            last, plays = {}, {}
            for row, n in count.items():
                name = (self.sound.rows[row].get("artist") or "").strip().casefold()
                if name:
                    plays[name] = plays.get(name, 0) + n
                    last[name] = max(last.get(name, 0), played["last"].get(row, 0))
            gone = sorted((name for name, n in plays.items() if n >= ARTIST_PLAYS and at - last[name] > chosen["forgotten_days"] * 86400),
                          key=lambda name: (-plays[name], name))
            rng, picked = seed("forgotten"), []
            for name in gone[:FORGOTTEN_ARTISTS * 2]:
                theirs = [row for row in artists.get(name, ()) if ok(row) and row not in in_before]
                best = sorted((row for row in theirs if row in count), key=lambda row: (-count[row], row))[:PER_FORGOTTEN - 1]
                never = [row for row in theirs if row not in count and row not in passed]
                picked += [(row, True) for row in best] + [(row, False) for row in sorted(rng.sample(never, min(1, len(never))))]
                if len({self.sound.rows[row].get("artist") for row, _ in picked}) >= FORGOTTEN_ARTISTS:
                    break
            rng.shuffle(picked)
            mine = dict(picked)
            picked = self.sound._pick([(row, 0.0) for row, _ in picked], size, per_artist=PER_FORGOTTEN)
            if len(picked) >= A_FEW:
                mix = self._mix("forgotten", [(row, mine[row]) for row, _ in picked], "Artists you played a lot, and not for a long while.", taken,
                                name="Forgotten artists", used=used)
                # The artists themselves (0.66), most played
                # first: the app shows them as artists, each opening on its own page, and Play plays the mix.
                mix["people"] = self._people([row for row, _ in picked], plays, last)
                mixes.append(mix)

        return mixes

    def _people(self, rows, plays, last):
        """The artists of ``rows``, the most played first: ``[{"name", "plays", "last" (when last played, seconds),
        "song" (one of theirs in the mix, for the app to find the artist by)}]``. ``plays`` and ``last`` are by the
        artist's name in lower case."""
        out, seen = [], set()
        for row in rows:
            name = (self.sound.rows[row].get("artist") or "").strip()
            low = name.casefold()
            if not name or low in seen:
                continue
            seen.add(low)
            out.append({"name": name, "plays": int(plays.get(low, 0)), "last": int(last.get(low, 0)), "song": self.sound.ids[row]})
        return sorted(out, key=lambda p: (-p["plays"], p["name"].casefold()))

    def _grouped(self, weights, most, k, least=1):
        """The heaviest ``most`` songs of ``weights`` (``{row: weight}``) in groups: ``[(rows heaviest first, their
        weights, the group's centre, its reach)]``, at least ``least`` of them where there are songs enough."""
        top = sorted(weights, key=lambda row: (-weights[row], row))[:most]
        rows, w = np.array(top), np.array([weights[row] for row in top], np.float32)
        out = []
        for members in groups(self.sound.matrix[rows], w, k, least=least):
            order = members[np.argsort(-w[members], kind="stable")]
            own, own_w = rows[order], w[order]
            out.append((own, own_w, *self._middle(own, own_w)))
        return out

    def _middle(self, rows, weights):
        """A group's centre, and how far a mix of it reaches."""
        centre = unit((self.sound.matrix[rows] * weights[:, None]).sum(axis=0))[0]
        return centre, max(0.02, REACH * float(np.quantile(1.0 - self.sound.matrix[rows] @ centre, REACH_OF)))

    @staticmethod
    def _basis(played, part, days, chosen):
        """What the mixes of now are made from: ``(basis, weights, based)``. ``basis`` is the most particular of the
        listener's listening that has enough in it ("slot", "part", "all", or "library" with none), ``weights`` its songs
        by row (None for the library), ``based`` a line saying so."""
        weekly = "weekdays" if days == DAYS[0] else "the weekend"
        slot = played["slots"].get((part, days), {}) if chosen["weekend_apart"] else {}
        if not chosen["time_of_day"] and len(played["all"]) >= A_FEW:
            basis, weights = "all", played["all"]
            based = "From all your listening, whatever the time of day (as you set it)."
        elif len(slot) >= ENOUGH:
            basis, weights = "slot", slot
            based = f"From what you play in the {said(part)} on {weekly}."
        elif len(played["parts"].get(part, {})) >= ENOUGH:
            basis, weights = "part", played["parts"][part]
            based = f"From what you play in the {said(part)} on any day: not enough on {weekly} alone yet."
        elif len(played["all"]) >= A_FEW:
            basis, weights = "all", played["all"]
            based = f"From all your listening: not enough in the {said(part)} yet."
        else:
            basis, weights = "library", None
            based = "From your library: not enough of your listening is known yet. Play more and these become yours."
        return basis, weights, based

    def _kinds(self, basis, weights, have, chosen, rng, out, sun, part, weather=None, movement=None, room=None):
        """The kinds of music in ``weights`` (or, without any, in a sample of the library's ``have``), the ones that suit
        the moment first: ``(ranked, far, miss)``. ``ranked`` is ``[(score, rows, centre, like, reach)]``; ``far`` and
        ``miss`` say how a song fits the moment (:meth:`_moment_fit`)."""
        if weights is None:
            have_in = [int(row) for row in have if not out(int(row))] if chosen["leave_genres"] or chosen["leave_artists"] else list(map(int, have))
            sample = np.array(sorted(rng.sample(have_in, min(len(have_in), 1500)))) if have_in else np.array([], int)
            ones = np.ones(len(sample), np.float32)
            found = [(sample[members], ones[members], *self._middle(sample[members], ones[members]))
                     for members in groups(self.sound.matrix[sample], ones, max(6, chosen["now_count"]))] if len(sample) >= A_FEW else []
        else:
            # As many as asked for (0.60.6): it looked for 4.
            k = min(max(4, chosen["now_count"]), max(1, len(weights) // GROUP))
            found = self._grouped(weights, 150, k, least=min(chosen["now_count"], k, len(weights) // KIND))
        suits = (SUITS[part] if chosen["time_of_day"] else 0.5) + (DARK_SUITS if sun and sun["light"] == "dark" else 0.0)
        # What the listener is doing and the light they're in (1.7), on top of the hour's: a run, livelier; a dark room, calmer.
        suits = min(1.0, max(0.0, suits + MOVING.get(movement, 0.0) + ROOM.get(room, 0.0)))
        # The mood the moment wants (1.7): the sky's, the room's, and a morning with the sun up; 0.5 when none says so.
        mood = 0.5 + SKY.get(weather, 0.0) + ROOM_MOOD.get(room, 0.0)
        if sun and sun["light"] == "light" and part in BRIGHT_PARTS:
            mood += SUN_UP
        mood = min(1.0, max(0.0, mood)) if abs(mood - 0.5) > 1e-9 else None
        ranked = []
        for own, own_w, centre, reach in found:
            like = self._like(own[:60], own_w[:60])
            fit = 1.0 - LEAN[basis] * 2 * abs(like["energy"] - suits) if like["energy"] is not None else 1.0
            if sun and sun["light"] == "dark" and like["mood"] is not None:  # in the dark, the brightest wait
                fit -= LEAN[basis] * max(0.0, like["mood"] - 0.5)
            if mood is not None and like["mood"] is not None:  # and the kinds whose mood is the moment's go first
                fit -= LEAN[basis] * abs(like["mood"] - mood)
            ranked.append((float(own_w.sum()) / max(1e-9, sum(float(f[1].sum()) for f in found)) * max(0.05, fit), own, centre, like, reach))
        ranked.sort(key=lambda r: -r[0])
        # Which songs each takes (1.7): the ones that fit the moment. The energy is the hour's (when the hour is to
        # count) with what the listener is doing; the mood is the one above, when anything says one.
        far, miss = self._moment_fit(suits if chosen["time_of_day"] or movement or room else None, mood)
        return ranked, far, miss

    def _make(self, user, tz, at, server, part, days, sun, size, local, ordinal, chosen=None, again=0, weather=None, south=False,
              movement=None, room=None):
        chosen = chosen or mix_settings.defaults()
        # One page, no first word twice (0.61): For now's, Made for you's and the others' names together.
        used = set()
        out = self._left_out(chosen)
        played = self._played(user, at, server, local, ordinal, chosen, out)
        familiar, per_artist = chosen["familiar"] / 100, chosen["per_artist"]
        repeat_days, forgotten_days = chosen["repeat_days"], chosen["forgotten_days"]
        if not chosen["daylight"]:  # the light outside isn't to count: as if it were always light
            sun = None
        fill = lambda *a, **k: self._fill(*a, familiar=k.pop("familiar", familiar), per_artist=per_artist, out=out, lately=lately, **k)  # noqa: E731
        # Made again by hand (0.60.4): another pick from the same songs, as many times as asked.
        mark = f"|again {again}" if again else ""
        seed = lambda what: random.Random(int(hashlib.sha256(f"{user}|{ordinal}|{what}{mark}".encode()).hexdigest()[:12], 16))  # noqa: E731
        stale = {row for row, when in played["last"].items() if at - when < chosen["fresh_days"] * 86400}
        # Left out of For now and Made for you altogether (0.64.1, 24 Nov: a song played the day
        # before was in a mix): they were only kept from a mix's new songs, and came back as one of the
        # listener's own. Only a mix that would come out short takes some. On repeat is what's played lately: it keeps them.
        lately = {row: played["last"][row] for row in stale}
        # A song skipped lately doesn't come back as a find around the listener's own (0.64): not as one of a mix's
        # new songs, and not in New for you. One skip keeps it away for a half-life; skipped again, longer.
        passed = {row for row, weight in played["skipped"].items() if weight >= SKIP_OUT}
        stale |= passed
        weekly = "weekdays" if days == DAYS[0] else "the weekend"
        basis, weights, based = self._basis(played, part, days, chosen)
        mask = self.sound._mask(server)
        have = np.flatnonzero(mask) if mask is not None else np.arange(len(self.sound.ids))
        shelves, taken = [], set()  # taken: the names in one shelf, where no two are the same

        # For now: the slot's groups, the ones that suit the hour and the light first.
        ranked, far, miss = self._kinds(basis, weights, have, chosen, seed("library"), out, sun, part, weather, movement, room)
        mixes = []
        for n, (_, own, centre, like, reach) in enumerate(ranked[:chosen["now_count"]] if chosen["now"] else []):
            picked = fill(centre, list(map(int, own)) if weights is not None else [], stale, server, size, seed(f"now-{n}"), reach=reach, far=far, miss=miss)
            if len(picked) >= A_FEW:
                why = ("Like " + _and(like["artists"]) + ".") if like["artists"] and weights is not None else "From your library."
                _, month, _, _, weekday, _ = local(at)
                moment = moment_words(part, weekday, month, sun and sun["light"], weather, south, movement)
                mix = self._mix(f"now-{n + 1}", picked, why, taken, used=used, moment=moment, turn=n)
                # For the AI's name (0.61.2): what right now is like, which its name may draw on.
                mix["moment"] = {k: v for k, v in (("part of the day", said(part)), ("day", WEEKDAYS[weekday]),
                                                    ("light", sun and sun["light"]), ("weather", weather),
                                                    ("listener", movement if movement in MOVING_WORDS else None),
                                                    ("room", f"{room} room" if room in ("dark", "bright") else None),
                                                    ("season", SEASONS[((month % 12) // 3 + 2) % 4 if south else (month % 12) // 3].lower())) if v}
                mixes.append(mix)
        note = " · ".join(x for x in (f"{weekly.capitalize()}, {hours(part)}", sun and sun["said"]) if x)
        if chosen["now"]:
            shelves.append({"key": "now", "title": f"Your {said(part)}", "note": note, "mixes": mixes})

        # Made for you: the listener's all-time groups.
        taken = set()
        everything = played["all"]
        k = min(chosen["daily_count"], len(everything) // GROUP)
        # As many as asked for, where there are songs enough: kinds of music that sound alike are no longer joined to
        # fewer (0.60.6).
        daily = self._grouped(everything, 300, k, least=min(k, len(everything) // KIND)) if len(everything) >= ENOUGH else []
        mixes = []
        for n, (own, own_w, centre, reach) in enumerate(daily if chosen["daily"] else []):
            picked = fill(centre, list(map(int, own)), stale, server, size, seed(f"daily-{n}"), reach=reach)
            if len(picked) >= A_FEW:
                like = self._like(own[:60], own_w[:60])
                # Named and described by the songs in it, not by the listening it grew from (0.61.5).
                mixes.append(self._mix(f"daily-{n + 1}", picked, "Like " + _and(like["artists"]) + "." if like["artists"] else "", taken,
                                       used=used, turn=n + 1))
        self._faces(user, server, ordinal, mixes, again)
        if mixes:
            shelves.append({"key": "daily", "title": "Made for you", "note": "The kinds of music you play most, each with more like it.", "mixes": mixes})

        # More of you: on repeat, to rediscover, and new.
        mixes, taken = [], set()
        repeat = sorted((row for row, n in played["recent"].items() if n >= 2), key=lambda row: (-played["recent"][row], row))[:size]
        if chosen["repeat"] and len(repeat) >= A_FEW:
            mixes.append(self._mix("repeat", [(row, True) for row in repeat], f"What you played most in the last {repeat_days} days.", taken, name="On repeat"))
        forgotten = sorted((row for row, n in played["count"].items() if n >= 3 and at - played["last"][row] > forgotten_days * 86400),
                           key=lambda row: (-played["count"][row], row))[:size * 3]
        if chosen["rediscover"] and len(forgotten) >= A_FEW:
            rng = seed("rediscover")
            some = sorted(rng.sample(forgotten, min(len(forgotten), size)), key=forgotten.index)
            picked = self.sound._pick([(row, 0.0) for row in some], size, per_artist=per_artist + 1)
            if len(picked) >= A_FEW:
                mixes.append(self._mix("rediscover", [(row, True) for row, _ in picked], f"Songs you played a lot, and not for {_span(forgotten_days)}.", taken, name="Rediscover"))
        if chosen["new"] and daily:
            ever, fresh, each = set(played["count"]) | passed, [], max(A_FEW, size // len(daily))
            for n, (_, _, centre, reach) in enumerate(daily):
                fresh += fill(centre, [], ever, server, each, seed(f"new-{n}"), taken={row for row, _ in fresh}, reach=reach, familiar=0.0)
            rng = seed("new")
            rng.shuffle(fresh)
            picked = self.sound._pick([(row, 0.0) for row, _ in fresh], size, per_artist=per_artist)
            if len(picked) >= A_FEW:
                mixes.append(self._mix("new", [(row, False) for row, _ in picked], "Never played by you, and close to what you play.", taken, name="New for you"))
        # Your sound (0.68): one
        # mix around the middle of all the listener's listening, the heaviest SOUND_OF songs of it: some of those, and
        # the songs that sound nearest them. Made for you is that listening apart, by kind; this is all of it as one.
        if chosen["sound"] and len(everything) >= A_FEW:
            top = sorted(everything, key=lambda row: (-everything[row], row))[:SOUND_OF]
            centre, _ = self._middle(np.array(top), np.array([everything[row] for row in top], np.float32))
            # After the others, whose songs it leaves to them (Deep cuts' are few), and shown before them.
            others = self._your_sound(chosen, played, at, server, size, seed, taken, used, out, passed, mixes)
            theirs = {self.sound.index[s["id"]] for m in mixes + others for s in m["songs"] if not s["own"] and s["id"] in self.sound.index}
            picked = fill(centre, top, stale, server, size, seed("sound"), taken=theirs)
            if len(picked) >= A_FEW:
                mixes.append(self._mix("sound", picked, "The songs nearest the sound of what you play most.", taken, name="Your sound"))
            mixes += others
        else:
            mixes += self._your_sound(chosen, played, at, server, size, seed, taken, used, out, passed, mixes)
        if mixes:
            shelves.append({"key": "more", "title": "More of you", "note": "", "mixes": mixes})
        return {"day": ordinal, "part": part, "days": days, "said": said(part), "hours": hours(part), "basis": basis, "based": based,
                "listens": played["listens"], "songs": int(len(have)), "daylight": sun, "shelves": shelves}


def _span(days):
    """How long ``days`` is, as people say it: "six months", "90 days"."""
    return {180: "six months", 365: "a year", 730: "two years"}.get(days) or f"{days} days"


def _about(like):
    """A mix's line from its sound, without an AI: "Calm ambient, mostly instrumental"."""
    feel = _word(like["energy"], ("Calm", "Steady", "High-energy"))
    genre = like["genres"][0].lower() if like["genres"] and like.get("sure", 1.0) >= NAMED_FOR else "music"
    tag = next((t.lower() for t in like["tags"] if t in ("Mostly instrumental", "Sung")), None)
    words = f"{feel} {genre}" if feel else genre[:1].upper() + genre[1:]
    return words + (f", {tag}" if tag else "")


def _sound_words(like):
    """The words of :data:`MORE_NAMES` for a mix's energy and mood; none when its energy isn't known."""
    def band(share):
        return 0 if share < LOW else 2 if share > HIGH else 1
    return [] if like["energy"] is None else list(MORE_NAMES[band(like["energy"])][1 if like["mood"] is None else band(like["mood"])])


def _word(share, words):
    """``share`` (0 to 1, or None) as one of three ``words``."""
    if share is None:
        return None
    return words[0] if share < LOW else words[2] if share > HIGH else words[1]


def _and(names):
    """"A", "A and B", "A, B and C"."""
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


def _unused(name, seen):
    """``name``, or with a number after it when a mix shown with it has it already (``seen``, in lower case)."""
    if name.casefold() not in seen:
        return name
    number = 2
    while f"{name} {number}".casefold() in seen:
        number += 1
    return f"{name} {number}"
