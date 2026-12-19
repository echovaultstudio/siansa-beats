"""0.85: covers for the mixes, drawn here. The owner, 7 Dec: "having beats generate cover art for the mixes it makes…
basic but modern images", "I'd also want AI to help with the covers". The AI answers with a design in JSON; only what
:func:`beats.cover.clean` keeps of it is ever drawn."""

from unittest import mock
import time
import os
import sys
import io
import json
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import ai as A  # noqa: E402
from beats import cover  # noqa: E402
from tests import test_checks, test_mixes  # noqa: E402

try:
    from PIL import Image
except ImportError:  # the image has Pillow; a machine without it skips the drawing
    Image = None

GOOD = {"bg": "#0b1d3a", "colors": ["#FF6B35", "#F7C59F"],
        "shapes": [{"kind": "circle", "x": 70, "y": 30, "size": 50, "color": 0}, {"kind": "ring", "x": 30, "y": 45, "size": 40, "w": 3, "color": 1}]}


class TheDesign(unittest.TestCase):
    def test_what_can_be_drawn_is_kept_and_brought_into_range(self):
        design = cover.clean({**GOOD, "colors": GOOD["colors"] + ["#0B1D3B", "red", 7], "extra": "ignore me", "shapes": GOOD["shapes"] + [
            {"kind": "script", "x": 1}, "circle", {"kind": "line", "x": 9e9, "y": "NaN", "size": -4, "color": 99, "opacity": 7, "rot": "a lot"}]})
        self.assertEqual(design["bg"], "#0B1D3A")
        self.assertEqual(design["colors"], ["#FF6B35", "#F7C59F"])  # the one too close to the background can't be seen
        self.assertEqual([s["kind"] for s in design["shapes"]], ["circle", "ring", "line"])
        line = design["shapes"][2]
        self.assertEqual((line["x"], line["y"], line["size"], line["color"], line["opacity"], line["rot"]), (120, 40, 2, 1, 1, 0))
        self.assertEqual(set(design), {"bg", "colors", "shapes"})

    def test_what_is_no_design_is_none(self):
        for given in (None, "a picture", [], {}, {"bg": "blue", "colors": ["#FFFFFF"], "shapes": GOOD["shapes"]},
                      {**GOOD, "colors": []}, {**GOOD, "colors": ["#0B1D3A"]}, {**GOOD, "shapes": []}, {**GOOD, "shapes": [{"kind": "face"}]},
                      {**GOOD, "bg": "#0B1D3A; background:url(x)"}):
            self.assertIsNone(cover.clean(given), given)

    def test_no_more_shapes_or_colours_than_a_cover_takes(self):
        design = cover.clean({"bg": "#000000", "colors": ["#%02X0000" % (60 + 10 * i) for i in range(9)],
                              "shapes": [{"kind": "circle", "x": i, "y": i, "size": 10} for i in range(40)]})
        self.assertEqual((len(design["colors"]), len(design["shapes"])), (cover.MOST_COLORS, cover.MOST_SHAPES))

    def test_made_here_the_same_mix_gets_the_same_cover_and_its_name_can_be_read(self):
        first, again = (cover.plain("2026-12-07-flow-1", 0.3, 0.2) for _ in range(2))
        self.assertEqual(first, again)
        looks = set()
        for n in range(200):
            design = cover.plain(f"mix-{n}", (n % 10) / 9, (n % 7) / 6)
            self.assertEqual(cover.clean(design), design)  # what's made here passes the same check
            self.assertGreaterEqual(cover.contrast(cover.ink(design["bg"]), design["bg"]), 7, design["bg"])
            looks.add(design["shapes"][0]["kind"])
        self.assertGreaterEqual(len(looks), 5)  # not one look for every mix
        self.assertNotEqual(cover.version(GOOD, "A"), cover.version(GOOD, "B"))

    @unittest.skipIf(Image is None, "Pillow isn't here")
    def test_drawn_as_a_square_jpeg_with_or_without_a_name(self):
        for name in ("Velvet Undertow", "A Very Long Name That Can't Fit On Two Lines However Small It's Written Here", "Ночь", "", None):
            for size in (96, 640):
                drawn = cover.draw(cover.clean(GOOD), name, size)
                with Image.open(io.BytesIO(drawn)) as picture:
                    self.assertEqual((picture.format, picture.size), ("JPEG", (size, size)))
        every = cover.clean({**GOOD, "shapes": [{"kind": k, "x": 50, "y": 40, "size": 40, "w": 6, "h": 20, "rot": 30, "opacity": 0.6} for k in cover.KINDS]})
        self.assertEqual(len(every["shapes"]), len(cover.KINDS))
        self.assertTrue(cover.draw(every, "Every Shape", 300))
        # The top is the design, the bottom the band the name is written on.
        with Image.open(io.BytesIO(cover.draw(cover.clean(GOOD), "Name", 300))) as picture:
            r, g, b = picture.convert("RGB").getpixel((210, 90))  # inside the orange circle
            self.assertTrue(r > 200 and b < 110, (r, g, b))


