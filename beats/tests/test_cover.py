"""1.4: a cover for each mix, drawn from its own songs' pictures in the look of its group, in the pictures' own colours or
in ones asked for, with its name on it or without."""

import io
import json
import os
import re
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from beats import cover, mix_settings  # noqa: E402
from tests import test_checks, test_mixes  # noqa: E402

try:
    from PIL import Image
except ImportError:  # the image has Pillow; a machine without it skips the drawing
    Image = None

HERE = os.path.dirname(os.path.abspath(__file__))


def picture(colour, size=300, mark=None):
    """A made-up cover as PNG bytes: one colour, with a lighter disc so it has light and dark."""
    from PIL import ImageDraw
    image = Image.new("RGB", (size, size), colour)
    ImageDraw.Draw(image).ellipse((size * 0.3, size * 0.2, size * 0.8, size * 0.7), fill=mark or "#F0E8D0")
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def opened(data):
    with Image.open(io.BytesIO(data)) as got:
        got.load()
        return got


def pictures(covers=("#123A6B", "#B8322A", "#1E7A4C"), artists=("#5A2A82",)):
    return {"covers": [cover.load(picture(c)) for c in covers], "artists": [cover.load(picture(c)) for c in artists]}


class HowItsDrawn(unittest.TestCase):
    """What's decided before anything is drawn: the look, the songs its pictures come from, and what's asked for."""

    def test_each_group_has_its_look_and_an_older_mix_gets_its_by_its_id(self):
        self.assertEqual([cover.look_of(shelf) for shelf in ("now", "daily", "more")], ["slices", "portrait", "circle"])
        for key, look in (("2026-12-07-morning-weekdays-now-1", "slices"), ("2026-12-07-daily-2@home", "portrait"), ("2026-12-07-repeat", "circle")):
            self.assertEqual(cover.look_of(None, key), look)
        self.assertEqual(set(cover.NEEDS), set(cover.LOOKS))

    def test_its_pictures_come_from_different_albums_or_from_the_artists_it_has_most_of(self):
        songs = [{"id": "1", "artist": "A", "album": "X"}, {"id": "2", "artist": "B", "album": "Y"}, {"id": "3", "artist": "b", "album": "Y"},
                 {"id": "4", "artist": "C", "album": "Z"}, {"id": "5"}]
        self.assertEqual(cover.design("slices", songs), {"look": "slices", "songs": ["1", "2", "4", "5"]})
        # Two artists' albums of one name are two albums, after those with a name of their own.
        same = [{"id": "1", "artist": "A", "album": "Greatest Hits"}, {"id": "2", "artist": "B", "album": "greatest hits"}, {"id": "3", "artist": "A", "album": "Greatest Hits"},
                {"id": "4", "artist": "C", "album": "Z"}]
        self.assertEqual(cover.design("slices", same)["songs"], ["1", "4", "2"])
        self.assertEqual(cover.design("circle", songs)["songs"], ["2", "1", "4", "5"])  # B has two songs, however it's written
        many = [{"id": str(n), "artist": str(n), "album": str(n)} for n in range(60)]
        self.assertEqual(len(cover.design("portrait", many)["songs"]), cover.SONGS)

    def test_a_colour_asked_for_is_one_that_can_be_drawn(self):
        for asked, kept in (("glow", "glow"), ("GLOW", "glow"), ("none", "none"), ("FF6B35", "ff6b35"), ("ff6b35-112233", "ff6b35-112233"), ("", ""), (None, ""),
                            ("cover", ""), ("#ff6b35", ""), ("ff6b35-112233-445566", ""), ("../../etc", ""), ("ff6b3", "")):
            self.assertEqual(cover.colour(asked), kept, asked)

    def test_a_name_is_written_when_the_font_has_its_letters(self):
        for name in ("Velvet Undertow", "Café Śnieżka", "Ночь", "Νύχτα", "Rock ’n’ Roll – Part 2…"):
            self.assertEqual(cover.said(name), name)
        for name in ("夜の音楽", "Late 🌙", "ليل", "", None):
            self.assertEqual(cover.said(name), "", name)
        self.assertEqual(cover.said("  Two   spaces "), "Two spaces")
        how = {"look": "circle", "songs": []}
        self.assertNotEqual(cover.version(how, "A"), cover.version(how, "B"))

    def test_the_cover_settings_are_gone_and_what_was_chosen_does_no_harm(self):
        self.assertFalse([n for n in mix_settings.SETTINGS if n.startswith("cover") or n == "ai_covers"])
        self.assertEqual(mix_settings.clean({"cover_now": "halftone", "ai_covers": False, "size": 20}), {**mix_settings.defaults(), "size": 20})
        with open(os.path.join(HERE, "..", "beats", "static", "page", "mixes.js"), encoding="utf-8") as page:
            self.assertIsNone(re.search(r"cover_\w+|ai_covers|cover-samples", page.read()))


