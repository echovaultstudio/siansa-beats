"""Discover worked out here (beats/discover.py, 0.91): who it goes on, artists like theirs, new releases and missing
albums, and when it's worked out again."""

import datetime
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import discover as D  # noqa: E402
from beats import listens as L  # noqa: E402
from beats.store import Store  # noqa: E402
from beats.vault import Vault  # noqa: E402


def at(text):
    return int(datetime.datetime.fromisoformat(text).replace(tzinfo=datetime.timezone.utc).timestamp())


def album(i, title, released="2026-01-01", kind="album"):
    return {"id": i, "title": title, "released": released, "kind": kind, "cover": None, "link": f"https://www.deezer.com/album/{i}"}


class FakeDeezer:
    """Deezer's stand-in: artists by name, who's related to whom and their albums; counts what it's asked."""

    def __init__(self):
        self.artists = {}
        self.related_to = {}
        self.albums_of = {}
        self.asked = []

    def add(self, i, name, photo=True):
        self.artists[D.name_key(name)] = {"id": i, "name": name, "photo": f"https://cdn/{i}.jpg" if photo else None,
                                          "albums": 3, "fans": 100, "link": f"https://www.deezer.com/artist/{i}"}
        return i

    def find(self, name):
        self.asked.append(("find", name))
        return self.artists.get(D.name_key(name))

    def related(self, i, limit=20):
        self.asked.append(("related", i))
        return [self.artists[D.name_key(n)] for n in self.related_to.get(i, [])]

    def albums(self, i, limit=100):
        self.asked.append(("albums", i))
        return self.albums_of.get(i, [])


class Words(unittest.TestCase):
    def test_two_releases_of_one_album_are_one_album(self):
        self.assertEqual(D.words("Fabric Presents RTRN II Fabric"), D.words("fabric presents Chase & Status RTRN II FABRIC (Mixed)", "Chase & Status"))
        self.assertTrue(D.had("Obsidian (Deluxe Edition)", "Northlane", ["Obsidian"]))
        self.assertTrue(D.had("Sigur Rós – Ágætis byrjun [2019 Remaster]", "Sigur Rós", ["Agaetis Byrjun"]))
        # Remixes or a concert are other music.
        self.assertFalse(D.had("Count On Me (Remixes)", "X", ["Count On Me"]))
        self.assertFalse(D.had("Obsidian (Live)", "Northlane", ["Obsidian"]))
        # A single of a song you have on an album isn't missing.
        self.assertTrue(D.had("LOTUS", "X", ["LOVE IS GOD"], songs=["Lotus"]))
        # A whole album named after its title track, which you have as a single, is still missing (Gitar, #225).
        self.assertFalse(D.had("Obsidian", "Northlane", ["Singles"], songs=["Obsidian"], kind="album"))
        self.assertTrue(D.had("Obsidian", "Northlane", ["Singles"], songs=["Obsidian"], kind="single"))
        # A sequel is another album.
        self.assertFalse(D.had("Greatest Hits II", "X", ["Greatest Hits"]))
        self.assertFalse(D.had("Brand New Machine Vol. 2", "X", ["Brand New Machine"]))
        self.assertTrue(D.had("Greatest Hits (Remastered)", "X", ["Greatest Hits"]))
        self.assertTrue(D.had("Greatest Hits Vol. 2", "X", ["Greatest Hits Volume 2"]))  # one word, two spellings
        self.assertTrue(D.had("Part 1", "X", ["Pt. 1"]))

    def test_missing_albums_and_new_releases(self):
        theirs = [album(1, "Obsidian", "2022-04-22"), album(2, "5G", "2021-03-12", "ep"), album(3, "Mirror's Edge", "2015-07-24"),
                  album(4, "Clarity", "2026-11-20", "single"), album(5, "Best Of", "2026-11-30", "compile"),
                  album(6, "Obsidian (Deluxe)", "2023-01-01")]
        have, total, gone = D.missing(theirs, ["Obsidian", "Mirrors Edge"], "Northlane")
        self.assertEqual((have, total), (2, 3))
        self.assertEqual([a["title"] for a in gone], ["5G"])
        new = D.fresh(theirs, ["Obsidian"], datetime.date(2026, 12, 8), "Northlane")
        self.assertEqual([a["title"] for a in new], ["Clarity"])  # a compilation isn't new music


