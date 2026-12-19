"""The demo's pictures as files: a cover for every made-up album and a picture for every made-up artist, so the
made-up music server has art to give and Siansa Beats draws its mixes' covers from it, as it does at home. Each is
drawn from its name alone with Pillow (the same name always gives the same picture); nothing here is anyone's."""

import colorsys
import hashlib
import io
import random

SIZE = 640


def _rng(seed):
    return random.Random(int(hashlib.sha1(seed.encode()).hexdigest()[:12], 16))


def _colour(hue, saturation, light):
    r, g, b = colorsys.hls_to_rgb((hue % 360) / 360, light, saturation)
    return int(r * 255), int(g * 255), int(b * 255)


def _ground(rng, Image):
    """A slanted wash between two colours a third of the wheel apart at most."""
    hue = rng.randrange(360)
    a = _colour(hue, rng.uniform(0.55, 0.8), rng.uniform(0.26, 0.4))
    b = _colour(hue + rng.randint(30, 120), rng.uniform(0.6, 0.85), rng.uniform(0.48, 0.64))
    # Turned at twice the size and cut from its middle, so no corner is left bare.
    wash = Image.linear_gradient("L").resize((SIZE * 2, SIZE * 2)).rotate(rng.choice((35, 45, 135, 315)))
    wash = wash.crop((SIZE // 2, SIZE // 2, SIZE // 2 + SIZE, SIZE // 2 + SIZE))
    return Image.composite(Image.new("RGB", (SIZE, SIZE), b), Image.new("RGB", (SIZE, SIZE), a), wash), hue


def _jpeg(image):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=86)
    return out.getvalue()


def cover(artist, album):
    """An album's cover: one of five simple designs, in colours of its own."""
    from PIL import Image, ImageDraw

    rng = _rng(f"album|{artist}|{album}")
    image, hue = _ground(rng, Image)
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pale = _colour(hue + 180, 0.7, 0.84)
    dark = _colour(hue + 200, 0.5, 0.12)
    design = rng.randrange(5)
    if design == 0:  # a sun over a horizon, and bars under it
        y = rng.randint(300, 440)
        x, r = rng.randint(180, 460), rng.randint(90, 160)
        d.ellipse([x - r, y - 40 - r, x + r, y - 40 + r], fill=pale + (200,))
        d.rectangle([0, y, SIZE, SIZE], fill=dark + (150,))
        for i in range(9):
            d.rounded_rectangle([46 + i * 64, y + 36, 46 + i * 64 + 32, y + 36 + rng.randint(30, SIZE - y - 60)], 10, fill=pale + (150,))
    elif design == 1:  # rings, off centre
        x, y = rng.randint(200, 440), rng.randint(200, 440)
        for i in range(7, 0, -1):
            r = i * rng.randint(46, 60)
            d.ellipse([x - r, y - r, x + r, y + r], outline=(pale if i % 2 else dark) + (190,), width=rng.randint(10, 26))
    elif design == 2:  # blocks, a few of them pale
        n = rng.choice((3, 4))
        side = SIZE // n
        for row in range(n):
            for col in range(n):
                pick = rng.random()
                if pick < 0.3:
                    d.rectangle([col * side, row * side, (col + 1) * side, (row + 1) * side], fill=pale + (rng.randint(110, 210),))
                elif pick < 0.55:
                    d.pieslice([col * side, row * side, (col + 2) * side, (row + 2) * side], 180, 270, fill=dark + (170,))
    elif design == 3:  # hills, one behind the other
        for i in range(4):
            top = 250 + i * 80 + rng.randint(-20, 20)
            points = [(0, SIZE)] + [(x, top + rng.randint(-50, 50)) for x in range(0, SIZE + 1, 80)] + [(SIZE, SIZE)]
            d.polygon(points, fill=(pale if i == 0 else dark) + (70 + i * 45,))
        r = rng.randint(40, 70)
        x = rng.randint(120, 520)
        d.ellipse([x - r, 130 - r, x + r, 130 + r], fill=pale + (230,))
    else:  # stripes on a slant, and a disc
        for i in range(-4, 14):
            if i % 2:
                d.polygon([(i * 70, 0), (i * 70 + 40, 0), (i * 70 + 40 - 260, SIZE), (i * 70 - 260, SIZE)], fill=dark + (120,))
        r = rng.randint(110, 170)
        d.ellipse([SIZE // 2 - r, SIZE // 2 - r, SIZE // 2 + r, SIZE // 2 + r], fill=pale + (225,))
    return _jpeg(Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB"))


def small(data, side=200):
    """A picture at the size the page's lists show it, as an address that holds it (``data:``). WebP: the pictures are
    most of what the demo's visitors download, and WebP holds them in about two thirds of a JPEG's bytes."""
    import base64

    from PIL import Image

    out = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("RGB").resize((side, side), Image.LANCZOS).save(out, "WEBP", quality=72, method=6)
    return "data:image/webp;base64," + base64.b64encode(out.getvalue()).decode()


def artist(name):
    """An artist's picture: stage lights out of focus. Nobody real, and no face."""
    from PIL import Image, ImageDraw, ImageFilter

    rng = _rng(f"artist|{name}")
    hue = rng.randrange(360)
    image = Image.new("RGB", (SIZE, SIZE), _colour(hue, 0.6, 0.1))
    lights = Image.new("RGB", (SIZE, SIZE), (0, 0, 0))
    d = ImageDraw.Draw(lights)
    for _ in range(22):
        x, y, r = rng.randint(-40, SIZE + 40), rng.randint(-40, SIZE + 40), rng.randint(30, 110)
        d.ellipse([x - r, y - r, x + r, y + r], fill=_colour(hue + rng.choice((0, 20, 40, 180)), rng.uniform(0.6, 0.9), rng.uniform(0.45, 0.7)))
    lights = lights.filter(ImageFilter.GaussianBlur(22))
    return _jpeg(Image.blend(image, lights, 0.8))