class TheAisDesign(unittest.TestCase):
    def ai(self, answer):
        class Set(A.Ai):  # set up, and answering this
            ready = True

            def __init__(self):
                self.asked = []

            def complete(self, system, user, room=0):
                self.asked.append((system, user, room))
                return answer
        return Set()

    def test_a_design_for_each_mix_that_can_be_drawn(self):
        described = [{"id": "flow-1", "name": "Velvet Undertow", "genres": ["Ambient"], "energy": "calm", "mood": "dark"},
                     {"id": "flow-2", "name": "Copper Wires", "energy": "high-energy", "mood": "bright"}]
        ai = self.ai("Here you go:\n" + json.dumps({"flow-1": GOOD, "flow-2": {"bg": "pink"}, "other": GOOD}))
        self.assertEqual(ai.design_covers(described), {"flow-1": cover.clean(GOOD)})
        system, user, room = ai.asked[0]
        self.assertIn("Velvet Undertow", user)
        self.assertNotIn("artists", user)  # only the name and the sound: never who's in it
        self.assertGreaterEqual(room, 2 * A.ROOM_A_COVER)
        for style in cover.cover_art.AI_STYLES:  # 0.87: it chooses among five styles made from the mix's art
            self.assertIn(style, system)
        # Its choice of a style, the leading picture and inks is what's kept; anything else in it is left out.
        ai = self.ai(json.dumps({"flow-1": {"style": "halftone", "hero": "artist", "inks": ["#1f3a5f", "#F2B84B", "red"], "url": "http://x"},
                                 "flow-2": {"style": "watercolour", "hero": "artist"}}))
        self.assertEqual(ai.design_covers(described), {"flow-1": {"style": "halftone", "hero": "artist", "inks": ["#1F3A5F", "#F2B84B"]}})

    def test_an_answer_that_cannot_be_read_gives_nothing(self):
        for answer in ("", "no json here", "{broken", "[1, 2]", '"text"'):
            self.assertEqual(self.ai(answer).design_covers([{"id": "a", "name": "A"}]), {})


class TheMixesCovers(test_mixes.Library):
    def listen(self):
        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)

    def mixes_of(self, got):
        return [m for s in got["shelves"] for m in s["mixes"]]

    def test_every_mix_has_a_cover_made_here_without_ai(self):
        self.listen()
        got = self.mixes_of(self.make())
        self.assertTrue(got)
        for m in got:
            self.assertEqual(m["covered"], "beats")
            self.assertTrue(m["cover"].startswith("api/mixes/cover/"), m["cover"])
            self.assertNotIn("design", m)  # the answer says where the picture is, not how it's drawn
        again = self.mixes_of(self.make())
        self.assertEqual([m["cover"] for m in got], [m["cover"] for m in again])  # a mix keeps its cover
        kept = self.mixes.kept(got[0]["user"] if "user" in got[0] else self.make()["user"], got[0]["key"])
        self.assertEqual(cover.clean(kept[0]["cover"]), kept[0]["cover"])  # kept with the mix
        if Image is not None:
            drawn = self.mixes.cover(self.make()["user"], got[0]["key"], 300)
            with Image.open(io.BytesIO(drawn)) as picture:
                self.assertEqual(picture.size, (300, 300))
        self.assertIsNone(self.mixes.cover(self.make()["user"], "no-such-mix"))

    def test_the_ai_designs_them_unless_the_listener_says_no(self):
        class Designer:
            ready, asked = True, []

            def name_mixes(self, described, taken=()):
                return {d["id"]: {"name": f"Name {n}"} for n, d in enumerate(described)}

            def design_covers(self, described):
                self.asked.append(described)
                return {d["id"]: cover.clean(GOOD) for d in described}

        self.listen()
        designer = Designer()
        self.mixes.ai, self.mixes.background = designer, False
        answer = self.make()
        designed = [m for m in self.mixes_of(answer) if m["covered"] == "ai"]
        self.assertTrue(designed)
        self.assertTrue(all(d["name"].startswith("Name ") for d in designer.asked[0]))  # told the name it just gave
        self.assertEqual(set(designer.asked[0][0]), {"id", "name", "genres", "energy", "mood"})
        kept = self.mixes.kept(answer["user"], designed[0]["key"])[0]["cover"]
        self.assertEqual({k: kept[k] for k in ("bg", "colors", "shapes")}, cover.clean(GOOD))  # the AI's, over the one made here
        before = designed[0]["cover"]
        self.mixes.set_settings(answer["user"], {"ai_covers": False})
        after = next(m for m in self.mixes_of(self.make()) if m["key"] == designed[0]["key"])
        self.assertEqual(after["covered"], "beats")
        self.assertNotEqual(after["cover"], before)  # another look: another address, so it isn't shown from a cache