@unittest.skipIf(Image is None, "Pillow isn't here")
class FromTheMixesOwnPictures(unittest.TestCase):
    def test_every_look_is_drawn_from_many_pictures_a_few_one_or_none(self):
        colours = ("#123A6B", "#B8322A", "#1E7A4C", "#D9A21B", "#0E5E6F")
        for look in cover.LOOKS:
            seen = set()
            for covers, artists in ((3, 5), (2, 2), (1, 0), (0, 1), (2, 0), (0, 0)):
                art = pictures(colours[:covers], colours[:artists])
                for name in ("Velvet Undertow", None):
                    for size in cover.SIZES:
                        got = opened(cover.draw({"look": look}, name, size, art=art))
                        self.assertEqual((got.format, got.size), ("JPEG", (size, size)))
                seen.add(cover.draw({"look": look}, None, 300, art=art))
            self.assertGreaterEqual(len(seen), 2, look)
        self.assertIsNone(cover.load(b"not a picture"))
        self.assertTrue(cover.draw({"look": "circle"}, "No pictures at all"))

    def test_the_looks_differ_and_the_same_mix_gets_the_same_cover(self):
        first, again = ([cover.draw({"look": look}, None, 300, art=pictures()) for look in cover.LOOKS] for _ in range(2))
        self.assertEqual(len(set(first)), 3)
        self.assertEqual(first, again)

    def test_its_colour_is_its_pictures_own_and_a_black_and_white_one_leaves_it_to_the_next(self):
        coloured, grey = cover.load(picture("#123A6B", mark="#205090")), cover.load(picture("#202020", mark="#E0E0E0"))
        blue = cover.lights([coloured])[0]
        self.assertGreater(blue[2], max(blue[0], blue[1]))
        self.assertEqual(cover.lights([grey, coloured])[0], blue)
        for none in ([grey], []):
            self.assertTrue(all(max(c) - min(c) < 40 for c in cover.lights(none)))

    def test_white_words_read_on_the_colour_behind_them_whatever_it_is(self):
        """WCAG's 4.5 to 1, for bright yellow and white as for black, in every way a colour is asked for."""
        def contrast(c):
            return 1.05 / (cover.luminance(c) + 0.05)
        for given in ("ffff00", "ffffff", "000000", "00ff00-ffff00", "ff0000", "0000ff"):
            for c in cover.lights([], given):
                self.assertGreaterEqual(contrast(c), 4.5, (given, c))
        light = pictures(("#FFFFFF", "#FFFF66", "#FFFFFF"), ("#FFFFFF",))
        for look in cover.LOOKS:
            for colours in ("", "glow", "ffff00-ffffff"):
                # One thin letter at the left: the rest of its line is what's behind the words.
                got = opened(cover.draw({"look": look}, "I", 640, art=light, colours=colours)).convert("RGB")
                for x in range(120, 640, 40):
                    for y in range(560, 640, 20):
                        c = got.getpixel((x, y))
                        self.assertGreaterEqual(contrast(c), 4.3, (look, colours, x, y, c))  # JPEG moves a colour a little

    def test_a_glow_and_colours_of_its_own_change_the_picture(self):
        for look in cover.LOOKS:
            three = {cover.draw({"look": look}, "Name", 96, art=pictures(), colours=c) for c in ("", "glow", "ff2d2d-ffd23f")}
            self.assertEqual(len(three), 3, look)
        red = opened(cover.draw({"look": "slices"}, "Name", 300, art=pictures(), colours="ff2d2d")).convert("RGB").getpixel((290, 290))
        self.assertGreater(red[0], red[2] * 2)

    def test_the_pictures_alone_have_no_colour_over_them_or_round_them(self):
        """1.4.3: for the app, which paints its cards itself."""
        def alone(look, size=640, **art):
            return opened(cover.draw({"look": look}, None, size, art=pictures(**art), colours="none")).convert("RGB")

        def near(got, want, by=6):
            self.assertTrue(all(abs(g - w) <= by for g, w in zip(got, want)), (got, want))  # JPEG moves a colour a little
        blue, red, green = (0x12, 0x3A, 0x6B), (0xB8, 0x32, 0x2A), (0x1E, 0x7A, 0x4C)
        # An artist's photo is that photo, to its last corner, where the colour used to run into it.
        photo = alone("portrait", artists=("#123A6B",))
        for at in ((5, 5), (5, 634), (320, 620), (634, 634)):
            near(photo.getpixel(at), blue)
        washed = opened(cover.draw({"look": "portrait"}, None, 640, art=pictures(artists=("#123A6B",)))).convert("RGB")
        self.assertNotEqual(washed.getpixel((5, 634)), photo.getpixel((5, 634)))
        # Three covers side by side, and between them a dark line that's no colour.
        three = alone("slices", artists=())
        for at, want in (((320, 630), blue), ((20, 630), red), ((620, 630), green)):
            near(three.getpixel(at), want)
        darkest = min((three.getpixel((x, 320)) for x in range(100, 300)), key=sum)
        self.assertTrue(max(darkest) < 70 and max(darkest) - min(darkest) < 25, darkest)
        # Artists in discs, on grey, in the same places at every size: whoever asks for them can take them out.
        for size in cover.SIZES:
            discs = alone("circle", size, artists=("#B8322A",) + ("#1E7A4C",) * 4)
            for (x, y, wide), want in zip(cover.DISCS, (red,) + (green,) * 4):
                for by in (-0.42, 0.42):  # the middle one's middle is the made-up picture's lighter disc
                    here = (round(size * (x + wide * by * 0.9)), round(size * y))
                    if 0 <= here[0] < size and (want == red or abs(here[0] / size - 0.5) > 0.32):
                        near(discs.getpixel(here), want, by=40 if size == 96 else 16)
            ground = [discs.getpixel((round(size * x), round(size * y))) for x, y in ((0.5, 0.03), (0.97, 0.5), (0.5, 0.97), (0.03, 0.5))]
            for at in ground:
                self.assertLessEqual(max(at) - min(at), 5, (size, at))  # no hint of a colour (the discs' own, by JPEG)
                near(at, ground[0], by=5)  # and one grey all over

    def test_a_long_name_takes_three_lines_and_the_longest_ends_in_dots(self):
        self.assertEqual(cover.written("On repeat"), (["On repeat"], 96))
        for name in ("Monday Darkroom Rollers", "Kickdrum Freeway Relay", "Deep Rooms, Slow Signal"):
            lines, points = cover.written(name)
            self.assertLessEqual(len(lines), 3)
            self.assertEqual(" ".join(lines), name)
            self.assertGreaterEqual(points, 60)
        lines, _ = cover.written("A name so very long that nobody could ever fit all of it on the cover of a mix, however small it was written")
        self.assertEqual(len(lines), 3)
        for long in (lines, cover.written("Donaudampfschifffahrtselektrizitätenhauptbetriebswerkbauunterbeamtengesellschaft")[0]):
            self.assertTrue(long[-1].endswith("…"), long)

    def test_the_words_stay_clear_of_the_artists(self):
        """However many lines a name takes, there's only the ground behind it."""
        white, seen = pictures((), ("#FFFFFF",) * 3), set()
        for name in ("On repeat", "Forgotten artists", "Monday Darkroom Rollers", "Extraordinary Transcendental Interpretations"):
            lines, points = cover.written(name)
            seen.add(len(lines))
            top = round(640 * (1 - 0.066) - len(lines) * points * 1.02)
            with mock.patch.object(cover, "written", return_value=([""] * len(lines), points)):  # as it's drawn, without the letters
                got = opened(cover.draw({"look": "circle"}, name, 640, art=white)).convert("RGB")
            for x in range(0, 640, 20):
                self.assertLess(cover.luminance(got.getpixel((x, top))), 0.25, (name, x))
        self.assertEqual(seen, {1, 2, 3})

    def test_the_smallest_circle_shows_its_first_artist_alone(self):
        many = pictures((), ("#B8322A", "#1E7A4C", "#123A6B", "#D9A21B", "#0E5E6F"))
        alone = {**many, "artists": many["artists"][:1]}
        small, one = (cover.draw({"look": "circle"}, None, 96, art=a) for a in (many, alone))
        self.assertEqual(small, one)
        # And at any size where it's shown small.
        self.assertEqual(*(cover.draw({"look": "circle"}, None, 300, art=a, tiny=True) for a in (many, alone)))
        self.assertNotEqual(*(cover.draw({"look": "circle"}, None, 300, art=a) for a in (many, alone)))


