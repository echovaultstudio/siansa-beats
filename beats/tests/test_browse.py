"""0.84: Browse. The owner, 7 Dec: "I don't want a crazy long list… search from a-z or manual search for artist songs
or albums". Artists and albums are grouped by the service, by a letter or a search, a page at a time."""

import os
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from beats import web  # noqa: E402
from beats.store import Store  # noqa: E402

SONGS = [  # id, title, artist, album, state
    ("1", "Calm Before", "Cobalt Parade", "City of Glass", "done"),
    ("2", "Second Rivers", "cobalt parade", "City of Glass", "done"),  # the same artist, written another way
    ("3", "Lost Summers", "Cobalt Parade", "After Hours", "failed"),
    ("4", "Cinder", "Copper Lanterns", "Cold Harbour", "done"),
    ("5", "Ash", "Amber Fields", "After Hours", "queued"),  # another artist's album of the same name
    ("6", "99 Problems", "2 Many Names", "100% Hits", "done"),
    ("7", "Élan", "Älva", "Cold Harbour", "done"),
    ("8", "No Tags", " ", None, "done"),
]


class BrowseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.store = Store(os.path.join(folder, "beats.db"))
        with self.store._write():
            for song_id, title, artist, album, state in SONGS:
                self.store.db.execute("INSERT INTO songs (id, title, artist, album) VALUES (?, ?, ?, ?)", (song_id, title, artist, album))
                self.store.db.execute("INSERT INTO jobs (song_id, state) VALUES (?, ?)", (song_id, state))

    def names(self, *args, **more):
        return [r["name"] for r in self.store.browse(*args, **more)["rows"]]

    def test_artists_are_grouped_whatever_their_case_with_their_counts(self):
        found = self.store.browse("artists")
        self.assertEqual([r["name"] for r in found["rows"]], ["", "2 Many Names", "Amber Fields", "Cobalt Parade", "Copper Lanterns", "Älva"])
        self.assertEqual(found["total"], 6)
        cobalt = next(r for r in found["rows"] if r["name"] == "Cobalt Parade")
        self.assertEqual((cobalt["songs"], cobalt["others"], cobalt["done"], cobalt["failed"]), (3, 2, 2, 1))
        self.assertEqual(found["letters"], ["#", "A", "C"])  # a number, no name and Ä are filed under #

    def test_a_letter_a_search_and_what_needs_a_look(self):
        self.assertEqual(self.names("artists", "c"), ["Cobalt Parade", "Copper Lanterns"])
        self.assertEqual(self.names("artists", "#"), ["", "2 Many Names", "Älva"])
        self.assertEqual(self.names("artists", find="lant"), ["Copper Lanterns"])
        self.assertEqual(self.names("artists", look=True), ["Cobalt Parade"])
        self.assertEqual(self.names("artists", find="100%"), [])  # % is a sign here, not "anything"
        # The letters there are stay the same whichever is asked for, so the others can still be picked.
        self.assertEqual(self.store.browse("artists", "c")["letters"], ["#", "A", "C"])

    def test_a_page_of_the_whole_list_is_the_same_as_reading_it(self):
        """0.101.2, the owner's log, 13 Dec 2026: the artist list took 2.2 s at each opening on 47,562 songs (every
        song read three times). The whole list is now read once and kept; a page of it must be what was given."""
        with self.store._write():  # names whose first letter SQLite and Python turn to capitals differently
            for n, artist in enumerate(("ırmak", "ſtrange", "étoile", "zed", "Zed Two", "_under", "ßeta")):
                self.store.db.execute("INSERT INTO songs (id, title, artist, album) VALUES (?, ?, ?, ?)", (f"x{n}", "T", artist, f"Album {n % 3}"))
                self.store.db.execute("INSERT INTO jobs (song_id, state) VALUES (?, ?)", (f"x{n}", "failed" if n % 2 else "done"))
        for kind in ("artists", "albums"):
            whole = self.store.browse_all(kind)
            before = [dict(g) for g in whole]
            for letter in (None, "", "a", "C", "z", "s", "i", "#", "1", "é", " c "):
                for look in (False, True):
                    for limit, offset in ((25, 0), (2, 0), (2, 2), (3, 4), (200, 0), (5, 50)):
                        self.assertEqual(self.store.browse_page(whole, kind, letter, look, limit, offset),
                                         self.store.browse(kind, letter, None, look, None, None, limit, offset),
                                         (kind, letter, look, limit, offset))
            self.assertEqual(whole, before)  # the kept list isn't changed by taking a page from it

    def test_albums_and_an_artists_albums(self):
        found = {r["name"]: r for r in self.store.browse("albums")["rows"]}
        self.assertEqual(found["City of Glass"]["artist"], "Cobalt Parade")
        self.assertIsNone(found["After Hours"]["artist"])  # two artists have one
        self.assertEqual(found["After Hours"]["others"], 2)
        self.assertEqual(self.names("albums", artist="Cobalt Parade"), ["After Hours", "City of Glass"])
        self.assertEqual(self.store.browse("albums", artist="Cobalt Parade")["rows"][0]["songs"], 1)
        self.assertEqual(self.names("albums", find="copper"), ["Cold Harbour"])  # by its artist too

    def test_a_page_at_a_time(self):
        first = self.store.browse("artists", limit=2)
        self.assertEqual(([r["name"] for r in first["rows"]], first["total"]), (["", "2 Many Names"], 6))
        self.assertEqual(self.names("artists", limit=2, offset=4), ["Copper Lanterns", "Älva"])

    def test_the_songs_of_an_album_an_artist_or_a_letter(self):
        titles = lambda **how: [r["title"] for r in self.store.overview("m", **how)]  # noqa: E731
        self.assertEqual(titles(album="After Hours"), ["Ash", "Lost Summers"])
        self.assertEqual(titles(album="After Hours", artist="cobalt parade"), ["Lost Summers"])
        self.assertEqual(titles(letter="C"), ["Calm Before", "Cinder"])
        self.assertEqual(titles(letter="#"), ["99 Problems", "Élan"])
        self.assertEqual(titles(album=""), ["No Tags"])  # the songs without an album

    def test_the_page_lists_a_few_at_a_time_and_asks_the_service_for_the_rest(self):
        page = web.whole("page")
        self.assertEqual(re.search(r"const SHOWN = (\d+);", page).group(1), "25")
        self.assertIn('<a href="#songs" data-view="songs">Browse</a>', page)  # the old address still opens it
        for part in ('data-kind="artists"', 'data-kind="albums"', 'data-kind="songs"', 'id="br-letters"', 'id="br-more"', "api/browse?"):
            self.assertIn(part, page)


if __name__ == "__main__":
    unittest.main()
