"""What songs sound like, and what's found from it (0.25: Siansa Beats as Siansa's only companion):
songs like a song, a path from one song to another, a blend of songs, moods, "your sound", similar albums and artists.

Every song has a vector from AudioMuse-AI's first model (MusiCNN, 200 numbers) that says how it sounds: two songs sound
alike when their vectors point the same way (cosine distance, AudioMuse-AI's default). The vectors come from
AudioMuse-AI's own export for apps (:mod:`beats.audiomuse`, ``/api/sync``), so nothing is analysed twice, and are kept
in the ``sound`` table by this service's song ids: the answers are given in the ids of whichever server the app plays
from.

All of them in memory are a matrix (46,000 songs: 37 MB), and a search is one multiplication over it (a few
milliseconds), so no index is built or kept. They're read whole once; after that, only the songs whose sound was kept
since (1.4.5: every song analysed had all of them read again at the next ask, and the lists of similar albums and
artists made anew, for as long as an analysis ran).

The answers follow AudioMuse-AI's (so the app reads them the same, and can be compared with it), with its defaults:

- **like a song**: the nearest songs, without the song itself or another copy or version of it (same title and
  artist, the title without "(Live)", "(Remastered)" and the like: :func:`beats.similarity.song_title`), without
  songs that are the same recording again (closer than :data:`SAME_RECORDING` to the song or one already in the
  answer), at most
  :data:`PER_ARTIST` by one artist; with ``same_mood``, only songs whose mood (danceable, aggressive, happy, party,
  relaxed, sad) is within :data:`MOOD_APART` of the song's;
- **a path**: the line between the two songs in steps; at each step the nearest song not used yet;
- **a blend** ("alchemy"): the songs nearest each song to blend, in turns, leaving out those within
  :data:`AWAY` of a song to avoid;
- **a mood**: the songs nearest one of AudioMuse-AI's mood centres (``mood_centroids.json``, its file);
- **your sound**: the songs nearest the average of the songs given (the most played).
"""

import collections
import contextlib
import functools
import json
import os
import threading
import time

import numpy as np

from . import log, similarity

_log = log.get("sound")

DIMENSIONS = 200
WORD_DIMENSIONS = 512  # CLAP's: the vector a description in words is compared with (beats.words)
KINDS = {"musicnn": DIMENSIONS, "clap": WORD_DIMENSIONS}  # the vectors kept for each song (the store's columns)
PER_ARTIST = 3  # AudioMuse-AI's MAX_SONGS_PER_ARTIST
SAME_RECORDING = 0.01  # its DUPLICATE_DISTANCE_THRESHOLD_COSINE
MOOD_APART = 0.15  # its MOOD_SIMILARITY_THRESHOLD
AWAY = 0.2  # its ALCHEMY_SUBTRACT_DISTANCE_ANGULAR
MOODS = ("danceable", "aggressive", "happy", "party", "relaxed", "sad")  # its OTHER_FEATURE_LABELS
MOST = 200  # the most songs one answer holds
MASK_SECONDS = 60  # how long "which songs a server has" is kept: libraries are read again now and then
MANY = 5000  # when the sound of more songs than this is new, all are read again: as quick
REGROUP = 600  # seconds between groupings of the albums and artists while songs already known are heard again
CENTRES = os.path.join(os.path.dirname(__file__), "mood_centroids.json")


class Unknown(Exception):
    """A song (or mood) asked about isn't known here, or its sound isn't."""


def pairs(text):
    """``"rock:0.61,pop:0.2"`` (how AudioMuse-AI writes moods and genres) as ``{"rock": 0.61, "pop": 0.2}``."""
    out = {}
    for part in str(text or "").split(","):
        name, _, value = part.rpartition(":")
        try:
            if name.strip():
                out[name.strip()] = float(value)
        except ValueError:
            pass
    return out


