"""Covers for the mixes, drawn here from each mix's own pictures (0.85, 1.4): one look for each group of mixes.

- ``slices`` (For now): up to three of its albums' covers, cut side by side on a slant.
- ``portrait`` (Made for you, On this day): one artist's picture, running into the mix's colour. On this day shows the
  artist played most in it; Made for you one of the artists the listener plays in it, another from day to day
  (:meth:`beats.mixes.Mixes._faces`).
- ``circle`` (Your sound): the artists it has most of as discs, the first one big in the middle.

The colour comes from the pictures themselves (:func:`lights`): a black and white picture leaves it to the next one with
a colour. Or it's asked for (:func:`colour`): as a glow of the picture's three colours, or in one or two given colours,
such as a mood's. Or none at all, for the Siansa app, which paints its cards itself: the pictures as they are, with no
colour over them or round them.

With its name (:data:`FONT`, large, at the bottom left), the pictures run into the mix's colour behind the words, so
they always stand on plain colour dark enough for white (:data:`BRIGHT`). Without, the pictures fill the cover. There's no
image model and no AI in it: Pillow and numpy, a few hundredths of a second a cover. A mix without pictures is its
colour alone.
"""

import colorsys
import hashlib
import io
import json
import os
import re
import unicodedata

LOOKS = ("slices", "portrait", "circle")
SHELVES = {"now": "slices", "daily": "portrait", "more": "circle", "memory": "portrait"}  # each group of mixes, and its look
NEEDS = {"slices": (3, 1), "portrait": (2, 1), "circle": (2, 5)}  # how many (covers, artists' pictures) each is drawn from
SONGS = 14  # of a mix, asked for their pictures
SIZES = (96, 300, 640)
SMALL = 96  # this small (or shown small), a circle of artists shows its first one alone
DRAWN = 3  # to change by one when the drawing changes: a cover kept from before is drawn again
N = 640  # a picture is brought to this size, and a cover drawn at it
FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "roboto-extrabold.ttf")
HEX = re.compile(r"[0-9a-fA-F]{6}")
# How bright the colour behind the words is, 0 to 1: white reads on it at 4.5 to 1 (WCAG) up to 0.183.
BRIGHT = 0.12
BRIGHTEST = 0.18
GREY = 0.16  # a colour with less of it than this counts as black, white or grey
RICH = 1.6  # the picked colour, made this much stronger


def look_of(shelf, mix_id=""):
    """The look of a group of mixes (a key of :data:`SHELVES`); for a mix kept before 1.4, by its id."""
    if shelf in SHELVES:
        return SHELVES[shelf]
    return "slices" if "now-" in mix_id else "portrait" if "daily-" in mix_id else "circle"


def design(look, songs):
    """How a mix of ``songs`` is drawn: its look and which songs its pictures come from. ``slices`` one song of each
    album, as they come, then those of another artist's album of the same name ("Greatest Hits"; or the same
    compilation, whose picture is then left out as one there already); the others one song of each artist, those
    with most songs in it first."""
    named = "album" if look == "slices" else "artist"
    groups = {}
    for song in songs:
        groups.setdefault((song.get(named) or song["id"]).casefold(), []).append(song["id"])
    order = list(groups.values())
    if look == "slices":
        first = [ids[0] for ids in order]
        artists = {}
        for song in songs:
            artists.setdefault(((song.get("album") or song["id"]).casefold(), (song.get("artist") or "").casefold()), song["id"])
        return {"look": look, "songs": (first + [i for i in artists.values() if i not in first])[:SONGS]}
    order.sort(key=len, reverse=True)  # the same count: as they come
    return {"look": look, "songs": [ids[0] for ids in order[:SONGS]]}


def version(how, name):
    """A few letters that change when the cover would: for its address, so a new one isn't shown from a cache."""
    return hashlib.sha256((json.dumps(how, sort_keys=True) + f"|{DRAWN}|" + (name or "")).encode()).hexdigest()[:10]


def colour(asked):
    """What ``colour=`` in a cover's address asks for, as it's kept: "" the picture's own, "glow", "none" (the pictures
    alone), or one or two colours, "rrggbb" or "rrggbb-rrggbb". Anything else is the picture's own."""
    asked = (asked or "").strip().lower()
    parts = asked.split("-")
    return asked if asked in ("glow", "none") or (len(parts) <= 2 and all(HEX.fullmatch(p) for p in parts)) else ""


