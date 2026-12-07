"""Covers for the mixes, drawn here (0.85, the owner, 7 Dec: "having beats generate cover art for the mixes it makes…
basic but modern images", "I'd also want AI to help with the covers").

No image model: a cover is a **design**, a background, a few colours and up to :data:`MOST_SHAPES` plain shapes, and
this module draws it with Pillow (in the image since 0.34.1). The design comes from one of two places:

- **The AI** set up under Settings › AI (:meth:`beats.ai.Ai.design_covers`): it's told each mix's name, genres,
  energy and mood, and answers with a design in JSON. Only that text is read: :func:`clean` keeps what's a colour, a
  known shape and a number in range, and nothing else of the answer is ever used.
- **Here**, without AI or when its answer can't be used: :func:`plain`, from the mix's energy and mood and its name,
  the same every time for the same mix.

A design is ``{"bg": "#RRGGBB", "colors": ["#RRGGBB", …], "shapes": [{"kind", "x", "y", "size", "color", …}]}``.
``x``, ``y`` and ``size`` are in hundredths of the cover's side; ``color`` is a place in ``colors``. The mix's name
is written at the bottom on a band of the background, in whichever of white or black reads better on it.
"""

import colorsys
import hashlib
import io
import json
import math
import random
import re

from . import cover_art

KINDS = ("circle", "ring", "rect", "bar", "line", "triangle", "wave", "arc")
MOST_SHAPES, MOST_COLORS = 14, 4
SIZES = (96, 300, 640)
HEX = re.compile(r"#[0-9a-fA-F]{6}")
BAND = 0.26  # of the cover's height, at the bottom: where the name is written