class TheCoversAddress(test_checks.Service):
    """GET /api/mixes/cover/<key>: the picture of a kept mix, and a plain no for one that isn't kept."""

    def test_a_kept_mix_answers_with_its_picture(self):
        self.start()
        mixes = self.app.mixes
        with mixes.store._write():
            mixes.store.db.execute("INSERT INTO kept_mixes (user, key, name, about, why, songs, made, cover) VALUES ('', ?, ?, '', '', '[]', ?, ?)",
                                   ("2026-12-07-flow 1", "Velvet Undertow", mixes.now(), json.dumps(cover.clean(GOOD))))
        if Image is not None:
            with urllib.request.urlopen(self.base + "/api/mixes/cover/2026-12-07-flow%201?size=96&v=abc") as answer:
                self.assertEqual(answer.headers["Content-Type"], "image/jpeg")
                with Image.open(io.BytesIO(answer.read())) as picture:
                    self.assertEqual(picture.size, (96, 96))
            # Without its name (0.86.1, for the Siansa app): another picture, where the band with the name was.
            named = self.app.mixes.cover("", "2026-12-07-flow 1", 96)
            with urllib.request.urlopen(self.base + "/api/mixes/cover/2026-12-07-flow%201?size=96&name=0") as answer:
                plain = answer.read()
            self.assertNotEqual(plain, named)
            self.assertEqual(plain, self.app.mixes.cover("", "2026-12-07-flow 1", 96, named=False))
        with self.assertRaises(urllib.error.HTTPError) as no:
            urllib.request.urlopen(self.base + "/api/mixes/cover/nothing")
        self.assertEqual(no.exception.code, 404)

    def test_the_styles_small_pictures_come_in_one_answer(self):
        """0.89: the Mix settings page shows each cover style as a small picture to tap."""
        self.start()
        with urllib.request.urlopen(self.base + "/api/mixes/cover-samples") as answer:
            samples = json.loads(answer.read())["samples"]
        if Image is None:
            self.assertEqual(samples, {})
            return
        self.assertEqual(set(samples), set(cover.cover_art.STYLES))
        for shown in samples.values():
            self.assertTrue(shown.startswith("data:image/jpeg;base64,"), shown[:40])