class TheCoversAddress(test_checks.Service):
    """GET /api/mixes/cover/<key>: the picture of a kept mix, and a plain no for one that isn't kept."""

    def test_a_kept_mix_answers_with_its_picture(self):
        self.start()
        mixes = self.app.mixes
        key = "2026-12-07-daily 1"
        with mixes.store._write():
            # Kept before 1.4, with a style of its own: drawn in the look of its group.
            mixes.store.db.execute("INSERT INTO kept_mixes (user, key, name, about, why, songs, made, cover) VALUES ('', ?, ?, '', '', '[]', ?, ?)",
                                   (key, "Velvet Undertow", mixes.now(), json.dumps({"style": "halftone", "hero": "artist", "inks": ["#112233"]})))
        if Image is not None:
            got = {}
            for more in ("&v=abc", "&name=0", "&colour=ff2d2d", "&colour=nonsense", "&name=0&colour=none"):
                with urllib.request.urlopen(self.base + "/api/mixes/cover/2026-12-07-daily%201?size=96" + more) as answer:
                    self.assertEqual(answer.headers["Content-Type"], "image/jpeg")
                    got[more] = answer.read()
                self.assertEqual(opened(got[more]).size, (96, 96))
            self.assertEqual(got["&v=abc"], mixes.cover("", key, 96))
            self.assertEqual(got["&name=0"], mixes.cover("", key, 96, named=False))
            self.assertEqual(got["&colour=nonsense"], got["&v=abc"])
            self.assertEqual(got["&name=0&colour=none"], mixes.cover("", key, 96, named=False, colours="none"))
            self.assertEqual(len(set(got.values())), 4)
        with self.assertRaises(urllib.error.HTTPError) as no:
            urllib.request.urlopen(self.base + "/api/mixes/cover/nothing")
        self.assertEqual(no.exception.code, 404)