def load(data):
    """A picture's bytes as a square image :data:`N` a side (its middle, a little above centre for a tall one, where
    a face usually is); None when it can't be read."""
    try:
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(data)) as picture:
            picture.seek(0)
            return ImageOps.fit(picture.convert("RGB"), (N, N), Image.LANCZOS, centering=(0.5, 0.3))
    except Exception:  # noqa: BLE001 - not a picture Pillow reads: the mix goes without it
        return None


# ---- its colours ----

def luminance(c):
    """How bright a colour is to the eye, 0 to 1 (WCAG's relative luminance)."""
    def part(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * part(c[0]) + 0.7152 * part(c[1]) + 0.0722 * part(c[2])


def bright(c, target):
    """``c`` made as bright as ``target`` (:func:`luminance`), its hue kept; white is mixed in once a part is full."""
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    def back(v):
        v = max(0.0, min(1.0, v))
        return int(255 * (v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055))
    now = luminance(c)
    if now < 0.0005:
        return (back(target),) * 3
    parts = [lin(v) * target / now for v in c]
    if max(parts) > 1:
        parts = [p / max(parts) for p in parts]
        at = 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
        parts = [p + (1 - p) * max(0.0, (target - at) / (1 - at)) for p in parts]
    return tuple(back(p) for p in parts)


def _hls(c):
    return colorsys.rgb_to_hls(*(v / 255 for v in c))


def _turned(c, by):
    h, light, s = _hls(c)
    return tuple(round(v * 255) for v in colorsys.hls_to_rgb((h + by) % 1, light, s))


def _apart(a, b):
    d = abs(a - b)
    return min(d, 1 - d)


def _own(picture):
    """A picture's colours that are colours, the one it has most of first (its share × √its strength, so a big muted
    area beats a small bright spot); none for one that's black, white and grey."""
    from PIL import Image
    small = picture.resize((120, 120)).quantize(16, method=Image.Quantize.MEDIANCUT)
    flat = small.getpalette()
    found = [(tuple(flat[i * 3:i * 3 + 3]), n) for n, i in small.getcolors()]
    strength = lambda c: (max(c) - min(c)) / 255  # noqa: E731
    found = [(c, n) for c, n in found if strength(c) >= GREY]
    if sum(n for _, n in found) < 120 * 120 * 0.07:
        return []
    return [c for c, _ in sorted(found, key=lambda x: -x[1] * strength(x[0]) ** 0.5)]


def lights(pictures, given=None):
    """The mix's three colours, dark enough for white words: from ``given`` ("rrggbb" or "rrggbb-rrggbb"), else from
    the first of ``pictures`` with a colour of its own: its main one and two more unlike it. Greys without any."""
    if given:
        found = [tuple(int(part[i:i + 2], 16) for i in (0, 2, 4)) for part in given.split("-")]
    else:
        found = next((own for own in map(_own, pictures) if own), None)
    if not found:
        return [bright((130, 130, 140), BRIGHT), bright((150, 150, 165), BRIGHTEST), bright((90, 90, 100), BRIGHT * 0.45)]
    three = [found[0]]
    for c in found[1:]:
        if len(three) < 3 and all(_apart(_hls(c)[0], _hls(k)[0]) > 0.07 for k in three):
            three.append(c)
    while len(three) < 3:
        three.append(_turned(three[0], 0.09 if len(three) == 1 else -0.09))

    def rich(c):
        h, light, s = _hls(c)
        return tuple(round(v * 255) for v in colorsys.hls_to_rgb(h, light, min(1, s * RICH)))
    return [bright(rich(c), t) for c, t in zip(three, (BRIGHT, BRIGHTEST, BRIGHT * 0.6))]


def _ground(three, spots):
    """The mix's colour over the whole cover: its main one, with the others as soft lights at ``spots`` (each its
    colour, where, how far and how strong)."""
    import numpy as np
    from PIL import Image
    y, x = np.mgrid[0:N, 0:N].astype(np.float32) / N
    out = np.full((N, N, 3), three[0], np.float32)
    for i, cx, cy, reach, strong in spots:
        k = np.clip(1 - np.hypot(x - cx, y - cy) / reach, 0, 1)
        k = (k * k * (3 - 2 * k) * strong)[..., None]
        out = out * (1 - k) + np.array(three[i], np.float32) * k
    return Image.fromarray(out.astype(np.uint8))


SOFT = ((1, 1.0, 0.0, 0.95, 0.6), (2, 0.0, 0.95, 0.9, 0.6))  # a hint of the other two colours
GLOW = ((1, 0.95, 0.45, 0.95, 1.0), (2, 0.2, 1.0, 0.8, 1.0), (1, 0.1, 0.05, 0.6, 0.7))  # all three, as behind now playing
PLAIN = "808080"  # under the pictures alone: a grey with no hint of a colour


# ---- the looks ----

def _fade(img, ground, start, end):
    """``img`` running into ``ground`` from ``start`` to ``end`` of its height: under it, ground alone."""
    import numpy as np
    from PIL import Image
    y = np.clip((np.linspace(0, 1, N) - start) / max(0.01, end - start), 0, 1)
    y = (y * y * (3 - 2 * y) * 255).astype(np.uint8)
    img.paste(ground, (0, 0), Image.fromarray(np.repeat(y[:, None], N, 1)))
    return img


def _slices(covers, artists, three, ground, top):
    from PIL import Image, ImageDraw
    pictures = (covers or artists)[:3]
    img = Image.new("RGB", (N, N), bright(three[0], 0.012))
    count, slant, gap = len(pictures), N * 0.15, N * 0.009
    # The first picture in the middle and widest; the edges between them, at half the height.
    order = {1: (0,), 2: (0, 1), 3: (1, 0, 2)}[count]
    edges = {1: (), 2: (0.52,), 3: (0.30, 0.70)}[count]
    at = [-N * 0.2] + [N * e for e in edges] + [N * 1.2]
    for i, which in enumerate(order):
        left, right = at[i] + (gap / 2 if i else 0), at[i + 1] - (gap / 2 if i < count - 1 else 0)
        # Moved so its middle is in its slice, never so far that it doesn't fill it.
        low, high = max(left - slant / 2, 0), min(right + slant / 2, N)
        x = min(max((max(left, 0) + min(right, N)) / 2 - N / 2, high - N), low)
        mask = Image.new("L", (N * 2, N * 2), 0)
        ImageDraw.Draw(mask).polygon([(2 * px, 2 * py) for px, py in ((left + slant / 2, 0), (right + slant / 2, 0), (right - slant / 2, N), (left - slant / 2, N))], fill=255)
        layer = img.copy()
        layer.paste(pictures[which], (round(x), 0))
        img.paste(layer, (0, 0), mask.resize((N, N), Image.LANCZOS))
    return _fade(img, ground, top - 0.26, top + 0.04) if top else img


def _portrait(covers, artists, three, ground, top, wash=True):
    import numpy as np
    from PIL import Image
    picture = (artists or covers)[0]
    up = round(max(0.0, 0.74 - top) * 0.9 * N) if top else 0  # moved up, so a face stays clear of the words
    img = ground.copy()
    img.paste(picture, (0, -up))
    if wash:  # the mix's colour washes in from the bottom left; the face stays as it is
        a, g = np.asarray(img, np.float32), np.asarray(ground, np.float32)
        y, x = np.mgrid[0:N, 0:N].astype(np.float32) / N
        k = (np.clip((y + (1 - x) * 0.25 - 0.45) / 0.75, 0, 1) ** 1.3 * (0.6 if top else 0.8))[..., None]
        img = Image.fromarray(np.clip(a * (1 - k) + np.clip(g * 1.25, 0, 255) * (0.55 + 0.9 * a.mean(2, keepdims=True) / 255) * k, 0, 255).astype(np.uint8))
    return _fade(img, ground, top - 0.22, min(top + 0.05, 1 - up / N - 0.01)) if top else img


# Where the discs are, the first in the middle: (x, y, how wide), of the cover's side; without a name, over one, alone.
DISCS = ((0.5, 0.5, 0.60), (0.095, 0.215, 0.40), (0.905, 0.215, 0.40), (0.095, 0.80, 0.40), (0.905, 0.80, 0.40))
DISCS_NAMED = ((0.5, 0.345, 0.56), (0.085, 0.345, 0.40), (0.915, 0.345, 0.40))
DISC_ALONE = ((0.5, 0.5, 0.84),)


def _disc_mask(side):
    from PIL import Image, ImageDraw
    mask = Image.new("L", (side * 2, side * 2), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, side * 2 - 1, side * 2 - 1), fill=255)
    return mask.resize((side, side), Image.LANCZOS)