def picture(colour, size=300, mark=None):
    """A made-up cover as PNG bytes: one colour, with a lighter disc so it has light and dark."""
    from PIL import ImageDraw
    image = Image.new("RGB", (size, size), colour)
    ImageDraw.Draw(image).ellipse((size * 0.3, size * 0.2, size * 0.8, size * 0.7), fill=mark or "#F0E8D0")
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@unittest.skipIf(Image is None, "Pillow isn't here")
class FromTheMixesOwnArt(unittest.TestCase):
    """0.87, the owner, 7 Dec: "can AI and beats use cover or artist art also to make really great looking and unique
    covers?… I want them made on beats and Siansa fetches"."""

    def art(self, covers=("#123A6B", "#B8322A", "#1E7A4C"), artist="#5A2A82"):
        load = cover.cover_art.load
        return {"covers": [load(picture(c)) for c in covers], "artist": load(picture(artist)) if artist else None}

    def test_every_style_draws_from_the_art_and_each_looks_its_own(self):
        seen = set()
        for style in cover.cover_art.STYLES:
            for hero in ("artist", "cover"):
                drawn = cover.draw({"style": style, "hero": hero}, "Velvet Undertow", 300, art=self.art(), seed="mix-1")
                with Image.open(io.BytesIO(drawn)) as got:
                    self.assertEqual((got.format, got.size), ("JPEG", (300, 300)))
                seen.add(drawn)
        self.assertGreaterEqual(len(seen), 8)  # the styles differ, and so does who leads where one picture does
        # The same mix, the same cover; another mix's art, another cover.
        design = {"style": "collage", "hero": "cover"}
        first = cover.draw(design, None, 96, art=self.art(), seed="a")
        again = cover.draw(design, None, 96, art=self.art(), seed="a")
        other = cover.draw(design, None, 96, art=self.art(("#D9A21B", "#0E5E6F")), seed="a")
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)

    def test_the_colours_are_the_arts_own_unless_inks_are_given(self):
        pal = cover.cover_art.palette(self.art(("#123A6B", "#123A6B"), None)["covers"])
        r, g, b = cover._rgb(pal["inks"][0])
        self.assertTrue(b > r and b > g, pal)  # a blue cover gives blue ink
        own = cover.draw({"style": "duotone", "hero": "cover"}, None, 96, art=self.art(("#123A6B",), None), seed="a")
        inked = cover.draw({"style": "duotone", "hero": "cover", "inks": ["#FF2D2D", "#FFD23F"]}, None, 96, art=self.art(("#123A6B",), None), seed="a")
        def warmth(data):  # how much redder than blue the picture is, over all of it
            with Image.open(io.BytesIO(data)) as got:
                pixels = list(got.convert("RGB").getdata())
            return sum(r - b for r, _, b in pixels) / len(pixels)
        self.assertNotEqual(own, inked)
        self.assertGreater(warmth(inked), warmth(own) + 20)  # the ink given, not the blue cover's own

    def test_with_one_picture_or_none_there_is_still_a_cover(self):
        one = {"covers": [cover.cover_art.load(picture("#123A6B"))], "artist": None}
        only_artist = {"covers": [], "artist": cover.cover_art.load(picture("#5A2A82"))}
        for style in cover.cover_art.STYLES:
            for art in (one, only_artist):
                self.assertTrue(cover.draw({"style": style, "hero": "artist"}, "Name", 96, art=art, seed="k"), style)
        # No art at all, or a picture that can't be read: the plain shapes, made here for the mix.
        self.assertIsNone(cover.cover_art.load(b"not a picture"))
        plain = cover.draw({"style": "duotone", "hero": "artist"}, "Name", 96, art=None, seed="k")
        self.assertEqual(plain, cover.draw(cover.plain("k"), "Name", 96))
        self.assertEqual(plain, cover.draw({"style": "duotone", "hero": "artist"}, "Name", 96, art={"covers": [], "artist": None}, seed="k"))

    def test_a_design_is_a_style_the_shapes_or_both(self):
        self.assertEqual(cover.clean({"style": "slices", "hero": "nobody", "inks": ["#12AB34"]}), {"style": "slices", "hero": "cover"})
        self.assertEqual(set(cover.clean({**GOOD, "style": "collage"})), {"bg", "colors", "shapes", "style", "hero"})
        self.assertEqual(cover.clean({**GOOD, "style": "oil painting"}), cover.clean(GOOD))
        self.assertIsNone(cover.clean({"style": "oil painting"}))
        made = cover.plain("2026-12-07-flow-1", 0.3, 0.2)
        self.assertIn(made["style"], cover.cover_art.STYLES)
        self.assertTrue(made["shapes"])  # for a mix whose songs have no pictures


