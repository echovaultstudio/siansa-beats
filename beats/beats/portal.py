"""The Portal: a listener's own sound, read from their listening and laid out as things to play.

Where :mod:`beats.mixes` makes mixes for the moment, this looks at a stretch of the listening (the last 90 days, the
last year, or all of it: :data:`RANGES`) and says what it's made of:

- **sides**: the few kinds of music the listener plays most in that stretch (groups of songs that sound alike, as
  the mixes' own), each with its share of the plays, its tempo, when it's mostly played, and a mix of it;
- **heading**: how the last :data:`LATELY` days differ from the stretch before them (tempo, energy, mood), and
  **Next steps**, a mix one step further that way, mostly of songs played little;
- **then and now**: this month's sound beside the same month a year earlier (else the first month known);
- **forgotten**: songs played often and not for a long time;
- **times**: the parts of the week listened in most, each with a mix of what's played then;
- **charts**: the genres played most, each with a mix of it nearest the listener's own sound;
- **map**: the songs played most, flat on a page (the two directions they differ most in), each marked with its side,
  with where all the stretch's listening sits and where the last days' do.

Every mix is kept as the others are (:meth:`beats.mixes.Mixes._keep`), so it plays days later and has a cover. Made
once a day for each stretch, before anyone looks (:meth:`Portal.ahead`), and again when the listening or the library
grows: behind the answer, which is the one there was until then.

Plain Python and numpy, on the mixes' own groups and fills.
"""

import datetime
import hashlib
import random
import threading
import time
import urllib.parse

import numpy as np

from . import cover
from . import log
from . import mix_settings
from . import mixes as mixes_module
from .listens import AT, SONG
from .sound import unit

_log = log.get("portal")

RANGES = {"90": 90, "year": 365, "all": None}  # the stretches a Portal is made of, in days
DEFAULT_RANGE = "90"
LATELY = 30  # the last days "heading" and "now" look at
SIDES = 5  # at most this many sides
MAP_SONGS = 300  # songs on the map, the most played
TIMES = 3  # parts of the week shown
CHARTS = 5  # genres shown
STEP = 1.0  # Next steps goes this much of the way moved again
NEXT_FAMILIAR = 0.15  # the share of Next steps the listener knows
OFTEN = 3  # played this often counts as known: Next steps' new songs aren't
TEMPO_MOVED = 3.0  # beats a minute the tempo moved, to be said
SHARE_MOVED = 0.05  # how far energy or mood moved (of 0 … 1), to be said
KEPT = 32  # answers kept: more than LOOKED listeners' of every stretch
LOOKED = 8  # listeners whose Portal is made ahead, the last who looked at theirs
# The covers drawn for a Portal made ahead: as its page shows them, the mix's name on it, and (1.9.1) as the Siansa app
# asks for them, the pictures alone at its two sizes (:data:`beats.mixes.COVERS_AHEAD`): it waited for each to be drawn.
COVERS_LOOKED = ((300, True, ""), (300, False, "none"), (640, False, "none"))
PART_WORDS = {"early": "early mornings", "morning": "mornings", "afternoon": "afternoons", "evening": "evenings", "night": "nights"}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def slot_name(part, days):
    """A part of the week as people say it: "Weekday mornings", "Weekend nights"."""
    return ("Weekday " if days == mixes_module.DAYS[0] else "Weekend ") + PART_WORDS[part]


def moved(before, after, least, up, down):
    """``up`` or ``down`` when ``after`` is at least ``least`` from ``before``; None when either is unknown or it
    hardly moved."""
    if before is None or after is None or abs(after - before) < least:
        return None
    return up if after > before else down


def heading_words(tempo, energy, mood):
    """What a move is called, from its three pairs (before, after): "Faster, darker", "Calmer"; "Steady" for none."""
    words = [w for w in (moved(*tempo, TEMPO_MOVED, "faster", "slower"), moved(*energy, SHARE_MOVED, "more energy", "calmer"),
                         moved(*mood, SHARE_MOVED, "brighter", "darker")) if w]
    return (", ".join(words)).capitalize() if words else "Steady"