def _circle(covers, artists, three, ground, top, small=False):
    from PIL import Image
    people = list(artists) + (list(covers) if len(artists) < 3 else [])
    places = DISC_ALONE if small else DISCS_NAMED if top else DISCS
    if top:  # over a name of three lines the discs are smaller, so the words stay clear of them
        (_, middle, wide), room = places[0], top - 0.02
        if middle + wide / 2 > room:
            fit = min(1, (room - 0.03) / wide)
            places = tuple((x, room - wide * fit / 2, w * fit) for x, _, w in places)
    img, ring = ground.copy(), round(N * 0.014)
    for person, (x, y, wide) in reversed(list(zip(people, places))):  # the one in the middle over the others
        side = round(N * wide)
        x, y = round(N * x) - side // 2, round(N * y) - side // 2
        gap = Image.new("L", (N, N), 0)  # a thin gap round it, of the ground itself
        gap.paste(_disc_mask(side + 2 * ring), (x - ring, y - ring))
        img.paste(ground, (0, 0), gap)
        img.paste(person.resize((side, side), Image.LANCZOS), (x, y), _disc_mask(side))
    return img


# ---- its name ----

# The letters the font has: Latin, Greek and Cyrillic, with the dashes, quotes and dots a name has.
WRITTEN = re.compile("[\u0020-\u007e\u00a0-\u017f\u0218-\u021b\u0386-\u03ce\u0400-\u0486\u0488-\u04ff\u1ea0-\u1ef9"
                     "\u2010\u2011\u2013-\u2015\u2018-\u201e\u2020-\u2022\u2026]+")