@unittest.skipIf(Image is None, "Pillow isn't here")
class AMixesPictures(test_mixes.Library):
    """A mix's cover is drawn from its own songs' pictures, asked of the music server once (beats.art keeps them)."""

    class Art:
        def __init__(self, covers, artists=None, down=False):
            self.covers, self.artists, self.down, self.asked = covers, artists or {}, down, []

        def get(self, kind, song_id, size=300):
            self.asked.append((kind, song_id))
            if self.down:
                raise OSError("the server's away")
            data = (self.covers if kind == "cover" else self.artists).get(song_id)
            return (data, "image/png") if data else None

    def kept_mix(self):
        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        answer = self.make()
        mix = next(m for s in answer["shelves"] for m in s["mixes"])
        return answer["user"], mix, [s["id"] for s in mix["songs"]]

    def test_drawn_from_its_songs_covers_and_its_first_artist(self):
        user, mix, songs = self.kept_mix()
        colours = ["#123A6B", "#B8322A", "#1E7A4C", "#D9A21B", "#444444", "#0E5E6F"]
        # The first two songs share an album: its cover is one picture, not two.
        covers = {song: picture(colours[max(0, i - 1) % len(colours)]) for i, song in enumerate(songs)}
        self.mixes.art = self.Art(covers, {songs[0]: picture("#5A2A82")})
        without = cover.draw({**cover.plain(mix["key"])}, mix["name"], 300)
        drawn = self.mixes.cover(user, mix["key"], 300)
        self.assertNotEqual(drawn, without)
        art, known = self.mixes._art_of(songs)
        self.assertEqual((len(art["covers"]), len(art["artists"])), (4, 1))
        self.assertLessEqual(len({s for kind, s in self.mixes.art.asked if kind == "cover"}), self.mixes.ART_SONGS)
        # Drawn once: asked for again, nothing is fetched or drawn anew.
        asked = len(self.mixes.art.asked)
        self.assertEqual(self.mixes.cover(user, mix["key"], 300), drawn)
        self.assertEqual(self.mixes._art_of(songs)[1], known)
        # Other pictures (a cover changed on the server) show in the next mixes: this one keeps its cover (0.90).
        self.mixes.art = self.Art({song: picture("#101010", mark="#E0E0E0") for song in songs})
        self.assertEqual(self.mixes.cover(user, mix["key"], 300), drawn)
        self.assertGreater(asked, 0)

    def test_without_pictures_or_with_the_server_away_the_plain_cover(self):
        user, mix, songs = self.kept_mix()
        plain = self.mixes.cover(user, mix["key"], 300)  # no art at all: as before 0.87
        self.assertTrue(plain)
        for art in (self.Art({}), self.Art({}, down=True)):
            self.mixes.art = art
            self.assertEqual(self.mixes.cover(user, mix["key"], 300), plain)
        # A server that gives the cover again where it has no artist's picture: that isn't an artist's picture.
        same = picture("#123A6B")
        self.mixes.art = self.Art({songs[0]: same}, {songs[0]: same})
        art, _ = self.mixes._art_of(songs)
        self.assertEqual((len(art["covers"]), art["artists"]), (1, []))


