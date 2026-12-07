"""0.85: covers for the mixes, drawn here. The owner, 7 Dec: "having beats generate cover art for the mixes it makes…
basic but modern images", "I'd also want AI to help with the covers". The AI answers with a design in JSON; only what
:func:`beats.cover.clean` keeps of it is ever drawn."""

import io
import json
import unittest
import urllib.error
import urllib.request

from beats import ai as A
from beats import cover
from tests import test_checks, test_mixes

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
        self.assertEqual(cover.plain("2026-12-07-flow-1", 0.3, 0.2), cover.plain("2026-12-07-flow-1", 0.3, 0.2))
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
        for kind in cover.KINDS:
            self.assertIn(kind, system)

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
        self.assertEqual(self.mixes.kept(answer["user"], designed[0]["key"])[0]["cover"], cover.clean(GOOD))
        before = designed[0]["cover"]
        self.mixes.set_settings(answer["user"], {"ai_covers": False})
        after = next(m for m in self.mixes_of(self.make()) if m["key"] == designed[0]["key"])
        self.assertEqual(after["covered"], "beats")
        self.assertNotEqual(after["cover"], before)  # another look: another address, so it isn't shown from a cache


if __name__ == "__main__":
    unittest.main()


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