@unittest.skipIf(Image is None, "Pillow isn't here")
class AMixesCover(test_mixes.Library):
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

    def anew(self, art):
        """As after a restart, with the music server's pictures as ``art`` has them."""
        self.mixes.art = art
        self.mixes._drawn.clear()
        self.mixes._last_art = None

    def test_drawn_from_its_songs_covers_or_its_main_artists(self):
        user, mix, songs = self.kept_mix()
        without = self.mixes.cover(user, mix["key"], 300)
        colours = ["#123A6B", "#B8322A", "#1E7A4C", "#D9A21B", "#444444", "#0E5E6F", "#5A2A82"]
        # The first two songs share an album: its cover is one picture, not two.
        covers = {song: picture(colours[max(0, i - 1) % len(colours)]) for i, song in enumerate(songs)}
        self.anew(self.Art(covers, {song: picture(colours[i % 7], mark="#202020") for i, song in enumerate(songs)}))
        drawn = self.mixes.cover(user, mix["key"], 300)
        self.assertNotEqual(drawn, without)
        for look, needs in cover.NEEDS.items():
            got = self.mixes._art_of(songs, look)
            self.assertEqual((len(got["covers"]), len(got["artists"])), needs, look)
        # Asked for again, nothing is fetched or drawn anew: other pictures on the server show in the next mixes (0.90).
        asked = len(self.mixes.art.asked)
        self.assertEqual(self.mixes.cover(user, mix["key"], 300), drawn)
        self.assertEqual(len(self.mixes.art.asked), asked)

    def test_without_pictures_or_with_the_server_away_its_colour_alone(self):
        user, mix, songs = self.kept_mix()
        plain = self.mixes.cover(user, mix["key"], 300)
        self.assertTrue(plain)
        for there in (self.Art({}), self.Art({}, down=True)):
            self.anew(there)
            self.assertEqual(self.mixes.cover(user, mix["key"], 300), plain)
        # A server that gives the cover again where it has no artist's picture: that isn't an artist's picture.
        same = picture("#123A6B")
        self.anew(self.Art({songs[0]: same}, {songs[0]: same}))
        got = self.mixes._art_of(songs, "circle")
        self.assertEqual((len(got["covers"]), got["artists"]), (1, []))

    def looks(self, answer):
        return {m["key"]: self.mixes.kept(answer["user"], m["key"])[0]["cover"]["look"] for s in answer["shelves"] for m in s["mixes"]}

    def test_each_mix_has_the_look_of_its_group_and_says_whether_its_name_fits(self):
        user, _, _ = self.kept_mix()
        answer = self.make()
        looks = self.looks(answer)
        for shelf in answer["shelves"]:
            for m in shelf["mixes"]:
                self.assertEqual((m["covered"], m["cover_named"]), ("beats", True))
                self.assertTrue(m["cover"].startswith("api/mixes/cover/"), m["cover"])
                self.assertNotIn("design", m)  # the answer says where the picture is, not how it's drawn
                self.assertEqual(looks[m["key"]], cover.SHELVES[shelf["key"]])
        self.assertEqual([m["cover"] for s in answer["shelves"] for m in s["mixes"]], [m["cover"] for s in self.make()["shelves"] for m in s["mixes"]])
        self.assertIsNone(self.mixes.cover(user, "no-such-mix"))
        # All in one row: each keeps the look of the group it's from.
        self.mixes.set_settings(user, {"together": True, "together_count": 20})
        row = self.make()
        self.assertEqual(len(row["shelves"]), 1)
        self.assertLessEqual(self.looks(row).items(), looks.items())

    def test_a_cover_asked_for_again_is_given_without_reading_its_pictures_again(self):
        """0.89.1: each ask for a cover fetched and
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

    def test_mixes_made_again_the_same_day_have_their_covers_drawn_ahead_too(self):
        """1.12.1: they have the same keys, so theirs counted as drawn, and were drawn when the app asked."""
        import tempfile

        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-11-10 06:50")
        with tempfile.TemporaryDirectory() as folder:
            self.mixes.cover_dir, self.mixes.background = os.path.join(folder, "mix-covers"), False

            def covers(answer):
                return {m["key"]: m["cover"] for sh in answer["shelves"] for m in sh["mixes"]}
            first = self.make()
            for _ in range(20):  # until one of them is another
                self.mixes.again(first["user"])
                second = self.make()
                if any(covers(second).get(key, cover) != cover for key, cover in covers(first).items()):
                    break
            self.assertEqual(set(covers(second)), set(covers(first)))
            self.assertNotEqual(covers(second), covers(first))
            with mock.patch.object(cover, "draw", side_effect=AssertionError("drawn when asked for")):
                for key in covers(second):
                    self.assertTrue(self.mixes.cover(second["user"], key, 300, named=False, colours="none"))
                with mock.patch.object(self.mixes, "cover") as looked:
                    self.make()  # the same set: nothing to do
                looked.assert_not_called()
            # Drawn again next time when it went wrong, but not for another set's drawing that went wrong meanwhile.
            sets = [{"shelves": [{"mixes": [{"key": "a", "cover": f"a?v={n}"}]}]} for n in (1, 2)]
            with mock.patch.object(self.mixes, "cover", side_effect=OSError("no disk")) as looked, self.assertLogs("siansa_beats", "ERROR"):
                self.mixes.covers_ahead("max", sets[0], sizes=((300, False, ""),))
                self.mixes.covers_ahead("max", sets[0], sizes=((300, False, ""),))
            self.assertEqual(looked.call_count, 2)

            def goes_wrong_after_the_next(*args):
                with mock.patch.object(self.mixes, "cover"):
                    self.mixes.covers_ahead("max", sets[1], sizes=((300, False, ""),))
                raise OSError("no disk")
            with mock.patch.object(self.mixes, "cover", side_effect=goes_wrong_after_the_next), self.assertLogs("siansa_beats", "ERROR"):
                self.mixes.covers_ahead("max", sets[0], sizes=((300, False, ""),))
            with mock.patch.object(self.mixes, "cover") as looked:
                self.mixes.covers_ahead("max", sets[1], sizes=((300, False, ""),))
            looked.assert_not_called()

    def test_covers_are_kept_in_the_data_folder_and_drawn_ahead_for_the_mixes_of_now(self):
        """0.90: covers are kept, drawn as a job of their own, and only for the time of day shown, not all ten."""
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
                # The pictures alone, as the app asks for them (1.4.3).
                self.assertTrue(self.mixes.cover(answer["user"], keys[0], 300, named=False, colours="none"))
            # Nor does it wait behind one being drawn (1.9.1).
            self.mixes._drawn.clear()
            read = []
            with self.mixes._draw_lock:
                reading = threading.Thread(target=lambda: read.append(self.mixes.cover(answer["user"], keys[0], 300)), daemon=True)
                reading.start()
                reading.join(5)
                self.assertEqual(read, [first])
            # In colours asked for it's drawn, and not kept on the disk: there's no end to those.
            kept = set(os.listdir(self.mixes.cover_dir))
            for n in range(5):
                self.assertTrue(self.mixes.cover(answer["user"], keys[0], 96, colours=f"ff{n:04x}"))
            self.assertEqual(set(os.listdir(self.mixes.cover_dir)), kept)
            # Kept as long as the mixes are, then let go of.
            self.assertEqual(self.mixes.tidy_covers(), 0)
            old = time.time() - (self.mixes.keep_days() + 2) * 86400
            for name in os.listdir(self.mixes.cover_dir)[:2]:
                os.utime(os.path.join(self.mixes.cover_dir, name), (old, old))
            self.assertEqual(self.mixes.tidy_covers(), 2)

    def test_the_ais_names_and_the_covers_outlast_a_restart(self):
        """0.90: after a restart the AI named every mix again, and each cover changed under the listener."""
        from beats import mixes as mixes_module

        class Namer:
            ready, asked = True, 0

            def name_mixes(self, described, taken=()):
                Namer.asked += 1
                return {d["id"]: {"name": f"Name {d['id']}"} for d in described}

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


if __name__ == "__main__":
    unittest.main()