@unittest.skipIf(Image is None, "Pillow isn't here")
class AStyleForEachMix(test_mixes.Library):
    """0.88, the owner, 7 Dec: "I would like to be able to choose 1 picture style from beats per card", with the one
    asked for each mix that's always there: Rediscover slices, On repeat an artist collage of ten, Your sound albums
    and artists, Deep cuts a black and white mosaic, New for you a cover burst."""

    def test_the_styles_asked_for_are_each_mixes_own_until_another_is_chosen(self):
        from beats import mix_settings
        chosen = mix_settings.defaults()
        self.assertEqual({m: chosen["cover_" + m] for m in ("rediscover", "repeat", "sound", "deep", "new", "forgotten")},
                         {"rediscover": "slices", "repeat": "artists", "sound": "mixed", "deep": "mono", "new": "burst", "forgotten": "auto"})
        style = self.mixes._cover_style
        self.assertEqual(style(chosen, "more", "repeat"), {"style": "artists"})
        self.assertEqual(style(chosen, "now", "now-1"), {})  # the others: the AI's choice, or Siansa Beats' own
        self.assertEqual(style(mix_settings.clean({"cover_repeat": "auto"}), "more", "repeat"), {})
        with self.assertRaises(ValueError):
            mix_settings.clean({"cover_repeat": "oil painting"})
        told = next(x for x in mix_settings.described() if x["name"] == "cover_deep")
        self.assertEqual((told["kind"], told["default"], told["options"][0]), ("choice", "mono", "auto"))
        self.assertEqual(set(told["options"]) - {"auto"}, set(cover.cover_art.STYLES))

    def test_each_group_of_mixes_has_a_style_or_a_mix_of_all(self):
        """0.89, the owner, 7 Dec: "setting the cover type in beats would be the best option… "For now" and "Made for
        you" and "Your Sound" mixes get its own cover design when selected or a mix of all"."""
        from beats import mix_settings
        styles = cover.cover_art.STYLES
        chosen = mix_settings.defaults()
        self.assertEqual((chosen["cover_now"], chosen["cover_daily"], chosen["cover_more"]), ("auto", "auto", "own"))
        self.assertNotIn("cover_others", chosen)
        style = self.mixes._cover_style
        # One style for a whole group: every mix of it, whatever its own says.
        one = mix_settings.clean({"cover_now": "halftone", "cover_more": "collage"})
        self.assertEqual([style(one, "now", f"now-{n}", n) for n in range(3)], [{"style": "halftone"}] * 3)
        self.assertEqual(style(one, "more", "repeat", 0), {"style": "collage"})
        self.assertEqual(style(one, "daily", "daily-0", 0), {})
        # A mix of all: each mix of the group the next style, and no two groups start on the same one.
        mixed = mix_settings.clean({"cover_now": "mix", "cover_daily": "mix", "cover_more": "mix"})
        now = [style(mixed, "now", f"now-{n}", n)["style"] for n in range(len(styles))]
        self.assertEqual(sorted(now), sorted(styles))
        firsts = {shelf: style(mixed, shelf, "x", 0)["style"] for shelf in ("now", "daily", "more")}
        self.assertEqual(len(set(firsts.values())), 3, firsts)
        # Left to the AI or to Siansa Beats for More of you: no style said, for any of its mixes.
        self.assertEqual(style(mix_settings.clean({"cover_more": "auto"}), "more", "repeat", 0), {})
        told = {x["name"]: x for x in mix_settings.described()}
        self.assertEqual(told["cover_now"]["options"][:2], ["auto", "mix"])
        self.assertEqual(told["cover_more"]["options"][:3], ["own", "auto", "mix"])
        self.assertEqual(set(told["cover_daily"]["options"]) - {"auto", "mix"}, set(styles))
        with self.assertRaises(ValueError):
            mix_settings.clean({"cover_now": "own"})  # only More of you's mixes are always the same ones
        # The one style for "every other mix" kept before 0.89 is For now's and Made for you's now.
        self.store.set_setting(mix_settings.KEY + "max", {"cover_others": "burst", "cover_daily": "mono"})
        kept = mix_settings.load(self.store, "max")
        self.assertEqual((kept["cover_now"], kept["cover_daily"]), ("burst", "mono"))

    def test_a_cover_choice_changes_the_picture_and_not_the_mix(self):
        from beats import mix_settings
        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        before = self.make()
        self.assertEqual(mix_settings.signature(mix_settings.clean({"cover_now": "mix", "cover_repeat": "mono"})), mix_settings.signature(mix_settings.defaults()))
        self.assertNotEqual(mix_settings.signature(mix_settings.clean({"size": 20})), mix_settings.signature(mix_settings.defaults()))
        self.mixes.set_settings(before["user"], {"cover_now": "mix", "cover_daily": "slices"})
        after = self.make()
        songs = lambda answer: {m["key"]: [s["id"] for s in m["songs"]] for sh in answer["shelves"] for m in sh["mixes"]}  # noqa: E731
        self.assertEqual(songs(after), songs(before))
        shelves = {sh["key"]: sh["mixes"] for sh in after["shelves"]}
        if shelves.get("daily"):
            self.assertEqual({self.mixes.kept(after["user"], m["key"])[0]["cover"]["style"] for m in shelves["daily"]}, {"slices"})
        now = [self.mixes.kept(after["user"], m["key"])[0]["cover"]["style"] for m in shelves.get("now", [])]
        self.assertEqual(now, list(cover.cover_art.STYLES[:len(now)]))

    def test_a_cover_asked_for_again_is_given_without_reading_its_pictures_again(self):
        """0.89.1 (the owner, 7 Dec: "flicking through mixes times is really slow"): each ask for a cover fetched and
        read the mix's pictures before finding it already drawn, a second or more for each of a page's covers."""
        self.play("rock", "2026-11-10 06:30")
        answer = self.make()
        mix = answer["shelves"][0]["mixes"][0]
        asked = []
        real = self.mixes._art_of
        self.mixes._art_of = lambda *a, **k: asked.append(a) or real(*a, **k)
        first = self.mixes.cover(answer["user"], mix["key"])
        self.assertEqual(self.mixes.cover(answer["user"], mix["key"]), first)
        self.assertEqual(self.mixes.cover(answer["user"], mix["key"]), first)
        self.assertLessEqual(len(asked), 1)
        self.mixes.cover(answer["user"], mix["key"], size=96)  # another size is another drawing
        self.assertLessEqual(len(asked), 2)

    def test_covers_are_kept_in_the_data_folder_and_drawn_ahead_for_the_mixes_of_now(self):
        """0.90 (the owner, 7 Dec: "the covers flash and need to reload really often… are they not cached? I think it
        should be its own job to cache them"; "only build the current time of day covers not all ten")."""
        import tempfile
        from beats import mixes as mixes_module

        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        with tempfile.TemporaryDirectory() as folder:
            self.mixes.cover_dir = os.path.join(folder, "mix-covers")
            self.mixes.background = False  # drawn here and now, where the service draws them beside its answer
            # A look at another time draws nothing ahead.
            self.make(part="evening", days="weekdays")
            self.assertFalse(os.path.isdir(self.mixes.cover_dir) and os.listdir(self.mixes.cover_dir))
            # The mixes of now: every one, in the page's size and the app's two, before any is asked for.
            answer = self.make()
            keys = [m["key"] for sh in answer["shelves"] for m in sh["mixes"]]
            self.assertEqual(len(os.listdir(self.mixes.cover_dir)), len(keys) * len(mixes_module.COVERS_AHEAD))
            # Asked for after a restart (nothing in memory): read from the folder, not drawn.
            first = self.mixes.cover(answer["user"], keys[0], 300)
            self.mixes._drawn.clear()
            with mock.patch.object(cover, "draw", side_effect=AssertionError("drawn again")):
                self.assertEqual(self.mixes.cover(answer["user"], keys[0], 300), first)
                self.assertEqual(self.mixes.cover(answer["user"], keys[0], 640, named=False)[:2], b"\xff\xd8")
            # Kept as long as the mixes are, then let go of.
            self.assertEqual(self.mixes.tidy_covers(), 0)
            old = time.time() - (self.mixes.keep_days() + 2) * 86400
            for name in os.listdir(self.mixes.cover_dir)[:2]:
                os.utime(os.path.join(self.mixes.cover_dir, name), (old, old))
            self.assertEqual(self.mixes.tidy_covers(), 2)

    def test_the_ais_names_and_designs_outlast_a_restart(self):
        """0.90: after a restart the AI named and designed every mix again, and each cover changed under the listener."""
        from beats import mixes as mixes_module

        class Namer:
            ready, asked = True, 0

            def name_mixes(self, described, taken=()):
                Namer.asked += 1
                return {d["id"]: {"name": f"Name {d['id']}"} for d in described}

            def design_covers(self, described):
                return {d["id"]: {"style": "halftone", "hero": "cover", "inks": ["#112233", "#DDEEFF"]} for d in described}

        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        self.mixes.ai, self.mixes.background = Namer(), False
        before = self.make()
        named = {m["id"]: m["name"] for sh in before["shelves"] for m in sh["mixes"] if m["named"] == "ai"}
        self.assertTrue(named)
        asked = Namer.asked
        again = mixes_module.Mixes(self.store, self.mixes.sound, self.mixes.listens, self.mixes.traits, self.mixes.arousal, now=self.mixes.now, ai=Namer(), background=False)
        after = again.make("max", test_mixes.TZ)
        self.assertEqual({m["id"]: m["name"] for sh in after["shelves"] for m in sh["mixes"] if m["named"] == "ai"}, named)
        self.assertEqual(Namer.asked, asked)  # not asked again
        self.assertEqual({m["id"]: m["cover"] for sh in after["shelves"] for m in sh["mixes"]}, {m["id"]: m["cover"] for sh in before["shelves"] for m in sh["mixes"]})

    def test_every_style_has_a_small_picture_to_choose_it_by(self):
        """0.89, the owner: "maybe a small placeholder image for each choice so users know what they are choosing"."""
        made = cover.samples()
        self.assertEqual(set(made), set(cover.cover_art.STYLES))
        self.assertEqual(len(set(made.values())), len(made))  # no two styles look the same
        for drawn in made.values():
            with Image.open(io.BytesIO(drawn)) as image:
                self.assertEqual(image.size, (160, 160))
        self.assertIs(cover.samples(), made)  # drawn once

    def test_a_mix_is_kept_with_its_style_and_drawn_in_it(self):
        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        answer = self.make()
        mixes = {m["id"]: m for s in answer["shelves"] for m in s["mixes"]}
        named = [m for m in ("repeat", "rediscover", "sound", "deep", "new") if m in mixes]
        self.assertTrue(named, list(mixes))
        want = {"repeat": "artists", "rediscover": "slices", "sound": "mixed", "deep": "mono", "new": "burst"}
        for mix_id in named:
            self.assertEqual(self.mixes.kept(answer["user"], mixes[mix_id]["key"])[0]["cover"]["style"], want[mix_id], mix_id)
        # Another style chosen: another cover, at another address.
        mix = mixes[named[0]]
        self.mixes.set_settings(answer["user"], {"cover_" + named[0]: "halftone"})
        after = next(m for s in self.make()["shelves"] for m in s["mixes"] if m["key"] == mix["key"])
        self.assertNotEqual(after["cover"], mix["cover"])
        self.assertEqual(self.mixes.kept(answer["user"], mix["key"])[0]["cover"]["style"], "halftone")

    def test_the_four_new_styles_draw_and_ask_for_the_pictures_they_need(self):
        load = cover.cover_art.load
        colours = ["#123A6B", "#B8322A", "#1E7A4C", "#D9A21B", "#5A2A82", "#0E5E6F", "#7A4A1E", "#444444", "#A0325F", "#2F6B2F"]
        covers, people = [load(picture(c)) for c in colours[:7]], [load(picture(c, mark="#202020")) for c in colours]
        drawn = set()
        for style in ("artists", "mixed", "mono", "burst"):
            for art in ({"covers": covers, "artists": people}, {"covers": covers[:1], "artists": []}, {"covers": [], "artists": people[:1]}):
                got = cover.draw({"style": style, "hero": "cover"}, "On Repeat", 300, art=art, seed="k")
                with Image.open(io.BytesIO(got)) as image:
                    self.assertEqual(image.size, (300, 300))
                drawn.add(got)
        self.assertEqual(len(drawn), 12)
        # Deep cuts' mosaic is black and white but for its one colour: most of it has no colour at all.
        with Image.open(io.BytesIO(cover.draw({"style": "mono", "hero": "cover"}, None, 96, art={"covers": covers, "artists": []}, seed="k"))) as image:
            pixels = list(image.convert("RGB").getdata())
        grey = sum(1 for r, g, b in pixels if max(r, g, b) - min(r, g, b) < 24)
        self.assertGreater(grey / len(pixels), 0.7)
        # On repeat asks for up to ten different artists' pictures; a server's same picture twice counts once.
        songs = [f"s{n}" for n in range(30)]
        art = AMixesPictures.Art({s: picture(colours[n % 10]) for n, s in enumerate(songs)},
                                 {s: picture(colours[(n // 2) % 10], mark="#202020") for n, s in enumerate(songs)})
        self.mixes.art = art
        found, _ = self.mixes._art_of(songs, "artists")
        self.assertEqual((len(found["covers"]), len(found["artists"])), (4, 10))
        found, _ = self.mixes._art_of(songs, "duotone")
        self.assertEqual((len(found["covers"]), len(found["artists"])), (4, 1))
        self.assertEqual(len(self.mixes._art_of(songs, "mono")[0]["covers"]), 7)


if __name__ == "__main__":
    unittest.main()