def _rgb(colour):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def luminance(colour):
    """How light a colour is, 0 to 1 (WCAG's relative luminance)."""
    def part(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (part(v) for v in _rgb(colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def ink(bg):
    """White or near-black, whichever reads better on ``bg``."""
    return "#FFFFFF" if contrast("#FFFFFF", bg) >= contrast("#101010", bg) else "#101010"


def _number(value, low, high, default):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(value) or math.isinf(value) else max(low, min(high, value))


def clean(given):
    """The design in ``given`` (what an AI answered, or what's kept with a mix) that can be drawn, or None. Either
    part is enough: a style made from the mix's art (0.87: one of :data:`beats.cover_art.STYLES`, with which picture
    leads and, if given, two or three inks), and the plain shapes (a background, one to four colours that can be told
    from it, shapes of a known kind), with every number brought into range."""
    if not isinstance(given, dict):
        return None
    out = _shapes(given) or {}
    if given.get("style") in cover_art.STYLES:
        out["style"] = given["style"]
        out["hero"] = "artist" if given.get("hero") == "artist" else "cover"
        inks = [c.strip().upper() for c in given.get("inks") or [] if isinstance(c, str) and HEX.fullmatch(c.strip())]
        if len(inks) >= 2:
            out["inks"] = inks[:3]
    return out or None


def _shapes(given):
    """The plain shapes part of a design, or None."""
    if not isinstance(given, dict) or not isinstance(given.get("bg"), str) or not HEX.fullmatch(given["bg"].strip()):
        return None
    bg = given["bg"].strip().upper()
    colors = [c.strip().upper() for c in given.get("colors") or [] if isinstance(c, str) and HEX.fullmatch(c.strip())]
    colors = [c for c in dict.fromkeys(colors) if contrast(c, bg) >= 1.35][:MOST_COLORS]  # one too close to the background can't be seen
    if not colors or not isinstance(given.get("shapes"), list):
        return None
    shapes = []
    for shape in given["shapes"]:
        if not isinstance(shape, dict) or shape.get("kind") not in KINDS:
            continue
        shapes.append({
            "kind": shape["kind"],
            "x": _number(shape.get("x"), -20, 120, 50), "y": _number(shape.get("y"), -20, 120, 40),
            "size": _number(shape.get("size"), 2, 140, 30),
            "w": _number(shape.get("w"), 1, 140, 0) or None, "h": _number(shape.get("h"), 1, 140, 0) or None,
            "rot": _number(shape.get("rot"), -360, 360, 0),
            "color": int(_number(shape.get("color"), 0, len(colors) - 1, 0)),
            "opacity": _number(shape.get("opacity"), 0.15, 1, 1),
        })
        if len(shapes) == MOST_SHAPES:
            break
    return {"bg": bg, "colors": colors, "shapes": shapes} if shapes else None


def _hex(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1, max(0, min(1, s)), max(0, min(1, v)))
    return "#{:02X}{:02X}{:02X}".format(round(r * 255), round(g * 255), round(b * 255))


def plain(seed, energy=None, mood=None):
    """A design made here: darker for a dark mood, sharper shapes for more energy, the rest drawn from ``seed`` (a
    mix's key), so the same mix gets the same cover whatever it's named."""
    rng = random.Random(int(hashlib.sha256(str(seed).encode()).hexdigest()[:12], 16))
    energy = _number(energy, 0, 1, 0.5)
    mood = _number(mood, 0, 1, 0.5)
    hue = rng.random()
    dark = mood < 0.5 or rng.random() < 0.35
    bg = _hex(hue, 0.55 if dark else 0.18, 0.16 if dark else 0.94)
    colors = [_hex(hue + 0.08 + 0.5 * (energy > 0.55), 0.75, 0.95 if dark else 0.7),
              _hex(hue - 0.12, 0.45, 0.85 if dark else 0.45),
              _hex(hue + 0.33, 0.25, 0.92 if dark else 0.3)]
    colors = [c for c in colors if contrast(c, bg) >= 1.35] or [ink(bg)]
    pick = lambda: rng.randrange(len(colors))  # noqa: E731
    style = rng.choice(("circles", "rings", "waves", "blocks") if energy < 0.5 else ("bars", "cuts", "rings", "blocks"))
    shapes = []
    if style == "circles":
        shapes = [{"kind": "circle", "x": rng.uniform(55, 80), "y": rng.uniform(22, 40), "size": rng.uniform(48, 64), "color": 0},
                  {"kind": "circle", "x": rng.uniform(28, 48), "y": rng.uniform(40, 55), "size": rng.uniform(30, 44), "color": pick(), "opacity": 0.9}]
    elif style == "rings":
        x, y = rng.uniform(40, 60), rng.uniform(30, 42)
        shapes = [{"kind": "ring", "x": x, "y": y, "size": s, "w": 4.5, "color": i % len(colors)} for i, s in enumerate((62, 40))]
        shapes.append({"kind": "circle", "x": x, "y": y, "size": 16, "color": 0})
    elif style == "waves":
        shapes = [{"kind": "wave", "x": 50, "y": 20 + 22 * i, "size": 110, "h": rng.uniform(12, 18), "color": i % len(colors)} for i in range(2)]
    elif style == "bars":
        n = rng.randint(5, 7)
        shapes = [{"kind": "bar", "x": 12 + (76 / (n - 1)) * i, "y": 66, "w": 7, "h": rng.uniform(22, 56), "color": i % min(2, len(colors))} for i in range(n)]
    elif style == "cuts":
        shapes = [{"kind": "triangle", "x": 28, "y": 28, "size": 92, "rot": rng.choice((0, 90)), "color": 0},
                  {"kind": "triangle", "x": 76, "y": 22, "size": 64, "rot": 180, "color": pick()}]
    else:  # blocks
        shapes = [{"kind": "rect", "x": 30 + 40 * (i % 2), "y": 24 + 28 * (i // 2), "w": 36, "h": 24, "color": rng.randrange(len(colors))} for i in range(4)]
    # From the mix's own art when it has some (0.87), in a style picked the same way; else these shapes.
    art = rng.choice(cover_art.AI_STYLES)
    return clean({"bg": bg, "colors": colors, "shapes": shapes, "style": art, "hero": "artist" if art in ("duotone", "halftone") and rng.random() < 0.6 else "cover"})


def _font(size):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size)
    except TypeError:  # an older Pillow: its small fixed font
        return ImageFont.load_default()


def _lines(draw, name, font, width):
    """``name`` on at most two lines no wider than ``width``, or None when it doesn't fit."""
    words, lines = name.split(), []
    while words and len(lines) < 2:
        line = words.pop(0)
        while words and draw.textlength(line + " " + words[0], font=font) <= width:
            line += " " + words.pop(0)
        lines.append(line)
    return None if words or any(draw.textlength(line, font=font) > width for line in lines) else lines


def version(design, name):
    """A few letters that change when the cover would: for its address, so a new one isn't shown from a cache."""
    return hashlib.sha256((json.dumps(design, sort_keys=True) + "|" + (name or "")).encode()).hexdigest()[:10]


def draw(design, name=None, size=640, art=None, seed=""):
    """The cover as JPEG bytes, ``size`` pixels a side. None without Pillow.

    From the mix's own art when the design says a style and ``art`` has pictures (``{"covers": [images],
    "artist": image or None}``, :func:`beats.cover_art.load`), laid out by ``seed``; else its plain shapes, drawn at
    twice the size and brought down so edges are smooth. A design with neither (an art style and no art) gets the
    shapes made here for ``seed``."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    cover, dark = None, None
    people = (art or {}).get("artists") or ([art["artist"]] if art and art.get("artist") is not None else [])
    if design.get("style") and art and (art.get("covers") or people):
        try:
            cover = cover_art.draw(design["style"], design.get("hero"), art.get("covers") or [], people, design.get("inks"), seed)
        except Exception:  # noqa: BLE001 - a picture it can't work with: the shapes, as without art
            cover = None
    if cover is not None:
        side = cover.width
        u = side / 100
        dark = "#0A0A0E"  # the name goes on a dark fade over a picture
    else:
        if not design.get("shapes"):
            design = plain(seed)
        side = size * 2
        u = side / 100
        cover = _draw_shapes(design, side, Image, ImageDraw)
    name = re.sub(r"\s+", " ", name or "").strip()
    if name and all(ord(c) < 0x250 for c in name):  # the letters the built-in font has
        band = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        pen = ImageDraw.Draw(band)
        if dark:
            rows = int(side * BAND * 1.5)
            for i in range(rows):
                pen.line((0, side - i, side, side - i), fill=_rgb(dark) + (int(215 * (1 - i / rows) ** 1.2),))
        else:
            pen.rectangle((0, side * (1 - BAND), side, side), fill=_rgb(design["bg"]) + (235,))
        cover.paste(band, (0, 0), band)
        pen = ImageDraw.Draw(cover)
        for points in (9.2, 7.6, 6.2, 5.2):
            font = _font(round(points * u))
            lines = _lines(pen, name, font, side * 0.88)
            if lines:
                break
        if lines:
            height = round(points * u * 1.12)
            y = side - side * 0.06 - height * len(lines)
            for line in lines:
                pen.text((side * 0.06, y), line, font=font, fill=ink(dark or design["bg"]))
                y += height
    out = io.BytesIO()
    cover.resize((size, size), Image.LANCZOS).save(out, "JPEG", quality=90)
    return out.getvalue()


def _sample_art(Image, ImageDraw):
    """Made-up pictures to show a style with (0.89): twelve covers and ten artists, plain and in many colours, no
    one's music. Covers have a sun over a horizon; artists a head and shoulders."""
    side = cover_art.N  # the size a mix's own art is brought to
    covers, artists = [], []
    for i in range(12):
        hue = (i * 0.61803) % 1
        cover = Image.new("RGB", (side, side), _rgb(_hex(hue, 0.7, 0.35)))
        pen = ImageDraw.Draw(cover)
        for row in range(side):  # top to bottom, into a neighbouring hue
            t = row / side
            pen.line((0, row, side, row), fill=_rgb(_hex(hue + 0.12 * t, 0.75 - 0.2 * t, 0.9 - 0.5 * t)))
        horizon = side * (0.55 + 0.03 * (i % 4))
        radius = side * (0.2 + 0.03 * (i % 3))
        centre = side * (0.3 + 0.1 * (i % 5))
        pen.ellipse((centre - radius, horizon - radius * 1.4, centre + radius, horizon + radius * 0.6), fill=_rgb(_hex(hue + 0.5, 0.35, 1)))
        pen.rectangle((0, horizon, side, side), fill=_rgb(_hex(hue + 0.05, 0.8, 0.16)))
        for bar in range(7):
            x = side * (0.08 + 0.13 * bar)
            pen.rounded_rectangle((x, horizon + side * 0.05, x + side * 0.07, horizon + side * (0.1 + 0.05 * ((bar * 5 + i) % 6))), radius=side * 0.03,
                                  fill=_rgb(_hex(hue + 0.5, 0.45, 0.85)))
        covers.append(cover)
    for i in range(10):
        hue = (0.07 + i * 0.38197) % 1
        face = Image.new("RGB", (side, side), _rgb(_hex(hue, 0.45, 0.8)))
        pen = ImageDraw.Draw(face)
        for row in range(side):
            t = row / side
            pen.line((0, row, side, row), fill=_rgb(_hex(hue, 0.35 + 0.3 * t, 0.92 - 0.3 * t)))
        dark = _rgb(_hex(hue + 0.02, 0.6, 0.2))
        pen.ellipse((side * 0.34, side * 0.2, side * 0.66, side * 0.56), fill=dark)  # a head
        pen.ellipse((side * 0.12, side * 0.62, side * 0.88, side * 1.5), fill=dark)  # shoulders
        artists.append(face)
    return {"covers": covers, "artists": artists}


_samples = {}


def samples(size=160):
    """Each cover style shown small (0.89, the owner: "a small placeholder image for each choice so users know what
    they are choosing"): ``{style: JPEG bytes}``, ``size`` a side, drawn once from made-up pictures. Empty without
    Pillow."""
    if size not in _samples:
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            return {}
        art = _sample_art(Image, ImageDraw)
        base, made = plain("sample"), {}
        for style in cover_art.STYLES:  # each from as many pictures as a mix's would be
            covers, artists = cover_art.NEEDS.get(style, cover_art.NEEDS_ELSE)
            made[style] = draw({**base, "style": style}, None, size, art={"covers": art["covers"][:covers], "artists": art["artists"][:artists]}, seed="sample " + style)
        _samples[size] = made
    return _samples[size]


def _draw_shapes(design, side, Image, ImageDraw):
    """The plain shapes of ``design`` as an image ``side`` a side."""
    u = side / 100
    cover = Image.new("RGB", (side, side), design["bg"])
    for shape in design["shapes"]:
        layer = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        pen = ImageDraw.Draw(layer)
        fill = _rgb(design["colors"][shape["color"]]) + (round(255 * shape.get("opacity", 1)),)
        x, y, s = shape["x"] * u, shape["y"] * u, shape["size"] * u
        w, h = (shape.get("w") or shape["size"]) * u, (shape.get("h") or shape["size"]) * u
        kind = shape["kind"]
        if kind == "circle":
            pen.ellipse((x - s / 2, y - s / 2, x + s / 2, y + s / 2), fill=fill)
        elif kind == "ring":
            pen.ellipse((x - s / 2, y - s / 2, x + s / 2, y + s / 2), outline=fill, width=max(2, round((shape.get("w") or 4) * u)))
        elif kind == "arc":
            pen.arc((x - s / 2, y - s / 2, x + s / 2, y + s / 2), shape.get("rot", 0), shape.get("rot", 0) + 200, fill=fill, width=max(2, round((shape.get("w") or 4) * u)))
        elif kind == "rect":
            pen.rectangle((x - w / 2, y - h / 2, x + w / 2, y + h / 2), fill=fill)
        elif kind == "bar":  # stands on y, as in a row of levels
            pen.rounded_rectangle((x - w / 2, y - h, x + w / 2, y), radius=w / 2, fill=fill)
        elif kind == "line":
            a = math.radians(shape.get("rot", 0))
            dx, dy = math.cos(a) * s / 2, math.sin(a) * s / 2
            pen.line((x - dx, y - dy, x + dx, y + dy), fill=fill, width=max(2, round((shape.get("w") or 3) * u)))
        elif kind == "triangle":
            a = math.radians(shape.get("rot", 0))
            corners = [(-s / 2, -s / 2), (s / 2, -s / 2), (-s / 2, s / 2)]
            pen.polygon([(x + cx * math.cos(a) - cy * math.sin(a), y + cx * math.sin(a) + cy * math.cos(a)) for cx, cy in corners], fill=fill)
        elif kind == "wave":
            thick = (shape.get("h") or 14) * u
            points = 48
            top = [(x - s / 2 + s * i / points, y + math.sin(i / points * 4 * math.pi) * thick * 0.45) for i in range(points + 1)]
            pen.polygon(top + [(px, py + thick) for px, py in reversed(top)], fill=fill)
        if kind != "line" and kind != "triangle" and shape.get("rot") and kind in ("rect", "bar"):
            layer = layer.rotate(-shape["rot"], center=(x, y), resample=Image.BICUBIC)
        cover.paste(layer, (0, 0), layer)
    return cover
