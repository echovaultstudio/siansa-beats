"""Similar albums and artists from AudioMuse-AI's sound analysis.

Every analysed song has a MusiCNN embedding (a vector describing how it sounds). An album's sound is the
average direction of its songs' vectors, and so is an artist's; two albums (or artists) are similar when
those directions are close (cosine similarity).

The lists are kept varied: an album list holds at most :data:`PER_ARTIST` albums by one artist, and other
editions of the same album (deluxe, remaster, …) are left out. Only plain numpy is used.

:class:`Groups` holds the directions of all albums, or all artists, and answers for the one that's asked about. (Until
1.4.5 the lists of every album and artist were made at the first ask after each analysed song: seconds each time, for
one list.)
"""

import re

import numpy as np

LIMIT = 20
PER_ARTIST = 2

_EDITION = re.compile(
    r"\s*[\(\[][^\)\]]*(deluxe|remaster|edition|expanded|anniversary|bonus|version|mono|stereo|live)"
    r"[^\)\]]*[\)\]]\s*$",
    re.IGNORECASE,
)


# What tells versions of one song apart in its title (Siansa Beats 0.73.0, Siansa issue #1516): "(Live)", "[Live at
# Wembley]", "- Live", "(2011 Remaster)", "(Acoustic)", "(Demo)", "(Radio Edit)", "(Album Version)", "(Mono)". A remix
# stays its own song: it sounds another way.
_VERSION_WORDS = r"\b(live|remaster(ed)?|acoustic|demo|unplugged|session|version|edit|mono|stereo|take|explicit|clean)\b"
_SONG_VERSION = re.compile(r"\s*[\(\[][^\)\]]*" + _VERSION_WORDS + r"[^\)\]]*[\)\]]\s*$", re.IGNORECASE)
_SONG_VERSION_DASH = re.compile(r"\s+[-\u2013\u2014]\s+[^-\u2013\u2014]*" + _VERSION_WORDS + r"[^-\u2013\u2014]*$", re.IGNORECASE)


def song_title(title):
    """A song's title without what tells its versions apart, so "Aozora (Live)", "Aozora - Live at Wembley" and
    "Aozora (2011 Remaster)" are the same song as "Aozora"."""
    title = str(title or "")
    while True:
        stripped = _SONG_VERSION_DASH.sub("", _SONG_VERSION.sub("", title))
        if stripped == title or not stripped.strip():
            return norm(title)
        title = stripped


def norm(text):
    """Lower case, single spaces: how names are compared."""
    return " ".join(str(text or "").casefold().split())


def base_title(album):
    """An album title without edition notes at the end, so editions of one album match."""
    title = str(album or "")
    while True:
        stripped = _EDITION.sub("", title)
        if stripped == title:
            return norm(title)
        title = stripped


def artist_of(album_artist, author):
    return (album_artist or author or "").strip()


def album_key(artist, album):
    return f"{norm(artist)}\x1f{norm(album)}"


def named(rows):
    """``(albums, artists)``: for each of ``rows`` (songs: ``{"song_id", "album", "album_artist", "artist"}``, or None
    for one that doesn't count) the album and the artist it counts for, each ``(key, name, artist, song id)``, or None
    without one."""
    albums, artists, same = [], [], {}

    def plain(text):  # an artist's name is read once, not with each of their songs
        got = same.get(text)
        if got is None:
            got = same[text] = norm(text)
        return got

    for r in rows:
        artist = artist_of(r["album_artist"], r["artist"]) if r else None
        if not artist:
            albums.append(None)
            artists.append(None)
            continue
        albums.append((f"{plain(artist)}\x1f{plain(r['album'])}", r["album"], artist, r["song_id"]) if r["album"] else None)
        # Songs count for the artist who performs them, which on a compilation is not the album artist.
        performer = (r["artist"] or r["album_artist"] or "").strip()
        artists.append((plain(performer), performer, performer, r["song_id"]))
    return albums, artists