class Seeds(unittest.TestCase):
    def test_this_months_favourites_lead_and_old_ones_still_come(self):
        month = [{"artist": "Hozier", "listens": 40}, {"artist": "Northlane", "listens": 10}]
        every = [{"artist": "Radiohead", "listens": 900}, {"artist": "hozier", "listens": 300}, {"artist": "Northlane", "listens": 30}]
        found = D.seeds(month, every)
        self.assertEqual([s["name"] for s in found], ["Hozier", "Radiohead", "Northlane"])
        self.assertEqual((found[0]["month"], found[0]["all"]), (40, 300))
        self.assertLessEqual(found[1]["weight"], D.ALL_TIME)
        self.assertEqual(len(D.seeds(month, every, most=1)), 1)

    def test_artists_played_more_lead_to_more(self):
        a = {"name": "A", "photo": "p"}
        related = {"heavy": [{"name": "Near", "photo": "p"}, {"name": "Far", "photo": "p"}],
                   "light": [{"name": "Other", "photo": "p"}, {"name": "Far", "photo": "p"}, {"name": "Mine", "photo": "p"},
                             {"name": "Blank", "photo": None}, {"name": "heavy", "photo": "p"}]}
        ranked = D.rank(related, {"heavy": 1.0, "light": 0.2}, {"mine"})
        self.assertEqual([r["name"] for r in ranked], ["Near", "Far", "Other"])
        self.assertEqual(ranked[1]["because"], ["heavy", "light"])  # the strongest first
        self.assertEqual(len(D.rank(related, {"heavy": 1.0}, set(), most=1)), 1)
        self.assertEqual(D.visible({"artists": [a, {"name": "B"}]}, ["a"])["artists"], [{"name": "B"}])