def said(name):
    """``name`` as it's written on a cover: "" when a letter of it isn't in the font, and the cover goes without."""
    name = re.sub(r"\s+", " ", unicodedata.normalize("NFC", name or "")).strip()
    return name if WRITTEN.fullmatch(name) else ""


def _lines(name, width, most, points):
    """``name`` on at most ``most`` lines of ``width`` at ``points``, whole words only; None when it doesn't fit."""
    from PIL import ImageFont
    font = ImageFont.truetype(FONT, points)
    lines = [""]
    for word in name.split():
        longer = (lines[-1] + " " + word).strip()
        if font.getlength(longer) <= width:
            lines[-1] = longer
        elif not lines[-1] or len(lines) == most:
            return None
        else:
            lines.append(word)
        if font.getlength(lines[-1]) > width:
            return None
    return lines


def written(name):
    """``name`` as it's written: ``(lines, points)``. On two lines when that's large enough, else on three, and as
    small as it takes from there; the longest names end in "…"."""
    width = N * 0.87
    for most, first, last in ((2, 96, 72), (3, 80, 44)):
        for points in range(first, last - 1, -2):
            lines = _lines(name, width, most, points)
            if lines:
                return lines, points
    while len(name) > 1:
        name = name[:-1].rstrip()
        lines = _lines(name + "…", width, 3, 44)
        if lines:
            return lines, 44
    return [name], 44


def draw(how, name=None, size=640, art=None, colours="", tiny=False):
    """The cover as JPEG bytes, ``size`` pixels a side: drawn as ``how`` says (:func:`design`) from ``art``
    (``{"covers": [images], "artists": [images]}``, :func:`load`), in ``colours`` (:func:`colour`); ``tiny`` for
    one shown small, whatever its size in pixels. The pictures alone (``colours`` "none") are in the same places at
    every size, on a plain grey where they don't fill it, so whoever asks can take them out. None without Pillow."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    covers, artists = list((art or {}).get("covers") or []), list((art or {}).get("artists") or [])
    look = how.get("look") if how.get("look") in LOOKS else "circle"
    leads, alone = covers + artists if look == "slices" else artists + covers, colours == "none"
    three = lights(leads, PLAIN if alone else None if colours in ("", "glow") else colours)
    ground = _ground(three, () if alone else GLOW if colours == "glow" else SOFT)
    name, lines, points, top = said(name), [], 0, None
    if name:
        lines, points = written(name)
        top = 1 - 0.066 - len(lines) * points * 1.02 / N  # where the words begin, of the cover's height
    if not leads:
        cover = ground
    elif look == "circle":
        cover = _circle(covers, artists, three, ground, top, small=(tiny or size <= SMALL and not alone) and not top)
    elif look == "slices":
        cover = _slices(covers, artists, three, ground, top)
    else:
        cover = _portrait(covers, artists, three, ground, top, wash=not alone)
    if lines:
        pen, font = ImageDraw.Draw(cover), ImageFont.truetype(FONT, points)
        for i, line in enumerate(lines):
            pen.text((N * 0.066, N * top + points * (1.02 * i + 0.88)), line, font=font, fill="#FFFFFF", anchor="ls")
    out = io.BytesIO()
    (cover if size == N else cover.resize((size, size), Image.LANCZOS)).save(out, "JPEG", quality=90)
    return out.getvalue()
