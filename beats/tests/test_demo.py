"""The demo of the page (demo/): it still fits the page it's made from. The demo itself is built by the Checks
workflow (demo/build.py), which is the check that it works."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "demo"))
sys.path.insert(0, HERE)

import build  # noqa: E402
import library  # noqa: E402


class TheDemo(unittest.TestCase):
    def setUp(self):
        from beats import web

        self.page = web.whole("page")

    def test_every_address_the_page_names_is_one_the_demo_knows(self):
        known = set().union(*build.ADDRESSES.values())
        new = sorted(build.named(self.page) - known)
        self.assertEqual(new, [], "The page asks for something the demo can't answer: teach demo/shim.js, then name it in "
                                  "ADDRESSES (demo/build.py)")
        gone = sorted(known - build.named(self.page))
        self.assertEqual(gone, [], "ADDRESSES (demo/build.py) names what the page no longer asks for")

    def test_the_places_the_demo_takes_over_are_there_once(self):
        # Pictures and the player are the page's own lines, swapped for the demo's when it's built.
        self.assertEqual(self.page.count(build.ART), 1)
        self.assertEqual(self.page.count(build.AUDIO), 1)
        self.assertEqual([weight for weight, _ in build.FONT.findall(self.page)], ["400", "500", "600", "700", "800"])
        self.assertEqual((self.page.count("<script>"), self.page.count("</script>")), (1, 1))

    def test_the_made_up_library_is_the_same_each_time_and_no_song_twice(self):
        songs = library.catalog()
        self.assertEqual(songs, library.catalog())
        self.assertEqual(len({s["id"] for s in songs}), len(songs))
        self.assertEqual(len({s["title"] for s in songs}), len(songs))
        self.assertEqual({s["kind"] for s in songs}, set(library.KINDS))

    def test_discover_goes_on_the_librarys_artists_and_suggests_only_others(self):
        mine = {artist for artist, _, _ in library.ARTISTS}
        d = library.DISCOVER
        self.assertLessEqual({name for name, _ in d["seeds"]}, mine)
        self.assertFalse({name for name, *_ in d["artists"]} & mine, "Discover suggests an artist the library has")
        for _, like, _, _ in d["artists"]:
            self.assertLessEqual(set(like), mine)
        have = {(artist, album) for artist, _, albums in library.ARTISTS for album, _ in albums}
        for artist, _, _, rows in d["missing"]:
            self.assertIn(artist, mine)
            self.assertFalse({(artist, title) for title, _, _ in rows} & have, "a missing album the library has")
        self.assertLessEqual({artist for artist, *_ in d["releases"]}, mine)

    def test_a_picture_is_the_same_each_time_and_a_real_jpeg(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow isn't installed")
        import pictures

        for drawn in (pictures.cover("Halden Vale", "Low Sun"), pictures.artist("Halden Vale")):
            self.assertEqual(drawn[:3], b"\xff\xd8\xff")
        first, again = pictures.cover("Halden Vale", "Low Sun"), pictures.cover("Halden Vale", "Low Sun")
        self.assertEqual(first, again)
        self.assertNotEqual(first, pictures.cover("Halden Vale", "Glass Rivers"))
        self.assertTrue(pictures.small(pictures.artist("Halden Vale"), 120).startswith("data:image/webp;base64,"))

    def test_an_answers_key_leaves_out_what_the_page_adds_of_its_own(self):
        self.assertEqual(build.key_of("/api/listens?tz=Europe%2FLondon&year=2026&user=demo&month=3&server=main"),
                         "api/listens?month=3&year=2026")
        self.assertEqual(build.key_of("/api/status"), "api/status")


if __name__ == "__main__":
    unittest.main()