class Working(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(os.path.join(self.tmp, "beats.db"))
        self.addCleanup(self.store.close)
        self.now = at("2026-12-08T12:00:00")
        self.listens = L.Listens(self.store, Vault(self.tmp), now=lambda: self.now)
        self.deezer = FakeDeezer()
        self.discover = D.Discover(self.store, self.listens, self.deezer, now=lambda: self.now, background=False)
        song = {"duration": 200.0, "suffix": "flac", "path": None, "tag_bpm": None}
        self.store.add_songs([{**song, "id": "1", "title": "Take Me to Church", "artist": "Hozier", "album": "Hozier"},
                              {**song, "id": "2", "title": "Baby Shark", "artist": "Pinkfong", "album": "Songs"}])
        self.store.add_songs([{**song, "id": "k2", "title": "Baby Shark", "artist": "Pinkfong", "album": "Songs"}], server="kids")
        rows = [{"at": self.now - 86400 * d, "artist": "Hozier", "title": "Take Me to Church"} for d in range(1, 6)]
        rows += [{"at": self.now - 86400, "artist": "Pinkfong", "title": "Baby Shark"}]
        self.listens.add("max", rows)
        hozier = self.deezer.add(10, "Hozier")
        self.deezer.add(11, "Dermot Kennedy")
        self.deezer.add(12, "Pinkfong")
        self.deezer.add(13, "Cocomelon")
        self.deezer.related_to = {hozier: ["Dermot Kennedy", "Pinkfong"], 12: ["Cocomelon"]}
        self.deezer.albums_of = {hozier: [album(1, "Hozier (Deluxe)"), album(2, "Wasteland, Baby!", "2019-03-01"),
                                          album(3, "Unreal Unearth: Unending", "2026-12-01", "ep")]}

    def test_works_it_out_and_says_which_servers(self):
        answer = self.discover.answer("max")
        self.assertIsNotNone(answer["made"])
        self.assertEqual([s["name"] for s in answer["seeds"]], ["Hozier", "Pinkfong"])
        self.assertEqual(answer["seeds"][1]["servers"], ["kids", "main"])
        artists = {a["name"]: a for a in answer["artists"]}
        self.assertEqual(sorted(artists), ["Cocomelon", "Dermot Kennedy"])  # Pinkfong is in the library
        self.assertEqual(artists["Dermot Kennedy"]["because"], ["Hozier"])
        self.assertEqual(artists["Dermot Kennedy"]["servers"], ["main"])
        self.assertEqual([r["title"] for r in answer["releases"]], ["Unreal Unearth: Unending"])
        hozier = next(m for m in answer["missing"] if m["artist"] == "Hozier")
        self.assertEqual((hozier["have"], hozier["total"], [a["title"] for a in hozier["albums"]]), (1, 3, ["Unreal Unearth: Unending", "Wasteland, Baby!"]))

    def test_kept_until_the_next_night_and_only_for_who_asked(self):
        self.discover.answer("max")
        asked = len(self.deezer.asked)
        self.discover.answer("max")
        self.assertEqual(len(self.deezer.asked), asked)  # kept
        self.assertEqual(self.discover.nightly("UTC"), 0)
        self.now = at("2026-12-09T02:30:00")
        self.assertEqual(self.discover.nightly("UTC"), 0)  # not yet night's end
        self.now = at("2026-12-09T03:10:00")
        self.assertEqual(self.discover.nightly("UTC"), 1)
        self.assertGreater(len(self.deezer.asked), asked)
        self.now += 15 * 86400  # not asked for since: no longer worked for
        self.assertEqual(self.discover.nightly("UTC"), 0)

    def test_an_artist_that_isnt_for_them_goes(self):
        self.discover.answer("max")
        self.discover.hide("max", "dermot kennedy")
        self.assertEqual([a["name"] for a in self.discover.answer("max")["artists"]], ["Cocomelon"])

    def test_deezer_going_away_partway_keeps_what_was_there_and_waits_before_trying_again(self):
        before = self.discover.answer("max")["artists"]
        self.assertTrue(before)

        def broken(*_a, **_k):
            raise OSError("quota")
        self.deezer.related = broken
        self.deezer.albums = broken
        self.now = at("2026-12-09T04:00:00")
        self.assertEqual(self.discover.answer("max")["artists"], before)  # the artists were found, the rest failed
        asked = len(self.deezer.asked)
        self.now += 60
        self.discover.answer("max")
        self.assertEqual(len(self.deezer.asked), asked)  # not tried again straight away
        self.assertEqual(self.discover.nightly("UTC"), 0)
        self.now += D.RETRY_SECONDS
        self.discover.answer("max")
        self.assertGreater(len(self.deezer.asked), asked)

    def test_only_the_albums_failing_keeps_what_was_there(self):
        before = self.discover.answer("max")
        self.assertTrue(before["missing"])

        def broken(*_a, **_k):
            raise OSError("quota")
        self.deezer.albums = broken  # the related artists answer, every album question fails
        self.now = at("2026-12-09T04:00:00")
        after = self.discover.answer("max")
        self.assertEqual((after["missing"], after["releases"]), (before["missing"], before["releases"]))

    def test_deezer_out_of_reach_keeps_what_was_there(self):
        self.discover.answer("max")
        before = self.discover.answer("max")["artists"]

        def broken(*_a, **_k):
            raise OSError("no network")
        self.deezer.find = broken
        self.now = at("2026-12-09T04:00:00")
        self.discover.answer("max")  # worked again and failed: what was kept stays
        self.assertTrue(before)
        self.assertEqual(self.discover.answer("max")["artists"], before)



class ConcertsGoneTest(unittest.TestCase):
    """Concerts were taken out in 0.94.0: what they kept goes on the first start, Discover's own settings stay."""

    def test_what_concerts_kept_is_removed(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "beats.db")
        import sqlite3
        db = sqlite3.connect(path)
        db.executescript("""
            CREATE TABLE concerts_kept (user TEXT, at REAL, answer TEXT);
            CREATE TABLE concerts_artists (artist TEXT PRIMARY KEY, ended INTEGER, photo TEXT);
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
            INSERT INTO settings VALUES ('concerts', '{"town": "Helsinki"}'), ('concerts_last', '1'),
                ('concerts_next:max', '3'), ('concerts_favourites:max', '{}'), ('discover_asked', '{}');
        """)
        db.commit()
        db.close()
        store = Store(path)
        tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertFalse({"concerts_kept", "concerts_artists"} & tables)
        keys = [r[0] for r in store.db.execute("SELECT key FROM settings")]
        self.assertIn("discover_asked", keys)
        self.assertEqual([], [k for k in keys if k.startswith("concerts")])


if __name__ == "__main__":
    unittest.main()