def unit(matrix):
    """Each row at length one (a row of nothing stays nothing), so a product of two rows is their cosine."""
    matrix = np.asarray(matrix, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix[None, :]
    lengths = np.linalg.norm(matrix, axis=1, keepdims=True)
    lengths[lengths == 0] = 1.0
    return matrix / lengths


class Songs:
    """The songs with one kind of vector (``width`` numbers), as they were at one moment: never changed, a newer one
    takes its place (:meth:`after`). A song keeps its row in the ones after it for as long as no song goes (``line``
    is the same then), so a row found in one is the same song in the next."""

    def __init__(self, width, whole=True):
        self.width, self.whole = width, whole  # whole: with what similar music and the mixes need besides
        self.ids, self.rows, self.index = [], [], {}  # their ids, what's said of them, and the row of each id
        self.matrix = np.zeros((0, width), np.float32)  # their vectors at length one: a product of two is their cosine
        self.raw = np.zeros((0, width if whole else 0), np.float32)  # as they came: an album's sound is its songs' together
        self.moods = np.zeros((0, len(MOODS) if whole else 0), np.float32)
        self.masks = {}  # server -> (when it was read, which rows the server has)
        self.line, self.touched = object(), 0  # touched: how often a song already in had its vector or name changed

    def after(self, found, names=None):
        """These songs with ``found`` in (rows of :meth:`beats.store.Store.sound_vectors`): one already here in its own
        row, the others after the last. ``names``: every song's (:meth:`beats.store.Store.song_names`), when a library
        was read since."""
        found = [r for r in found if r["vector"] and len(r["vector"]) == self.width * 4]
        out = Songs(self.width, self.whole)
        out.ids, out.rows, out.index, out.masks = list(self.ids), list(self.rows), dict(self.index), dict(self.masks)
        at = np.zeros(len(found), int)
        for n, r in enumerate(found):
            row = out.index.get(r["song_id"])
            if row is None:
                row = out.index[r["song_id"]] = len(out.ids)
                out.ids.append(r["song_id"])
                out.rows.append(None)
            out.rows[row] = {k: r[k] for k in ("song_id", "title", "artist", "album", "album_artist")}
            at[n] = row
        touched = bool((at < len(self.ids)).any())
        for row, r in enumerate(out.rows) if names is not None else ():
            name = names.get(r["song_id"])
            if name is not None and name != (r["title"], r["artist"], r["album"]):
                out.rows[row], touched = dict(r, title=name[0], artist=name[1], album=name[2]), True

        def with_new(before, new):
            whole = np.empty((len(out.ids), before.shape[1]), np.float32)
            whole[:len(before)] = before
            whole[at] = new
            return whole
        raw = np.nan_to_num(np.frombuffer(b"".join(r["vector"] for r in found), dtype=np.float32).reshape(-1, self.width))
        out.matrix = with_new(self.matrix, unit(raw))
        if self.whole:
            feelings = [pairs(r["other"]) for r in found]
            out.raw = with_new(self.raw, raw)
            out.moods = with_new(self.moods, np.array([[f.get(m, 0.0) for m in MOODS] for f in feelings], np.float32).reshape(-1, len(MOODS)))
        out.line, out.touched = self.line, self.touched + touched
        return out


# The albums and artists of a server's songs (beats.similarity.Groups): the Songs' line and touched they were made
# from, how many of its rows, which of them the server had, and when.
Grouped = collections.namedtuple("Grouped", "albums artists line touched rows mask at")


def _steady(work):
    """For what's asked of :class:`Sound`: all of it is worked out on the same songs, however many are analysed
    meanwhile."""
    @functools.wraps(work)
    def run(self, *args, **kwargs):
        with self.still():
            return work(self, *args, **kwargs)
    return run


class Sound:
    def __init__(self, store, centres=CENTRES):
        self.store = store
        self._kept = {}  # the kind of vector -> (its Songs, the store's (sound_changes, library_changes) they're of)
        self._reading = {kind: threading.Lock() for kind in KINDS}
        self._held = threading.local()  # .songs: the ones this thread is at work on (still)
        self._none = Songs(DIMENSIONS)
        self._groups, self._groups_lock = {}, threading.Lock()  # server (None: every song) -> its Grouped
        self._regrouping = set()  # the servers whose albums and artists are being grouped again
        self._centres_file, self._centres = centres, None

    # ---- the songs in memory ----

    def _read(self, kind):
        """The songs with that ``kind`` of vector as they are now, a :class:`Songs`. While another thread reads what's
        new, the ones from before are given: only the very first ask waits for them all."""
        kept = self._kept.get(kind)
        if kept is not None and kept[1] == (self.store.sound_changes, self.store.library_changes):
            return kept[0]
        if not self._reading[kind].acquire(blocking=kept is None):
            return kept[0]
        try:
            kept, now = self._kept.get(kind), (self.store.sound_changes, self.store.library_changes)
            if kept is not None and kept[1] == now:  # read while this thread waited
                return kept[0]
            songs = self._since(kind, *kept) if kept is not None else None
            if songs is None:
                songs = Songs(KINDS[kind], kind == "musicnn").after(self.store.sound_vectors(kind))
                _log.info("The %s of %d songs is in memory", "sound" if kind == "musicnn" else "vector for the search by words", len(songs.ids))
            self._kept[kind] = songs, now
            return songs
        finally:
            self._reading[kind].release()

    def _since(self, kind, songs, seen):
        """``songs`` with what was kept since the store's changes ``seen``; None when they're to be read whole."""
        changed = self.store.sound_since(seen[0])
        if changed is None or len(changed) > MANY:
            return None
        found = self.store.sound_vectors(kind, changed) if changed else []
        have = {r["song_id"] for r in found}
        if any(song_id in songs.index and song_id not in have for song_id in changed):  # a song without its vector now
            return None
        return songs.after(found, self.store.song_names() if self.store.library_changes != seen[1] else None)

    def _load(self):
        """The songs as they are now; within :meth:`still`, as they were when it began."""
        held = getattr(self._held, "songs", None)
        return held if held is not None else self._read("musicnn")

    @contextlib.contextmanager
    def still(self):
        """Within it this thread sees the songs as they are now, however long it's at work: a mix finds its songs by
        their rows, one step after the other."""
        before = getattr(self._held, "songs", None)
        self._held.songs = before if before is not None else self._load()
        try:
            yield self._held.songs
        finally:
            self._held.songs = before

    @property
    def songs(self):
        """The songs this thread is at work on, else the last ones read."""
        held = getattr(self._held, "songs", None)
        return held if held is not None else self._kept.get("musicnn", (self._none,))[0]

    ids = property(lambda self: self.songs.ids)
    rows = property(lambda self: self.songs.rows)
    index = property(lambda self: self.songs.index)
    matrix = property(lambda self: self.songs.matrix)
    moods = property(lambda self: self.songs.moods)

    def count(self):
        return len(self._load().ids)

    def _mask(self, server, songs=None):
        """Which rows ``server`` has (all of them without one), of ``songs`` (else the ones with their sound)."""
        if server is None:
            return None
        songs = songs or self._load()
        at, mask = songs.masks.get(server, (0.0, None))
        if mask is None or time.monotonic() - at > MASK_SECONDS:
            at, mask = time.monotonic(), np.zeros(0, bool)
        if len(mask) < len(songs.ids):  # read anew, or for the songs that came since
            new = songs.ids[len(mask):]
            have = self.store.server_song_ids(server, new if len(new) <= MANY else None)
            mask = np.concatenate([mask, np.array([song_id in have for song_id in new], bool)])
            songs.masks[server] = at, mask
        return mask

    def _vector(self, song_id):
        songs = self._load()
        at = songs.index.get(song_id)
        if at is None:
            raise Unknown(f"The sound of {song_id} isn't known yet")
        return songs.matrix[at]

    # ---- finding ----

    @_steady
    def near(self, vector, server=None, wanted=MOST):
        """The rows nearest ``vector``, nearest first, as ``[(row, distance)]`` (cosine distance: 0 the same)."""
        songs = self._load()
        if not songs.ids:
            return []
        scores = songs.matrix @ unit(vector)[0]
        mask = self._mask(server)
        if mask is not None:
            scores = np.where(mask, scores, -np.inf)
        wanted = min(wanted, len(songs.ids))
        top = np.argpartition(-scores, wanted - 1)[:wanted]
        top = top[np.argsort(-scores[top], kind="stable")]
        return [(int(i), float(1.0 - scores[i])) for i in top if np.isfinite(scores[i])]

    def _pick(self, found, n, taken=(), per_artist=PER_ARTIST, mood_of=None, away=None, asked=None, with_them=()):
        """From ``found`` (``[(row, distance)]``, nearest first) the first ``n`` that make a varied answer: no song
        twice (by title and artist, nor one of ``taken``'s), no recording again, at most ``per_artist`` by one artist;
        with ``mood_of`` (a row), only songs in its mood; with ``away`` (vectors), none near one of them; with ``asked``
        (vectors), none that is the same recording as one of them. ``with_them`` (rows of ``taken``) are songs these
        join in one answer: their artists count towards ``per_artist`` too, and none is the same recording as one of them."""
        signatures = {self._signature(i) for i in taken}
        artists, picked = {}, []
        joined = [int(row) for row in with_them]
        for row in joined:
            artist = self._signature(row)[1]
            artists[artist] = artists.get(artist, 0) + 1
        for row, distance in found:
            if len(picked) >= n:
                break
            if row in taken:
                continue
            signature = self._signature(row)
            if signature in signatures:
                continue
            if (joined or picked) and 1.0 - float((self.matrix[joined + [r for r, _ in picked]] @ self.matrix[row]).max()) < SAME_RECORDING:
                continue
            # The same recording as the song asked about, under another title ("Aozora (Remastered)" for "Aozora").
            if asked is not None and len(asked) and 1.0 - float((asked @ self.matrix[row]).max()) < SAME_RECORDING:
                continue
            artist = signature[1]
            if per_artist and artists.get(artist, 0) >= per_artist:
                continue
            if mood_of is not None and float(np.abs(self.moods[row] - self.moods[mood_of]).mean()) > MOOD_APART:
                continue
            if away is not None and len(away) and float((away @ self.matrix[row]).max()) > 1.0 - AWAY:
                continue
            signatures.add(signature)
            artists[artist] = artists.get(artist, 0) + 1
            picked.append((row, distance))
        return picked

    def _signature(self, row):
        r = self.rows[row]
        return (similarity.song_title(r["title"]), similarity.norm(r["artist"]))

    def _songs(self, picked):
        """An answer's songs, as AudioMuse-AI gives them (``item_id`` is this service's id: the caller turns it into
        the server's)."""
        return [{"item_id": self.rows[row]["song_id"], "title": self.rows[row]["title"] or "",
                 "author": self.rows[row]["artist"] or "", "album": self.rows[row]["album"] or "",
                 "distance": round(max(0.0, distance), 6)} for row, distance in picked]

    # ---- what's asked ----

    @_steady
    def similar(self, song_id, n=50, same_mood=False, server=None):
        """Songs that sound like ``song_id``."""
        vector = self._vector(song_id)
        here = self.index[song_id]
        n = max(1, min(MOST, int(n)))
        found = self.near(vector, server, wanted=min(len(self.ids), n * 8 + 50))
        return self._songs(self._pick(found, n, taken={here}, mood_of=here if same_mood else None,
                                      asked=self.matrix[[here]]))

    @_steady
    def around(self, vector, n=50, server=None):
        """Songs nearest a point in the sound (a mood's centre, an average)."""
        n = max(1, min(MOST, int(n)))
        return self._songs(self._pick(self.near(vector, server, wanted=n * 8 + 50), n))

    @_steady
    def path(self, start, end, length=25, server=None):
        """``length`` songs from ``start`` to ``end``, both counted; each a song id, or a vector (a mood's centre)."""
        self._load()
        length = max(2, min(MOST, int(length)))

        def end_of(what):
            if isinstance(what, str):
                return self._vector(what), self.index[what]
            return unit(what)[0], None

        (a, a_row), (b, b_row) = end_of(start), end_of(end)
        taken = {r for r in (a_row, b_row) if r is not None}
        signatures_of_ends = set(taken)
        steps = length - len(taken)
        middle, artists = [], {}
        for row in taken:
            artists[self._signature(row)[1]] = 1
        for step in range(1, steps + 1):
            point = a + (b - a) * (step / (steps + 1))
            found = self.near(point, server, wanted=60 + len(taken) + len(middle))
            used = signatures_of_ends | {r for r, _ in middle}
            pick = None
            signatures = {self._signature(r) for r in used}
            for row, distance in found:
                signature = self._signature(row)
                if row in used or signature in signatures or artists.get(signature[1], 0) >= PER_ARTIST:
                    continue
                pick = (row, distance)
                break
            if pick is None:  # a small library: the artists' limit is let go before the path is cut short
                pick = next(((r, d) for r, d in found if r not in used and self._signature(r) not in signatures), None)
            if pick is None:
                break
            middle.append(pick)
            artists[self._signature(pick[0])[1]] = artists.get(self._signature(pick[0])[1], 0) + 1
        out = ([(a_row, 0.0)] if a_row is not None else []) + middle + ([(b_row, 0.0)] if b_row is not None else [])
        return self._songs(out)

    @_steady
    def blend(self, add, avoid=(), n=50, server=None):
        """Songs nearest each of ``add`` (song ids) in turns, without any near one of ``avoid``."""
        self._load()
        add = [s for s in dict.fromkeys(add) if s in self.index]
        if not add:
            raise Unknown("The sound of none of those songs is known yet")
        n = max(1, min(MOST, int(n)))
        seeds = {self.index[s] for s in add} | {self.index[s] for s in avoid if s in self.index}
        away = self.matrix[[self.index[s] for s in avoid if s in self.index]] if avoid else None
        # One list for each song to blend; their songs are then taken in turns, so each has its share.
        lists = [self._pick(self.near(self.matrix[self.index[s]], server, wanted=n * 6 + 50), n, taken=seeds,
                            per_artist=0, away=away) for s in add]
        merged, seen, signatures, artists = [], set(seeds), set(), {}
        for turn in range(max((len(l) for l in lists), default=0)):
            for found in lists:
                if turn >= len(found) or len(merged) >= n:
                    continue
                row, distance = found[turn]
                signature = self._signature(row)
                if row in seen or signature in signatures or artists.get(signature[1], 0) >= PER_ARTIST:
                    continue
                seen.add(row)
                signatures.add(signature)
                artists[signature[1]] = artists.get(signature[1], 0) + 1
                merged.append((row, distance))
        merged.sort(key=lambda found: found[1])
        return self._songs(merged)

    @_steady
    def yours(self, song_ids, n=50, server=None):
        """"Your sound": songs nearest the average of ``song_ids`` (the most played, the most played first, which
        count for more), the songs themselves among them."""
        self._load()
        rows = [self.index[s] for s in dict.fromkeys(song_ids) if s in self.index]
        if not rows:
            raise Unknown("The sound of none of your most played songs is known yet")
        weights = np.linspace(1.0, 0.5, len(rows), dtype=np.float32)[:, None]
        return self.around((self.matrix[rows] * weights).sum(axis=0), n, server)

    # ---- by words (the vector comes from beats.words) ----

    def word_count(self):
        return len(self._read("clap").ids)

    def described(self, vector, n=50, server=None):
        """The songs nearest ``vector`` (a description, from :meth:`beats.words.Words.embed`), as AudioMuse-AI's text
        search gives them: ``{"item_id", "title", "author", "album", "similarity"}``, the most alike first, no song
        twice (by title and artist), the same recording never twice, at most :data:`PER_ARTIST` by one artist (none
        of that limit from 1000 songs up, as AudioMuse-AI)."""
        songs = self._read("clap")
        ids, rows, matrix = songs.ids, songs.rows, songs.matrix
        if not ids:
            return []
        n = max(1, int(n))
        scores = matrix @ unit(vector)[0]
        mask = self._mask(server, songs)
        if mask is not None:
            scores = np.where(mask, scores, -np.inf)
        wanted = min(len(ids), n * 8 + 50)
        top = np.argpartition(-scores, wanted - 1)[:wanted]
        top = top[np.argsort(-scores[top], kind="stable")]
        per_artist = 0 if n >= 1000 else PER_ARTIST
        picked, signatures, artists = [], set(), {}
        for i in top:
            if len(picked) >= n or not np.isfinite(scores[i]):
                break
            signature = (similarity.song_title(rows[i]["title"]), similarity.norm(rows[i]["artist"]))
            if signature in signatures or (per_artist and artists.get(signature[1], 0) >= per_artist):
                continue
            if picked and 1.0 - float((matrix[picked] @ matrix[i]).max()) < SAME_RECORDING:
                continue
            signatures.add(signature)
            artists[signature[1]] = artists.get(signature[1], 0) + 1
            picked.append(int(i))
        return [{"item_id": rows[i]["song_id"], "title": rows[i]["title"] or "", "author": rows[i]["artist"] or "",
                 "album": rows[i]["album"] or "", "similarity": round(float(scores[i]), 6)} for i in picked]

    @_steady
    def worded(self, vector, wanted=MOST, server=None):
        """The songs nearest ``vector`` (a description, from :meth:`beats.words.Words.embed`) whose sound is known too,
        by their rows of the sound's matrix: ``[(row, distance)]``, the nearest the words first (cosine distance). For
        what picks among them by those rows, as a mix does (:meth:`beats.mixes.Mixes.pick`); :meth:`described` is the
        search's own answer."""
        songs = self._read("clap")
        if not songs.ids:
            return []
        scores = songs.matrix @ unit(vector)[0]
        mask = self._mask(server, songs)
        if mask is not None:
            scores = np.where(mask, scores, -np.inf)
        index, found = self.index, []
        if wanted < 1:
            return found
        # The nearest only, not the whole library sorted: twice as many as wanted, for the few whose sound isn't known.
        most = min(len(songs.ids), wanted * 2 + 50)
        top = np.argpartition(-scores, most - 1)[:most]
        for i in top[np.argsort(-scores[top], kind="stable")]:
            if len(found) >= wanted or not np.isfinite(scores[i]):
                break
            row = index.get(songs.ids[i])
            if row is not None:
                found.append((int(row), float(1.0 - scores[i])))
        return found

    # ---- moods ----

    def centres(self):
        """AudioMuse-AI's mood centres: ``{mood: [{"centroid": vector, "top_tags": {tag: share}, …}]}``."""
        if self._centres is None:
            try:
                with open(self._centres_file, encoding="utf-8") as f:
                    self._centres = {mood: info.get("centroids") or [] for mood, info in json.load(f).items()}
            except (OSError, ValueError) as e:
                _log.warning("The mood centres couldn't be read: %s", e)
                self._centres = {}
        return self._centres

    def centre_list(self):
        """The centres as AudioMuse-AI lists them, without their vectors."""
        return {mood: [{"index": i, "top_tags": [t for t, _ in sorted((c.get("top_tags") or {}).items(),
                                                                       key=lambda tag: -tag[1])[:5]],
                        "n_songs": c.get("n_songs", 0), "mood_score": c.get("mood_score", 0),
                        "cluster_id": c.get("cluster_id", i)} for i, c in enumerate(centres)]
                for mood, centres in self.centres().items()}

    def centre(self, mood, index=None):
        """One mood centre's vector; without ``index``, the average of the mood's (a path's end)."""
        centres = self.centres().get(str(mood or "").lower())
        if not centres:
            raise Unknown(f"Unknown mood '{mood}': one of {', '.join(self.centres()) or 'none'}")
        if index is None:
            return np.mean(unit([c["centroid"] for c in centres]), axis=0)
        if not 0 <= index < len(centres):
            raise Unknown(f"Mood '{mood}' has centres 0 to {len(centres) - 1}")
        return np.array(centres[index]["centroid"], np.float32)

    def mood(self, mood, index, n=50, server=None):
        return self.around(self.centre(mood, index), n, server)

    # ---- albums and artists ----

    def _grouped(self, server=None):
        """The albums and artists of ``server``'s songs (of every song without one), a :data:`Grouped`. Each server has
        its own: the albums like one of a server's are found among that server's, not among every server's and then
        thinned out (a children's album on the Kids login was answered with the main login's albums, and with few or
        none once those were left out).

        A song analysed since is counted in there and then. When more changed (songs went, or moved to or from the
        server; or songs already in were heard again or named otherwise, every :data:`REGROUP` seconds at most), they're
        grouped whole again behind the answer, which has the ones from before."""
        songs, mask = self._load(), self._mask(server)
        with self._groups_lock:
            kept = self._groups.get(server)
            if kept is None:
                kept = self._groups[server] = self._group(songs, mask)
            elif kept.line is songs.line and kept.rows < len(songs.ids):
                kept = self._groups[server] = self._group(songs, mask, kept)
            moved = kept.line is not songs.line or (mask is not None and not np.array_equal(kept.mask[:len(mask)], mask[:len(kept.mask)]))
            if (moved or (kept.touched != songs.touched and time.monotonic() - kept.at > REGROUP)) and server not in self._regrouping:
                self._regrouping.add(server)
                threading.Thread(target=self._regroup, args=(server,), name="sound-groups", daemon=True).start()
        return kept

    @staticmethod
    def _group(songs, mask, before=None):
        """``songs`` (those ``mask`` has) in albums and artists; ``before``: the ones there are, for the songs after
        theirs to be counted in."""
        first = before.rows if before else 0
        rows = songs.rows[first:]
        if mask is not None:
            rows = [r if there else None for r, there in zip(rows, mask[first:])]
        albums, artists = similarity.named(rows)
        vectors = songs.raw[first:]
        if before:
            return before._replace(albums=before.albums.with_songs(albums, vectors), artists=before.artists.with_songs(artists, vectors),
                                   rows=len(songs.ids), mask=None if mask is None else np.concatenate([before.mask, mask[first:]]))
        return Grouped(similarity.Groups().with_songs(albums, vectors), similarity.Groups().with_songs(artists, vectors),
                       songs.line, songs.touched, len(songs.ids), mask, time.monotonic())

    def _regroup(self, server):
        try:
            with self.still() as songs:
                grouped = self._group(songs, self._mask(server))
            with self._groups_lock:
                self._groups[server] = grouped
        except Exception:  # the ones from before stay, and the next ask tries again
            _log.exception("Grouping the albums and artists again went wrong")
        finally:
            self._regrouping.discard(server)

    @_steady
    def similar_albums(self, song_id, server=None):
        """``(name, artist, [{album, artist, track_id, score}])`` of the albums like ``song_id``'s, among
        ``server``'s."""
        songs = self._load()
        at = songs.index.get(song_id)
        if at is None or not songs.rows[at]["album"]:
            raise Unknown("The sound of this song or its album isn't known yet")
        albums, r = self._grouped(server).albums, songs.rows[at]
        key = similarity.album_key(similarity.artist_of(r["album_artist"], r["artist"]), r["album"])
        name, artist = albums.about[albums.at[key]][:2] if key in albums.at else (r["album"], r["artist"])
        return name, artist, similarity.albums_like(albums, key)

    @_steady
    def similar_artists(self, song_id=None, artist=None, server=None):
        """``(name, [{artist, track_id, score}])`` of the artists like ``song_id``'s, or like ``artist`` by name,
        among ``server``'s."""
        songs = self._load()
        if song_id:
            at = songs.index.get(song_id)
            if at is None:
                raise Unknown("The sound of this song isn't known yet")
            artist = (songs.rows[at]["artist"] or songs.rows[at]["album_artist"] or "").strip()
        if not artist:
            raise Unknown("A song or an artist is needed")
        return artist, similarity.artists_like(self._grouped(server).artists, artist)