class Groups:
    """All the albums, or all the artists, of some songs: each one's name, its artist, one of its songs (so the app can
    find it on its own server) and which way its songs' vectors point together. Never changed: :meth:`with_songs` gives
    another, with more songs in."""

    def __init__(self):
        self.at, self.about = {}, []  # its key -> its row; of each row, (name, artist, song id)
        self.sums = None  # each row's songs' vectors, added up
        self.ways = None  # the sums at length one: a product of two is how alike they are
        self.known = None  # the rows whose songs say anything (vectors of nothing point nowhere)

    def with_songs(self, songs, vectors):
        """These groups with ``songs`` counted in too: for each its group (as :func:`named` gives it, or None), beside
        its vector, a row of ``vectors``."""
        out = Groups()
        out.at, out.about = dict(self.at), list(self.about)
        rows, codes = [], []
        for row, one in enumerate(songs):
            if one is None:
                continue
            key, name, artist, song_id = one
            code = out.at.get(key)
            if code is None:
                code = out.at[key] = len(out.about)
                out.about.append((name, artist, song_id))
            rows.append(row)
            codes.append(code)
        width = vectors.shape[1]
        out.sums = np.zeros((len(out.about), width), np.float32)
        if self.sums is not None:
            out.sums[:len(self.sums)] = self.sums
        if rows:
            codes = np.array(codes)
            order = np.argsort(codes, kind="stable")
            each, first = np.unique(codes[order], return_index=True)
            out.sums[each] += np.add.reduceat(vectors[np.array(rows)[order]], first, axis=0)
        lengths = np.linalg.norm(out.sums, axis=1)
        out.known = np.isfinite(lengths) & (lengths > 0)
        out.ways = np.zeros_like(out.sums)
        out.ways[out.known] = out.sums[out.known] / lengths[out.known, None]
        return out

    def near(self, key, wanted):
        """The ``wanted`` groups most like the one under ``key``, the most alike first: ``[(row, score)]``."""
        at = self.at.get(key)
        if at is None or not self.known[at]:
            return []
        scores = np.where(self.known, self.ways @ self.ways[at], -np.inf)
        scores[at] = -np.inf  # never itself
        wanted = min(wanted, int(self.known.sum()) - 1)
        if wanted <= 0:
            return []
        top = np.argpartition(-scores, wanted - 1)[:wanted]
        return [(int(row), float(scores[row])) for row in top[np.argsort(-scores[top], kind="stable")]]


def albums_like(albums, key, limit=LIMIT, per_artist=PER_ARTIST):
    """The albums like the one under ``key`` in ``albums`` (:class:`Groups`): ``[{"album", "artist", "track_id",
    "score" (0..1)}]``, varied: at most ``per_artist`` by one artist, no other edition of the album itself."""
    if key not in albums.at:
        return []
    name, artist, _ = albums.about[albums.at[key]]
    same, picked, per = (norm(artist), base_title(name)), [], {}
    # Looked for further than the limit, so there are enough left after the per-artist cap and the editions.
    for row, score in albums.near(key, limit * 4 + 8):
        name, artist, song_id = albums.about[row]
        by = norm(artist)
        if (by, base_title(name)) == same or per.get(by, 0) >= per_artist:
            continue
        per[by] = per.get(by, 0) + 1
        picked.append({"album": name, "artist": artist, "track_id": song_id, "score": round(max(0.0, score), 4)})
        if len(picked) >= limit:
            break
    return picked


def artists_like(artists, name, limit=LIMIT):
    """The artists like ``name`` in ``artists`` (:class:`Groups`): ``[{"artist", "track_id", "score" (0..1)}]``."""
    return [{"artist": artists.about[row][0], "track_id": artists.about[row][2], "score": round(max(0.0, score), 4)}
            for row, score in artists.near(norm(name), limit)]