def flat(vectors):
    """``vectors`` on a page: each as ``(x, y)`` along the two directions they differ most in, and what puts another
    vector there (``place(vector) -> (x, y)``). The same every time; all zeros for fewer than three."""
    if len(vectors) < 3:
        return np.zeros((len(vectors), 2), np.float32), lambda v: (0.0, 0.0)
    middle = vectors.mean(axis=0)
    _, _, axes = np.linalg.svd(vectors - middle, full_matrices=False)
    axes = axes[:2]
    for axis in axes:  # which way an axis points is the SVD's choice: its biggest part made positive, so it never flips
        if axis[int(np.argmax(np.abs(axis)))] < 0:
            axis *= -1
    points = (vectors - middle) @ axes.T
    low, high = points.min(axis=0), points.max(axis=0)
    span = np.where(high - low > 1e-9, high - low, 1.0)

    def place(vector):
        x, y = np.clip(((np.asarray(vector) - middle) @ axes.T - low) / span, 0.0, 1.0)
        return round(float(x), 4), round(float(y), 4)
    return (points - low) / span, place


class Portal:
    def __init__(self, mixes, model=None, now=time.time, behind=False):
        """``behind``: once the listening or the library has grown, the Portal there is is given out all the same, and
        made again behind it, as the service does; without it, it's made again there and then."""
        self.mixes, self.model, self.now, self.behind = mixes, model, now, behind
        self.store, self.sound, self.listens = mixes.store, mixes.sound, mixes.listens
        self._lock = threading.Lock()
        self._kept = {}  # what was asked, on which day and with which settings -> (how much there was to go by, the answer)
        self._one = threading.Lock()  # one is made at a time: who asks for one being made gets that one
        self._again = set()  # those being made again behind their answer
        self.looked = {}  # listener -> (tz, server, size): how their Portal was last asked for, to make it ahead

    # ---- the listening of a stretch ----

    def _tally(self, user, at, server, local, ordinal, days, out, skipped):
        """The listener's listens up to ``at`` of songs whose sound is known, by row: ``{"window": {row: plays in the
        last ``days`` days (all, for None)}, "lately": {row: plays in the last LATELY days}, "before": {row: plays in
        the window before those}, "slots": {(part, days): {row: plays in the window}}, "months": {(year, month):
        {row: plays}}, "count": {row: plays ever}, "last": {row: when}}``. A song skipped weighs less, as in the
        mixes (each whole skip halves it)."""
        index, mask = self.sound.index, self.sound._mask(server)
        listens = self.listens.book(user).between(0, at + 1) if user else ()
        # Each listen as numbers, a column each (1.4.5): counted by numpy, a whole history takes a tenth of a second
        # where going through it a listen at a time took one.
        rows = np.fromiter((index.get(r[SONG], -1) for r in listens), np.int64, len(listens))
        known = rows >= 0
        if mask is not None:
            known[known] = mask[rows[known]]
        left = [row for row in np.unique(rows[known]).tolist() if out(row)]
        if left:
            known &= ~np.isin(rows, left)
        rows, listens = rows[known], [r for r, one in zip(listens, known.tolist()) if one]
        slot_of = {(hour, weekday): (mixes_module.part_of(hour), mixes_module.days_of(weekday)) for hour in range(24) for weekday in range(7)}
        slots = list(dict.fromkeys(slot_of.values()))
        number = {when: slots.index(slot) for when, slot in slot_of.items()}
        clock = np.fromiter(((at, year * 12 + month - 1, number[hour, weekday], day) for at, (year, month, _, hour, weekday, day)
                             in ((r[AT], local(r[AT])) for r in listens)), "i8,i8,i8,i8", len(listens))
        when, month, slot, day = (clock[name] for name in clock.dtype.names)
        age = np.maximum(0, ordinal - day)
        inside = np.ones(len(rows), bool) if days is None else age <= days

        def plays(which):
            found, times = np.unique(rows[which], return_counts=True)
            return dict(zip(found.tolist(), times.astype(float).tolist()))

        window, lately, before = plays(inside), plays(inside & (age <= LATELY)), plays(inside & (age > LATELY))
        slots = {slots[n]: plays(inside & (slot == n)) for n in np.unique(slot[inside]).tolist()}
        months = {(n // 12, n % 12 + 1): plays(month == n) for n in np.unique(month).tolist()}
        found, first, times = np.unique(rows[::-1], return_index=True, return_counts=True)  # from the newest: when last
        count, last = dict(zip(found.tolist(), times.tolist())), dict(zip(found.tolist(), when[::-1][first].tolist()))
        for row, weight in skipped.items():
            less = 0.5 ** weight
            for into in (window, lately, before, *slots.values(), *months.values()):
                if row in into:
                    into[row] *= less
        return {"window": window, "lately": lately, "before": before, "slots": slots, "months": months, "count": count, "last": last}

    def _tempo(self, rows, weights=None):
        """The middle tempo of ``rows`` (beats a minute, one decimal), the heavier counting for more; None when fewer
        than three have one."""
        if self.model is None:
            return None
        ids = [self.sound.ids[row] for row in rows]
        tempos = self.store.tempos(ids, self.model)
        pairs = sorted((tempos[i], 1.0 if weights is None else float(w)) for i, w in zip(ids, weights if weights is not None else ids) if i in tempos)
        if len(pairs) < 3:
            return None
        half, run = sum(w for _, w in pairs) / 2, 0.0
        for bpm, w in pairs:
            run += w
            if run >= half:
                return round(float(bpm), 1)
        return round(float(pairs[-1][0]), 1)

    @staticmethod
    def _top(weights, most):
        rows = sorted(weights, key=lambda row: (-weights[row], row))[:most]
        return np.array(rows, int), np.array([weights[row] for row in rows], np.float32)

    # ---- made, and kept ----

    def make(self, user, tz=None, at=None, server=None, stretch=DEFAULT_RANGE, size=mixes_module.SIZE):
        """``user``'s Portal of ``stretch`` (a key of :data:`RANGES`) at ``at`` (now) on the clock of ``tz``:
        ``{"user", "at", "tz", "range", "days", "listens", "songs", "sides": [{…mix, "share", "tempo", "when": {"part",
        "days", "said"} | None, "x", "y"}], "heading": {"said", "tempo": [before, after], "energy": […], "mood": […],
        "mix"} | None, "then_now": [{"label", "year", "month", "tempo", "energy", "mood", "mix"}], "forgotten": mix |
        None, "times": [{"part", "days", "said", "hours", "share", "mix"}], "charts": [{"genre", "share", "mix"}],
        "map": {"points": [{"x", "y", "side", "id"}], "all": [x, y] | None, "now": [x, y] | None}}``. A mix is as
        :meth:`beats.mixes.Mixes.make` gives one, with its ``key`` and ``cover``."""
        if stretch not in RANGES:
            raise ValueError("range: " + ", ".join(RANGES))
        user = self.listens.who(user)
        at = int(at if at is not None else self.now())
        with self._lock:
            self.looked.pop(user, None)  # the last who looked is the last in it
            self.looked[user] = (tz, server, size)
            while len(self.looked) > LOOKED:
                del self.looked[next(iter(self.looked))]
        return self._answer(user, at, tz, server, self.listens._local(tz)(at)[5], self._made(user, tz, at, server, stretch, size))

    def ahead(self, default_tz=None, servers=(None,), listener=None):
        """Makes today's Portal of every stretch, and draws its covers, for each listener whose Portal was looked at,
        the way it was asked for; before any look, for ``listener`` (the one the page shows first; else the one with
        most listens) the way the page asks first. So a look at one waits for nothing (1.4.5: until then the first of
        the day, and the first after 500 more listens or a skipped song, waited one to six seconds on a big library).
        How many were made."""
        with self._lock:
            looked = list(self.looked.items())
        if not looked:
            first = listener if listener is not None and self.listens.count(listener) else next(iter(self.mixes.listeners()), None)
            looked = [(first, (default_tz, server, mixes_module.SIZE)) for server in servers] if first is not None else []
        made = 0
        for user, (tz, server, size) in looked:
            tz, at = tz or default_tz, int(self.now())
            for stretch in RANGES:
                try:
                    new = self._made(user, tz, at, server, stretch, size, only_new=True)
                    if new is not None:
                        made += 1
                        found = self._mixes_of(self._answer(user, at, tz, server, self.listens._local(tz)(at)[5], new))
                        self.mixes.covers_ahead(user, {"shelves": [{"mixes": found}]}, sizes=COVERS_LOOKED)
                except Exception:  # noqa: BLE001 - made when it's looked at, then; never stops the loop
                    _log.exception("The Portal of %s (%s) wasn't made ahead", user or "nobody", stretch)
        return made

    def _made(self, user, tz, at, server, stretch, size, only_new=False):
        """What ``user``'s Portal of ``stretch`` holds, made or kept. With ``only_new``, made if today's isn't there yet,
        and None when it is, whatever it was made from."""
        chosen = self.mixes.settings(user)
        size = max(mixes_module.A_FEW, min(100, int(chosen["size"] if chosen["size"] != mix_settings.SETTINGS["size"][0] else size)))
        self.sound._load()
        local = self.listens._local(tz)
        ordinal = local(at)[5]
        key = (user, tz, server, ordinal, stretch, size, mix_settings.signature(chosen))
        grown = lambda: (self.mixes._grown(user), self.listens.skip_count(user) if chosen["skips"] else 0)  # noqa: E731

        def kept():
            with self._lock:
                return self._kept.get(key) or (None, None)

        def make():
            with self._one:
                now = grown()
                was, answer = kept()
                if answer is None or was != now:
                    started = time.monotonic()
                    with self.sound.still():  # the same songs from its first step to its last, whatever is analysed meanwhile
                        answer = self._make(user, tz, at, server, stretch, size, local, ordinal, chosen)
                    with self._lock:
                        self._kept.pop(key, None)
                        self._kept[key] = (now, answer)
                        while len(self._kept) > KEPT:  # the one made the longest ago goes
                            del self._kept[next(iter(self._kept))]
                    _log.info("Portal for %s, %s: %d sides in %.1fs", user or "nobody", stretch, len(answer["sides"]), time.monotonic() - started)
            return answer

        was, answer = kept()
        if answer is None:
            return make()
        if only_new:
            return None
        if was != grown():
            if not self.behind:
                return make()
            self._make_again(key, make)
        return answer

    def _make_again(self, key, make):
        """Has ``make`` work in a thread, unless it's at it for ``key`` already."""
        with self._lock:
            if key in self._again:
                return
            self._again.add(key)

        def run():
            try:
                make()
            except Exception:  # noqa: BLE001 - the one there is stays, and the next look tries again
                _log.exception("A Portal wasn't made again; the one from before stays")
            finally:
                with self._lock:
                    self._again.discard(key)
        threading.Thread(target=run, name="portal-again", daemon=True).start()

    def _mixes_of(self, answer):
        """Every mix in ``answer``, wherever it is."""
        found = list(answer["sides"]) + [x["mix"] for x in answer["then_now"] + answer["times"] + answer["charts"]]
        if answer["heading"]:
            found.append(answer["heading"]["mix"])
        if answer["forgotten"]:
            found.append(answer["forgotten"])
        return found

    def _answer(self, user, at, tz, server, ordinal, kept):
        """``kept`` as it's given out: each mix with its key, kept playable, and where its cover is."""
        day = datetime.date.fromordinal(ordinal).isoformat()
        answer = {"user": user, "at": at, "tz": tz, **kept, "sides": [dict(s) for s in kept["sides"]],
                  "heading": kept["heading"] and dict(kept["heading"], mix=dict(kept["heading"]["mix"])),
                  "then_now": [dict(x, mix=dict(x["mix"])) for x in kept["then_now"]],
                  "forgotten": kept["forgotten"] and dict(kept["forgotten"]),
                  "times": [dict(x, mix=dict(x["mix"])) for x in kept["times"]],
                  "charts": [dict(x, mix=dict(x["mix"])) for x in kept["charts"]]}
        found = self._mixes_of(answer)
        for m in found:
            m.pop("signature", None)
            m["key"] = f"{day}-portal-{kept['range']}-{m['id']}" + (f"@{server}" if server else "")
            m["named"], m["covered"] = "sound", "beats"
            m["design"], m["cover_named"] = cover.design(cover.SHELVES["more"], m["songs"]), bool(cover.said(m["name"]))
        self.mixes._keep(user, {"shelves": [{"mixes": found}]})
        for m in found:
            design = m.pop("design")
            m["cover"] = "api/mixes/cover/" + urllib.parse.quote(m["key"], safe="") + "?" + urllib.parse.urlencode(
                {"user": user or "", "v": cover.version(design, m["name"])})
        return answer

    def _make(self, user, tz, at, server, stretch, size, local, ordinal, chosen):
        days = RANGES[stretch]
        mixes = self.mixes
        out = mixes._left_out(chosen)
        skipped = mixes._skipped(user, at, local, ordinal, chosen)
        tally = self._tally(user, at, server, local, ordinal, days, out, skipped)
        window = tally["window"]
        familiar, per_artist = chosen["familiar"] / 100, chosen["per_artist"]
        seed = lambda what: random.Random(int(hashlib.sha256(f"{user}|{ordinal}|portal|{stretch}|{what}".encode()).hexdigest()[:12], 16))  # noqa: E731
        stale = {row for row, when in tally["last"].items() if at - when < chosen["fresh_days"] * 86400}
        lately_played = {row: tally["last"][row] for row in stale}
        passed = {row for row, weight in skipped.items() if weight >= mixes_module.SKIP_OUT}
        stale |= passed
        fill = lambda *a, **k: mixes._fill(*a, familiar=k.pop("familiar", familiar), per_artist=per_artist, out=k.pop("out", out),  # noqa: E731
                                           lately=k.pop("lately", lately_played), **k)
        taken, used = set(), set()
        mask = self.sound._mask(server)
        answer = {"range": stretch, "days": days, "listens": int(sum(tally["count"].values())),
                  "songs": int(mask.sum()) if mask is not None else len(self.sound.ids),
                  "sides": [], "heading": None, "then_now": [], "forgotten": None, "times": [], "charts": [],
                  "map": {"points": [], "all": None, "now": None}}
        if len(window) < mixes_module.A_FEW:
            return answer

        # The map: the songs played most, flat, and what puts anything else on it.
        map_rows, _ = self._top(window, MAP_SONGS)
        points, place = flat(self.sound.matrix[map_rows])
        side_of = {}

        # Sides: the stretch's kinds of music.
        if len(window) >= mixes_module.ENOUGH:
            k = min(SIDES, len(window) // mixes_module.GROUP)
            found = mixes._grouped(window, MAP_SONGS, k, least=min(2, k, len(window) // mixes_module.KIND))
            # Every song of the stretch counts to a side, not only those the sides are found from: the rest go to the side
            # they sound most like, so the shares are of all the plays.
            whole = [set(map(int, own)) for own, _, _, _ in found]
            rest = np.array(sorted(set(window) - set().union(*whole)), int)
            if len(rest) and found:
                nearest = np.argmax(self.sound.matrix[rest] @ np.array([centre for _, _, centre, _ in found]).T, axis=1)
                for row, n in zip(rest, nearest):
                    whole[int(n)].add(int(row))
            plays = [sum(window[row] for row in rows) for rows in whole]
            total = max(1e-9, sum(window.values()))
            for n in sorted(range(len(found)), key=lambda n: (-plays[n], n)):  # the most played first
                (own, own_w, centre, reach), members = found[n], whole[n]
                picked = fill(centre, list(map(int, own)), stale, server, size, seed(f"side-{n}"), reach=reach)
                if len(picked) < mixes_module.A_FEW:
                    continue
                like = mixes._like(own[:60], own_w[:60])
                side = mixes._mix(f"side-{len(answer['sides']) + 1}", picked, "Like " + mixes_module._and(like["artists"]) + "." if like["artists"] else "",
                                  taken, like=like, used=used, turn=n + 1)
                slots = {slot: sum(w for row, w in rows.items() if row in members) for slot, rows in tally["slots"].items()}
                when = max(slots, key=lambda slot: (slots[slot], slot)) if any(slots.values()) else None
                x, y = place(centre)
                side.update(share=round(plays[n] / total, 3), tempo=self._tempo(own, own_w), x=x, y=y,
                            when=when and {"part": when[0], "days": when[1], "said": slot_name(*when)})
                for row in members:
                    side_of[row] = len(answer["sides"])
                answer["sides"].append(side)
        answer["map"]["points"] = [{"x": round(float(x), 4), "y": round(float(y), 4), "side": side_of.get(int(row), -1), "id": self.sound.ids[row]}
                                   for row, (x, y) in zip(map_rows, points)]

        # Heading: the last days against the stretch before them, and a mix one step further.
        lately, before = tally["lately"], tally["before"]  # with nothing earlier in the stretch, there's no move to tell
        middle_of = lambda weights: mixes._middle(*self._top(weights, mixes_module.SOUND_OF))[0]  # noqa: E731
        answer["map"]["all"] = list(place(middle_of(window)))
        if len(lately) >= mixes_module.A_FEW:
            now_centre, now_reach = mixes._middle(*self._top(lately, mixes_module.SOUND_OF))
            answer["map"]["now"] = list(place(now_centre))
            if len(before) >= mixes_module.A_FEW:
                then_centre = middle_of(before)
                facts = {}
                for name, weights in (("before", before), ("after", lately)):
                    rows, w = self._top(weights, mixes_module.SOUND_OF)
                    like = mixes._like(rows, w)
                    facts[name] = (self._tempo(rows, w), like["energy"], like["mood"])
                pairs = [[facts["before"][i], facts["after"][i]] for i in range(3)]
                target = unit(now_centre + STEP * (now_centre - then_centre))[0]
                known = {row for row, n in tally["count"].items() if n >= OFTEN} | passed
                own = [int(row) for row in self._top(lately, mixes_module.SOUND_OF)[0]]
                # No further off than the last days' own songs reach, from where the step lands: one kind of music
                # further on, not whatever else the library holds.
                reach = now_reach + 1.0 - float(target @ now_centre)
                picked = fill(target, own, known, server, size, seed("next"), familiar=NEXT_FAMILIAR, lately={}, reach=reach)
                if len(picked) >= mixes_module.A_FEW:
                    said = heading_words(*pairs)
                    mix = mixes._mix("next", picked, "One step further the way your listening has moved.", taken, name="Next steps")
                    mix["about"] = said + ", mostly new to you" if said != "Steady" else "More of where you are, mostly new to you"
                    answer["heading"] = {"said": said, "tempo": pairs[0], "energy": pairs[1], "mood": pairs[2], "mix": mix}

        # Then and now: this month, and the same month a year earlier (else the first month with enough in it).
        year, month = local(at)[0], local(at)[1]
        months = {ym: rows for ym, rows in tally["months"].items() if len(rows) >= mixes_module.A_FEW}
        then = (year - 1, month) if (year - 1, month) in months else min((ym for ym in months if ym < (year, month)), default=None)
        now_rows = months.get((year, month)) or (lately if len(lately) >= mixes_module.A_FEW else None)
        for which, ym, weights in (("then", then, months.get(then)), ("now", (year, month), now_rows)):
            if not weights or then is None:
                continue
            rows, w = self._top(weights, mixes_module.SOUND_OF)
            centre, reach = mixes._middle(rows, w)
            picked = fill(centre, list(map(int, rows)), passed, server, size, seed(which), familiar=0.7, reach=reach, lately={})
            if len(picked) < mixes_module.A_FEW:
                continue
            like = mixes._like(rows, w)
            # A month just begun has too little in it yet: the last days stand for now, and are called that.
            label = f"{MONTHS[ym[1] - 1]} {ym[0]}" if which == "then" or ym in months else f"The last {LATELY} days"
            mix = mixes._mix(which, picked, f"What you played in {label[0].lower() + label[1:] if label.startswith('The') else label}, and more like it.", taken, name=label, like=like)
            answer["then_now"].append({"label": label, "year": ym[0], "month": ym[1], "tempo": self._tempo(rows, w),
                                       "energy": like["energy"], "mood": like["mood"], "mix": mix})
        if len(answer["then_now"]) < 2:  # one alone compares nothing
            answer["then_now"] = []

        # Forgotten favourites: played often, and not for a long time.
        forgotten_days = chosen["forgotten_days"]
        forgotten = sorted((row for row, n in tally["count"].items() if n >= OFTEN and at - tally["last"][row] > forgotten_days * 86400),
                           key=lambda row: (-tally["count"][row], row))[:size * 3]
        if len(forgotten) >= mixes_module.A_FEW:
            rng = seed("forgotten")
            some = sorted(rng.sample(forgotten, min(len(forgotten), size)), key=forgotten.index)
            picked = self.sound._pick([(row, 0.0) for row in some], size, per_artist=per_artist + 1)
            if len(picked) >= mixes_module.A_FEW:
                mix = mixes._mix("forgotten", [(row, True) for row, _ in picked],
                                 f"Songs you played a lot, and not for {mixes_module._span(forgotten_days)}.", taken, name="Forgotten favourites")
                mix["about"] = "Played a lot, then left alone"
                answer["forgotten"] = mix

        # Your times: the parts of the week listened in most.
        all_plays = max(1e-9, sum(window.values()))
        busiest = sorted(((sum(rows.values()), slot) for slot, rows in tally["slots"].items() if len(rows) >= mixes_module.ENOUGH), reverse=True)[:TIMES]
        for plays, slot in busiest:
            rows, w = self._top(tally["slots"][slot], mixes_module.SOUND_OF)
            centre, reach = mixes._middle(rows, w)
            picked = fill(centre, list(map(int, rows)), stale, server, size, seed(f"time-{slot[0]}-{slot[1]}"), reach=reach)
            if len(picked) < mixes_module.A_FEW:
                continue
            name = slot_name(*slot)
            mix = mixes._mix(f"time-{slot[0]}-{slot[1]}", picked, f"What you play on {name[0].lower() + name[1:]}, and more like it.", taken, name=name)
            answer["times"].append({"part": slot[0], "days": slot[1], "said": name, "hours": mixes_module.hours(slot[0]),
                                    "share": round(plays / all_plays, 3), "mix": mix})

        # Play from your charts: the genres played most, each nearest the listener's own sound.
        answer["charts"] = self._charts(window, fill, stale, server, size, seed, taken, out)
        return answer

    def _genre_of(self, rows):
        """``{row: its first genre by its sound}`` (the part after the family: "House"), for those that have one."""
        id_of = {row: self.sound.ids[row] for row in rows}
        heard = self.listens.heard_styles(id_of.values())
        return {row: heard[i].partition("---")[2] or heard[i] for row, i in id_of.items() if i in heard}

    def _charts(self, window, fill, stale, server, size, seed, taken, out):
        genre_of = self._genre_of(window)
        plays = {}
        for row, genre in genre_of.items():
            plays[genre] = plays.get(genre, 0.0) + window[row]
        total = max(1e-9, sum(window.values()))
        charts = []
        for genre, heard in sorted(plays.items(), key=lambda kv: (-kv[1], kv[0]))[:CHARTS]:
            own = {row: window[row] for row, g in genre_of.items() if g == genre}
            if len(own) < mixes_module.A_FEW:
                continue
            rows, w = self._top(own, mixes_module.SOUND_OF)
            centre, _ = self.mixes._middle(rows, w)
            around = [row for row, _ in self.sound.near(centre, server, wanted=min(len(self.sound.ids), size * 8 + 50))]
            same = {row for row, g in self._genre_of(around).items() if g == genre} | set(own)
            picked = fill(centre, list(map(int, rows)), stale, server, size, seed(f"chart-{genre}"), out=lambda row, same=same: row not in same or out(row))
            if len(picked) < mixes_module.A_FEW:
                continue
            slug = "".join(c if c.isalnum() else "-" for c in genre.lower()).strip("-")
            mix = self.mixes._mix(f"chart-{slug}", picked, f"The {genre} nearest what you play.", taken, name=f"{genre}, your way")
            charts.append({"genre": genre, "share": round(heard / total, 3), "mix": mix})
        return charts
