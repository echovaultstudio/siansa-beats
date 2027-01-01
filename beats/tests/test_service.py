"""The service end to end without the model: Navidrome is tests/fakes.py, and a stand-in tracker
gives each song the beats of its known tempo. The model itself is checked by e2e.py in the Docker image."""

import base64
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.parse
import urllib.request

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from beats import __version__, grid  # noqa: E402
from beats import ai as A  # noqa: E402
from beats.server import App, Config, _Server, make_server  # noqa: E402

# The status waits only 0.2 s for its numbers (0.93.3), so a busy machine answers with the last ones; these tests read
# the numbers straight after a change, so they wait as long as it takes (#234: a slow runner saw 2 styles of 3).
App.STATUS_SETTLE = 10
from beats.store import Store  # noqa: E402
from beats.worker import Worker  # noqa: E402
from beats.subsonic import Subsonic, SubsonicError  # noqa: E402
from fakes import PASSWORD, TOKEN, USER, FakeServer, uses_written  # noqa: E402

CATALOG = [
    {"id": "t140", "title": "Control", "artist": "Ecsape", "genre": "Trance", "bpm": 140, "duration": 60,
     "expect_bpm": 140.0, "expect_bar": 4, "plugin": {"intro_bpm": 187.1, "outro_bpm": 140.1}},
    {"id": "t122", "title": "Deep", "artist": "House Test", "genre": "House", "bpm": 61, "duration": 50,
     "expect_bpm": 122.0, "expect_bar": 4, "plugin": None},
    {"id": "t96w", "title": "Waltz", "artist": "Three", "genre": "Pop", "bpm": None, "duration": 40,
     "expect_bpm": 96.0, "expect_bar": 3, "plugin": None},
    {"id": "bad", "title": "Broken", "artist": "Nobody", "genre": "", "bpm": None, "duration": 30,
     "expect_bpm": None, "expect_bar": None, "plugin": None},
]




class _Taxonomy:
    """Matches no tag: enough for the agreement to be counted."""

    def match(self, label):
        return set(), set()


D_TAXONOMY = _Taxonomy()

class FakeStyle:
    """The style model's stand-in: Control sounds like trance, Deep like deep house, Waltz like trance too (its Pop
    tag is wrong)."""

    HEARD = {"t140": [("Electronic---Trance", 0.71), ("Electronic---Progressive Trance", 0.4)],
             "t122": [("Electronic---Deep House", 0.66), ("Electronic---House", 0.5)],
             "t96w": [("Electronic---Trance", 0.55), ("Pop---Ballad", 0.1)]}

    def __init__(self, models_dir, on=True, spec=None):
        from beats import style as style_module

        self.models_dir = models_dir
        self.spec = spec or style_module.MODELS["effnet"]
        os.makedirs(models_dir, exist_ok=True)
        labels = sorted({l for heard in self.HEARD.values() for l, _ in heard} | {"Rock---Punk", "Pop---Pop Rock"})
        with open(os.path.join(models_dir, "discogs-effnet-bs64-1.json"), "w") as f:
            json.dump({"classes": labels}, f)
        self.on, self.loaded, self.load_seconds, self.calls = on, False, 0.01, []

    def unload(self):
        self.loaded = False

    @property
    def available(self):
        return self.on

    def __call__(self, samples, rate=16_000):
        self.loaded = True
        self.calls.append((samples.song_id, rate))
        return self.HEARD.get(samples.song_id, [])

    def both(self, samples, rate=16_000):
        return {"gpu": None, "cpu": self.HEARD.get(samples.song_id, [])}


class Samples:
    """What the stand-in decode gives: the song's id, and its length in samples."""

    def __init__(self, song_id, seconds):
        self.song_id, self.seconds = song_id, seconds

    def __len__(self):
        return int(self.seconds * 22_050)


def fake_decode(path):
    with open(path) as f:
        song_id = f.read().strip()
    song = next(s for s in CATALOG if s["id"] == song_id)
    if song_id == "bad":
        raise RuntimeError("ffmpeg couldn't read the song: invalid data")
    return Samples(song_id, song["duration"])


def fake_sound(path, samples, rate):
    """Stands in for the loudness, fades and key measure: the stand-in files aren't audio."""
    song_id = samples.song_id
    if song_id == "t96w":
        raise RuntimeError("ffmpeg couldn't read the song for its loudness: nope")
    return {"ref_lufs": -9.5 if song_id == "t140" else -12.25, "start_ramp": "xAAA", "end_ramp": "xAAB",
            "duration_ms": int(samples.seconds * 1000), "key": "A", "scale": "minor", "key_strength": 0.8,
            # 0.74: each end's key and sound; the start's key isn't clear
            "intro_key": None, "intro_scale": None, "outro_key": "C", "outro_scale": "major",
            "intro_sound": [1.5, -1.5], "outro_sound": [-0.5, 0.5]}


class FakeTracker:
    loaded = True
    load_seconds = 0.1

    def __init__(self):
        self.calls = 0
        self.delay = 0.0

    def __call__(self, samples):
        self.calls += 1
        time.sleep(self.delay)
        song = next(s for s in CATALOG if s["id"] == samples.song_id)
        period = 60.0 / song["expect_bpm"]
        beats = [round((0.3 + i * period) / 0.02) * 0.02 for i in range(int((song["duration"] - 0.5) / period))]
        return beats, beats[::song["expect_bar"]]


def make_library(folder):
    for song in CATALOG:
        song["file"] = f"{song['id']}.flac"
        with open(os.path.join(folder, song["file"]), "w") as f:
            f.write(song["id"])
    with open(os.path.join(folder, "catalog.json"), "w") as f:
        json.dump(CATALOG, f)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.music = os.path.join(self.tmp, "music")
        os.makedirs(self.music)
        make_library(self.music)
        self.fake = FakeServer(self.music).start()

    def tearDown(self):
        self.fake.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class SubsonicTest(Base):
    def test_reads_libraries_songs_and_files_with_a_token_login(self):
        nd = Subsonic(self.fake.url, USER, PASSWORD)
        self.assertEqual(nd.ping()["type"], "navidrome")
        self.assertEqual(nd.libraries(), [{"id": "1", "name": "Music"}, {"id": "2", "name": "Compilations"}])
        songs = nd.all_songs("1")
        self.assertEqual([s["id"] for s in songs], ["t140", "t122", "t96w", "bad"])
        self.assertEqual(songs[0]["tag_bpm"], 140.0)
        self.assertEqual(songs[0]["genres"], ["Trance"])
        self.assertIsNone(songs[2]["tag_bpm"])
        self.assertEqual(nd.song("t122")["title"], "Deep")
        path = os.path.join(self.tmp, "x")
        self.assertEqual(nd.download("t140", path), 4)
        with open(path) as f:
            self.assertEqual(f.read(), "t140")
        # The password itself is never sent: only a salted token.
        self.assertTrue(all("p" not in q and q["u"] == USER and "t" in q for _, q in self.fake.requests
                            if _.startswith("/rest/")))

    def test_errors_say_what_went_wrong(self):
        with self.assertRaisesRegex(SubsonicError, "Wrong username or password"):
            Subsonic(self.fake.url, USER, "wrong").ping()
        with self.assertRaisesRegex(SubsonicError, "isn't set up"):
            Subsonic("", "", "").ping()
        with self.assertRaisesRegex(SubsonicError, "getSong: Song not found"):
            Subsonic(self.fake.url, USER, PASSWORD).song("missing")
        with self.assertRaises(SubsonicError):
            Subsonic("http://127.0.0.1:9", USER, PASSWORD, timeout=2).ping()

    def test_genres_from_a_single_genre_field(self):
        from beats.subsonic import song_from

        self.assertEqual(song_from({"id": "a", "genre": "Electronic/Trance; Dance"})["genres"],
                         ["Electronic", "Trance", "Dance"])
        self.assertEqual(song_from({"id": "a", "genre": "Pop", "genres": [{"name": "Pop"}, {"name": "Rock"}]})["genres"],
                         ["Pop", "Rock"])


class LogTest(unittest.TestCase):
    def test_secrets_are_taken_out(self):
        from beats.log import redact

        self.assertEqual(redact("http://nd:4533/rest/stream?u=max&t=abc123&s=x9&v=1.16.1&id=5"),
                         "http://nd:4533/rest/stream?u=max&t=***&s=***&v=1.16.1&id=5")
        self.assertEqual(redact("Authorization: Bearer eyJhbGciOi.x.y"), "Authorization: Bearer ***")
        self.assertEqual(redact("password=hunter2 token: abc"), "password=*** token: ***")
        self.assertEqual(redact("/api/songs?find=password&show=done"), "/api/songs?find=password&show=done")


class StoreTest(unittest.TestCase):
    SONG = {"title": "T", "artist": "A", "album": None, "duration": 200, "suffix": "flac", "tag_bpm": None, "genres": []}

    def fresh(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(os.path.join(folder, "beats.db"))
        self.addCleanup(store.close)
        return store

    def test_a_long_write_is_named_and_one_that_counts_nothing_leaves_the_counts(self):
        """1.9.1: the log didn't say what kept the database busy while everything else waited."""
        store = self.fresh()
        before = store.writes
        with mock.patch("beats.store.SLOW_WRITE", 0.0), self.assertLogs("siansa_beats", "INFO") as said:
            store.set_setting("devices", [1], counted=False)
        self.assertRegex(said.output[-1], r"Writing to the database took 0\.\ds \(set_setting, in MainThread\)")
        self.assertEqual((store.setting("devices"), store.writes), ([1], before))
        store.set_setting("devices", [2])
        self.assertEqual(store.writes, before + 1)
        with mock.patch("beats.store.SLOW_WRITE", 0.0), self.assertLogs("siansa_beats", "INFO") as said, \
                self.assertRaises(TypeError):
            store.set_setting("slow", object())  # one that fails is said too
        self.assertIn("(set_setting, in MainThread)", said.output[-1])

    def test_which_songs_sound_was_kept_since(self):
        """1.4.5: only those are read into memory again."""
        with mock.patch("beats.store.SOUND_LOG", 4):
            store = self.fresh()
        for song_id in "abc":
            store.add_song({**self.SONG, "id": song_id})
        start = store.sound_changes
        store.save_sound([{"song_id": "a", "musicnn": b"1234"}])
        store.save_sound([{"song_id": "b", "musicnn": b"1234"}, {"song_id": "a", "musicnn": b"5678"}])
        self.assertEqual((store.sound_since(start), store.sound_since(start + 1)), (["a", "b"], ["b", "a"]))
        self.assertEqual([r["song_id"] for r in store.sound_vectors(among=["b", "c", "gone"])], ["b"])
        store.remove("c")
        self.assertIsNone(store.sound_since(start))  # one went: all are read again
        now = store.sound_changes
        self.assertEqual(store.sound_since(now), [])
        for _ in range(5):
            store.save_sound([{"song_id": "b", "musicnn": b"1234"}])
        self.assertEqual(store.sound_since(now + 1), ["b"])
        self.assertIsNone(store.sound_since(now))  # longer ago than is remembered

    def test_a_songs_year_and_style_for_listening(self):
        store = self.fresh()
        store.db.executemany("INSERT INTO sound (song_id, year) VALUES (?, ?)", [("house", 1999), ("tagged", 0), ("doubted", 2101)])
        store.db.executemany("INSERT INTO genres VALUES (?, ?, ?, ?)", [
            ("house", "tag", "Dance", 1.0), ("house", "sound", "Electronic---Ambient", 0.3), ("house", "sound", "Electronic---House", 0.6),
            ("doubted", "sound", "Rock---Punk", 0.2), ("doubted", "sound-doubted", "Jazz---Bop", 0.4), ("doubted", "aside", "Pop---Schlager", 0.9),
            ("tagged", "tag", "Trip Hop", 1.0), ("tagged", "tag", "Downtempo", 1.0)])
        store.db.commit()
        heard = {"house": "Electronic---House", "doubted": "Jazz---Bop"}
        self.assertEqual(store.listening_facts(), ({"house": 1999}, {**heard, "tagged": "Trip Hop"}, heard))

    def test_only_a_change_to_which_songs_are_here_counts_as_one(self):
        """1.4.5: the pictures' index of the songs is read again only then, not with every song analysed."""
        store, seen = self.fresh(), []

        def changed(what):
            seen.append(store.song_changes)
            what()
            return store.song_changes != seen[-1]
        self.assertTrue(changed(lambda: store.add_song({**self.SONG, "id": "a"})))
        self.assertTrue(changed(lambda: store.link_songs("emby", "lib", [{**self.SONG, "id": "b", "title": "Other"}])))
        self.assertFalse(changed(lambda: store.save_sound([{"song_id": "a", "musicnn": b"1234"}])))
        self.assertFalse(changed(lambda: store.set_genres("a", "sound", ["Rock---Punk"], [0.9])))
        self.assertFalse(changed(lambda: store.remove_items("emby", ["not-here"])))
        self.assertTrue(changed(lambda: store.remove_items("emby", ["b"])))
        self.assertTrue(changed(lambda: store.remove("a")))

    def test_a_library_read_that_brings_nothing_new_changes_nothing(self):
        """1.12.1: every read counted as a change, so all that's made from the songs was worked out again after it."""
        store = self.fresh()
        songs = [{**self.SONG, "id": i, "title": f"Title {i}", "path": f"A/B/{i}.flac", "genres": ["House"], "artists": ["A", "B"]}
                 for i in ("a", "b")]

        def moved(songs, server="main", folder="1", twins=()):
            before = store.library_changes, store.song_changes
            store.link_songs(server, folder, songs, twins)
            now = store.library_changes, store.song_changes
            self.assertIn((now[0] - before[0], now[1] - before[1]), ((0, 0), (1, 1)))
            return now != before
        self.assertTrue(moved(songs))
        self.assertFalse(moved(songs))
        self.assertTrue(moved(songs, "kids", "9", ("main",)))  # another user of the same server
        self.assertFalse(moved(songs, "kids", "9", ("main",)))
        self.assertFalse(moved(songs, folder=None))  # a read that doesn't say the library
        self.assertFalse(moved([{**songs[0], "path": None, "artists": []}]))  # nor what's known already
        for changed in ({"title": "Other"}, {"artist": "C"}, {"album": "D"}, {"duration": 7.0}, {"suffix": "ogg"}, {"tag_bpm": 99.0},
                        {"tag_bpm": None}, {"path": "A/C/a.flac"}, {"artists": ["A"]}, {"genres": ["House", "Techno"]}, {"genres": []}):
            songs[0] = {**songs[0], **changed}
            self.assertTrue(moved(songs), changed)
            self.assertFalse(moved(songs), changed)
        self.assertTrue(moved(songs, folder="2"))
        self.assertEqual({folder for _, _, folder in store.links_of("main")}, {"2"})
        self.assertTrue(moved([*songs, {**self.SONG, "id": "c", "title": "New"}], folder="2"))
        row = store._rows("SELECT title, artist, album, duration, suffix, tag_bpm, path, artists, folder FROM songs WHERE id='a'")[0]
        self.assertEqual(tuple(row.values()), ("Other", "C", "D", 7.0, "ogg", None, "A/C/a.flac", '["A"]', "2"))
        # A song gone from the server counts too: a read that finds the others as they were doesn't tell of it.
        before = store.library_changes
        self.assertEqual(store.remove_items("main", ["not-here"]), 0)
        self.assertEqual(store.library_changes, before)
        store.remove_items("main", ["c"])
        self.assertEqual(store.library_changes, before + 1)
        store.remove("a")
        self.assertEqual(store.library_changes, before + 2)

    def test_a_library_counts_as_read_once_its_written(self):
        """Who looked while it was being written kept the songs' old names in memory until the next read."""
        store, seen = self.fresh(), []
        link, before = store._link, store.library_changes
        store._link = lambda *a: seen.append(store.library_changes) or link(*a)
        store.link_songs("main", "1", [{**self.SONG, "id": "a"}])
        self.assertEqual((seen, store.library_changes), ([before], before + 1))

    def test_the_songs_a_server_has_among_many(self):
        store = self.fresh()
        store.link_songs("emby", "lib", [{**self.SONG, "id": f"e{n}", "title": f"T{n}"} for n in range(3)])
        have = store.server_song_ids("emby")
        self.assertEqual(len(have), 3)
        self.assertEqual(store.server_song_ids("emby", [*(f"none{n}" for n in range(1200)), *have]), have)
        self.assertEqual(store.server_song_ids("main", have), set())

    def test_an_update_marks_what_it_didnt_change_and_only_the_ends_are_measured_again(self):
        """0.77: results an update didn't change are marked, not worked out again; a song measured before gets only its
        ends' key and sound, its loudness kept."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(os.path.join(folder, "beats.db"))
        for song_id, grid_bpm in (("gridded", 128.0), ("no-grid", None)):
            store.db.execute("INSERT INTO results (song_id, model, beats, analysis_version, grid_bpm) VALUES (?,?,?,?,?)",
                             (song_id, "final0", "[1.0, 2.0]", 11, grid_bpm))
        self.assertEqual(store.mark_unchanged({12: "grid_bpm IS NOT NULL"}, 12), 1)
        self.assertEqual(store.stale_results(12), [("no-grid", "final0")])
        self.assertEqual(store.mark_unchanged({}, 12), 0)
        store.save_measure("a", {"ref_lufs": -9.0, "key": "A", "scale": "minor"}, 1)
        store.save_ends("a", {"outro_key": "C", "outro_scale": "major", "intro_sound": [1.0, -1.0]}, 2)
        kept = store.measure("a")
        self.assertEqual((kept["ref_lufs"], kept["key"], kept["version"], kept["outro_key"]), (-9.0, "A", 2, "C"))
        self.assertEqual(store.measures(["a"])["a"]["intro_sound"], [1.0, -1.0])

    def test_the_ends_are_kept_and_the_typical_end_is_their_mean(self):
        """0.74: each end's key and sound are kept with the loudness; the library's typical end is the mean of the
        ends' sounds, once there are 20 of them."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(os.path.join(folder, "beats.db"))
        store.save_measure("a", {"ref_lufs": -9.0, "intro_key": "C", "intro_scale": "major", "intro_sound": [1.0, -1.0],
                                 "outro_sound": [3.0, -3.0]}, 2)
        kept = store.measures(["a"])["a"]
        self.assertEqual((kept["intro_key"], kept["intro_scale"], kept["outro_key"]), ("C", "major", None))
        self.assertEqual((kept["intro_sound"], kept["outro_sound"]), ([1.0, -1.0], [3.0, -3.0]))
        self.assertIsNone(store.end_sound_mean())  # one song's two ends: too few
        for n in range(9):
            store.save_measure(f"s{n}", {"intro_sound": [1.0, -1.0], "outro_sound": [3.0, -3.0]}, 2)
        store._end_sound_mean = None  # kept for hours: worked out again here
        self.assertEqual(store.end_sound_mean(), [2.0, -2.0])

    def test_the_trials_marks_go_and_the_pages_stay(self):
        """0.51.1: a database from 0.50 has the breakdowns and drops tapped in Siansa Dev (mark_kinds); they go, with
        their table, and marks set on the page stay."""
        import sqlite3

        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = os.path.join(folder, "beats.db")
        Store(path)
        db = sqlite3.connect(path)
        db.executescript("CREATE TABLE mark_kinds (mark_id INTEGER PRIMARY KEY, kind TEXT);"
                         "INSERT INTO marks (id, song_id, seconds, created_at) VALUES (1, 'a', 10, 0), (2, 'a', 20, 0), (3, 'b', 5, 0);"
                         "INSERT INTO mark_kinds VALUES (1, 'drop'), (3, 'breakdown');")
        db.commit()
        db.close()
        store = Store(path)
        self.assertEqual([m["seconds"] for m in store.marks("a")], [20.0])
        self.assertEqual(store.marks("b"), [])
        self.assertIsNone(store.db.execute("SELECT 1 FROM sqlite_master WHERE name='mark_kinds'").fetchone())

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "beats.db")
        self.opened = []

    def tearDown(self):
        for db in self.opened:
            db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def store(self):
        db = Store(self.path)
        self.opened.append(db)
        return db

    def song(self, sid="a"):
        return {"id": sid, "title": "T", "artist": "A", "album": "B", "duration": 60.0, "suffix": "flac",
                "tag_bpm": 128.0, "genres": ["Techno", "Electronic"]}

    def test_the_queue_and_its_states(self):
        db = self.store()
        db.add_song(self.song(), folder="1")
        self.assertTrue(db.queue("a"))
        self.assertFalse(db.queue("a"))  # already queued
        self.assertEqual(db.next_queued(), "a")
        db.set_state("a", "analysing")
        self.assertIsNone(db.next_queued())
        self.assertFalse(db.queue("a", force=True))  # being worked on
        db.set_state("a", "done")
        self.assertFalse(db.queue("a"))  # done stays done…
        self.assertTrue(db.queue("a", force=True))  # …unless asked again
        self.assertEqual(db.counts(), {"queued": 1, "songs": 1})

    def test_libraries_queue_in_turn_and_one_worker_claims_each_song(self):
        db = self.store()
        self.assertEqual(db.add_songs([self.song("m1"), self.song("m2")], "1"), ["m1", "m2"])
        self.assertEqual(db.add_songs([self.song("c1")], "2"), ["c1"])
        db.add_song(self.song("old"))  # from the playlist of 0.9.0: no library yet
        self.assertEqual(db.add_songs([self.song("m1")], "1"), [])  # nothing new
        self.assertEqual(db.claim_next(), "m1")
        self.assertEqual(db.counts()["downloading"], 1)
        self.assertEqual(db.unqueue_except(["1"]), 1)  # c1; m1 is being worked on, m2 is in library 1
        self.assertEqual(db.claim_next(), "m2")
        self.assertIsNone(db.claim_next())
        db.set_state("m1", "done")
        self.assertEqual(db.folder_counts(), {"1": {"songs": 2, "done": 1}, "2": {"songs": 1, "done": 0}})
        db.add_song(self.song("old"), folder="2")  # found in a library later
        self.assertEqual(db.song("old")["folder"], "2")

    def test_the_table_finds_and_limits(self):
        db = self.store()
        db.add_songs([dict(self.song("a"), title="Stars Align"), dict(self.song("b"), genres=["Drum & Bass"]),
                      dict(self.song("c"), title="100%_sure"), self.song("d")], "1")
        ids = lambda **k: [r["id"] for r in db.overview("final0", **k)]  # noqa: E731
        self.assertEqual(sorted(ids()), ["a", "b", "c", "d"])
        self.assertEqual(ids(find="stars ALIGN"), ["a"])
        self.assertEqual(ids(find="drum"), ["b"])  # genres too
        self.assertEqual(ids(find="%_"), ["c"])  # as written, not as a pattern
        self.assertEqual(len(ids(limit=2)), 2)
        db.set_state("b", "failed", "no")
        self.assertEqual(ids(state="failed"), ["b"])
        self.assertEqual(db.overview("final0", song_id="b")[0]["genres"][0]["label"], "Drum & Bass")

    def test_settings_are_kept(self):
        db = self.store()
        self.assertIsNone(db.setting("library"))
        db.set_setting("library", True)
        db.close()
        self.opened.remove(db)
        self.assertTrue(self.store().setting("library"))

    def test_a_setting_is_answered_from_memory_until_something_is_written(self):
        """0.101.1: GET /api/status took 1.2 s at every ask, "the rest 1.0 s". Every
        request reads a handful of settings, and each read waited for a database reader behind the slow counts."""
        import sqlite3

        db = self.store()
        db.set_setting("servers", [{"id": "main"}])
        read = []
        rows = db._rows
        db._rows = lambda sql, args=(): read.append(sql) or rows(sql, args)
        for _ in range(5):
            self.assertEqual(db.setting("servers"), [{"id": "main"}])
            self.assertIsNone(db.setting("nothing"))  # one that isn't there is remembered too
            self.assertEqual(db.setting("nothing", 7), 7)
        self.assertEqual(len(read), 2)  # each read from the database once
        db.setting("servers").append("mine")  # each ask has its own: what's kept can't be changed by its reader
        self.assertEqual(db.setting("servers"), [{"id": "main"}])
        # A change here is read at the next ask.
        db.set_setting("servers", [])
        self.assertEqual(db.setting("servers"), [])
        # Inside a change, this thread reads its own.
        with db._write():
            db.db.execute("INSERT OR REPLACE INTO settings VALUES ('servers', '[1]')")
            self.assertEqual(db.setting("servers"), [1])
        self.assertEqual(db.setting("servers"), [1])
        # One written from outside (the password tool, python -m beats.reset) too, at once.
        db.set_setting("access", {"password": "x"})
        self.assertEqual(db.setting("access"), {"password": "x"})
        outside = sqlite3.connect(self.path, timeout=30)
        with outside:
            outside.execute("INSERT OR REPLACE INTO settings VALUES ('access', '{}')")
        outside.close()
        self.assertEqual(db.setting("access"), {})
        # And one a trigger wrote: the count of genre changes moves with the genres.
        before = db.setting("genres_changed", 0)
        db.add_song(self.song("g"), folder="1")
        self.assertNotEqual(db.setting("genres_changed", 0), before)

    def test_work_cut_off_by_a_restart_goes_back_in_the_queue(self):
        db = self.store()
        db.add_song(self.song())
        db.queue("a")
        db.set_state("a", "downloading")
        db.close()
        self.opened.remove(db)
        self.assertEqual(self.store().next_queued(), "a")

    def test_results_genres_and_removal(self):
        db = self.store()
        db.add_song(self.song())
        db.set_genres("a", "model", ["Trance"], [0.8])
        self.assertEqual([(g["source"], g["label"]) for g in db.genres("a")],
                         [("model", "Trance"), ("tag", "Electronic"), ("tag", "Techno")])
        db.save_result("a", "final0", {"bpm": 128.01, "beats_per_bar": 4}, [0.5, 0.97], [0.5])
        self.assertEqual(db.result("a", "final0", with_beats=True)["beats"], [0.5, 0.97])
        self.assertNotIn("beats", db.result("a", "final0"))
        self.assertIsNone(db.result("a", "small0"))
        row = db.overview("final0")[0]
        self.assertEqual(row["result"]["bpm"], 128.01)
        self.assertNotIn("plugin", row)
        db.remove("a")
        self.assertEqual(db.overview("final0"), [])
        self.assertEqual(db.genres("a"), [])

    def test_events_are_kept_to_a_limit(self):
        import beats.store as store

        db = self.store()
        for i in range(store.EVENTS_KEPT + 20):
            db.event(f"e{i}")
        self.assertEqual(len(db.events(limit=10_000)), store.EVENTS_KEPT)
        self.assertEqual(db.events(limit=1)[0]["message"], f"e{store.EVENTS_KEPT + 19}")


class Service(Base):
    """A running service with the stand-ins, and how to ask it; the tests are :class:`ServiceTest`'s (and
    test_servers.py's)."""

    def start(self, password="", style=None, api_key="", style_factory=None):
        env = {"NAVIDROME_URL": self.fake.url, "NAVIDROME_USER": USER, "NAVIDROME_PASSWORD": PASSWORD,
               "AUDIOMUSE_URL": self.fake.url, "AUDIOMUSE_TOKEN": TOKEN, "DATA_DIR": os.path.join(self.tmp, "data"),
               "MODELS_DIR": os.path.join(self.tmp, "models"),
               "BEATS_PASSWORD": password, "BEATS_API_KEY": api_key, "PORT": "0"}
        self.tracker = FakeTracker()
        self.app = App(Config(env), tracker=self.tracker, decode=fake_decode, style=style or FakeStyle(
            os.path.join(self.tmp, "models"), on=False), sound=fake_sound, words=getattr(self, "words", None),
                       hearer=getattr(self, "hearer", None), style_factory=style_factory)
        self.server = make_server(self.app, host="127.0.0.1", port=0)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        import threading

        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.app.worker.start()
        self.password = password

    def tearDown(self):
        if hasattr(self, "server"):
            self.app.worker.stop()
            self.server.shutdown()
            self.server.server_close()
            self.app.store.close()
        super().tearDown()

    def call(self, path, method="GET", body=None, password=None, headers=None, raw=False):
        request = urllib.request.Request(self.base + path, method=method,
                                         data=json.dumps(body).encode() if body is not None else None)
        request.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            request.add_header(k, v)
        password = self.password if password is None else password
        if password:
            request.add_header("Authorization", "Basic " + base64.b64encode(f"siansa:{password}".encode()).decode())
        with urllib.request.urlopen(request, timeout=10) as r:
            data = r.read()
            return (r, data) if raw else json.loads(data)

    def wait_done(self, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            counts = self.call("/api/status")["counts"]
            if counts.get("songs") and counts.get("songs") == counts.get("done", 0) + counts.get("failed", 0) + counts.get("skipped", 0):
                return counts
            time.sleep(0.1)
        self.fail(f"not done: {self.call('/api/status')}")


class ServiceTest(Service):
    def test_many_connections_at_once_all_get_in(self):
        """1.9.1: with five waiting, the next one's phone tried again a second later."""
        import socket

        waiting = socket.create_server(("127.0.0.1", 0), backlog=_Server.request_queue_size)
        self.addCleanup(waiting.close)
        for _ in range(30):  # none is taken, as when they all come at the same moment
            self.addCleanup(socket.create_connection(waiting.getsockname(), timeout=0.5).close)

    def test_a_library_analysed_and_compared(self):
        self.start()
        self.assertEqual(self.call("/api/libraries", "POST", {"ids": ["1"]}), {"songs": 4, "queued": 4})
        counts = self.wait_done()
        self.assertEqual((counts["done"], counts["failed"]), (3, 1))
        songs = {s["id"]: s for s in self.call("/api/songs")}

        control = songs["t140"]
        self.assertAlmostEqual(control["result"]["bpm"], 140.0, delta=0.1)
        self.assertEqual(control["result"]["beats_per_bar"], 4)
        self.assertNotIn("plugin", control)
        texts = [t for _, t in control["verdict"]]
        self.assertFalse([t for t in texts if "Plugin" in t])
        self.assertIn("Matches the BPM tag", texts)
        self.assertNotIn("genre_range", control)

        self.assertIn(["warn", "BPM tag 61 is half of this"], songs["t122"]["verdict"])
        self.assertEqual(songs["t96w"]["result"]["beats_per_bar"], 3)
        self.assertEqual(songs["bad"]["state"], "failed")
        self.assertIn("ffmpeg couldn't read", songs["bad"]["error"])

        detail = self.call("/api/songs/t140")
        self.assertGreater(len(detail["beats"]), 100)
        self.assertEqual(len(detail["downbeats"]), len(detail["beats"][::4]))
        self.assertTrue(detail["tempo_curve"])
        self.assertEqual(detail["end_seconds"], grid.END_SECONDS)
        # The breakdowns and drops for the song page (0.49.0): the ones the app has, each with its kind and size.
        # (None here: the stand-in model saves no sound levels to find them in.)
        self.assertIn("sections", detail)
        for found in (detail["sections"] or {}).get("found", []):
            self.assertIn(found["kind"], ("breakdown", "drop"))
        beats = self.call("/api/beats/t140")
        self.assertEqual((beats["beats_per_bar"], beats["track_id"]), (4, "t140"))
        self.assertTrue(beats["steady"])
        self.assertGreater(beats["on_grid"], 0.9)
        self.assertAlmostEqual(len(beats["downbeats"]), len(beats["beats"]) / 4, delta=1)
        self.assertTrue(detail["grid"]["beats"])

        # Reading the library again queues nothing new; Analyse again does.
        self.assertEqual(self.call("/api/libraries/read", "POST")["queued"], 0)
        self.assertEqual(self.call("/api/songs/t140/analyse", "POST"), {"queued": True})
        self.wait_done()
        self.assertEqual(self.tracker.calls, 4)
        self.assertEqual(self.call("/api/analyse-all", "POST")["queued"], 4)
        self.wait_done()

        # One thing again by itself (0.45): beats queue every song; loudness and key are measured
        # again while what's known stays in use; a paused service starts again, as it was just asked to work.
        heard = self.app.store.measure("t140")["measured_at"]
        self.assertEqual(self.call("/api/analyse-again", "POST", {"what": "beats"}), {"what": "beats", "songs": 4})
        self.wait_done()
        self.assertEqual(self.app.store.measure("t140")["measured_at"], heard, "the beats alone (1.11)")
        # One part of one song (1.11).
        self.call("/api/pause", "POST")
        self.assertEqual(self.call("/api/songs/t140/analyse", "POST", {"what": "loudness"}), {"queued": True})
        self.assertFalse(self.call("/api/status")["paused"], "asked to work, so it carries on")
        self.call("/api/pause", "POST")
        self.app.store.save_vocals("t140", "none", None, 1)
        self.app.vocals.alone = True  # Only vocals: a song's vocals asked for leave the rest waiting
        self.assertEqual(self.call("/api/songs/t140/analyse", "POST", {"what": "vocals"}), {"queued": True})
        self.assertTrue(self.app.worker.paused)
        self.call("/api/resume", "POST")
        self.wait_done()
        self.app.vocals._from_top = False
        self.assertEqual(self.call("/api/songs/t140/analyse", "POST", {"what": "beats"}), {"queued": True})
        self.assertTrue(self.app.vocals._from_top, "the song moved up in the vocals' list too")
        self.wait_done()
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/songs/t140/analyse", "POST", {"what": "everything"})
        self.assertEqual(caught.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/songs/t140/analyse", "POST", {"what": ["beats"]})
        self.assertEqual(caught.exception.code, 400)
        self.app.store.save_measure("t140", {"ref_lufs": -9.0, "key": "A", "scale": "minor"}, 99)
        self.call("/api/pause", "POST")
        self.assertEqual(self.call("/api/analyse-again", "POST", {"what": "loudness"})["what"], "loudness")
        self.assertFalse(self.call("/api/status")["paused"])
        self.assertIn("t140", self.app.store.without_measure(99))
        self.assertEqual(self.app.store.measure("t140")["ref_lufs"], -9.0)  # still in use until it's measured again
        for what in ("genres", "sound", "vocals"):
            self.assertEqual(self.call("/api/analyse-again", "POST", {"what": what})["what"], what)
        # Only vocals (0.60.2): the rest pauses while it runs, and Carry on ends it; an image without the model says so.
        if self.app.vocals.available:
            self.assertFalse(self.call("/api/vocals")["on"])  # off until switched on (0.61)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/vocals", "POST", {"alone": True})
            self.assertEqual(caught.exception.code, 409)
            self.assertTrue(self.call("/api/vocals", "POST", {"on": True})["on"])
            self.assertTrue(self.call("/api/vocals", "POST", {"alone": True})["alone"])
            self.assertTrue(self.call("/api/status")["paused"])
            self.call("/api/resume", "POST")
            self.assertFalse(self.app.vocals.alone)
        else:
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/vocals", "POST", {"alone": True})
            self.assertEqual(caught.exception.code, 409)
        self.assertFalse(self.call("/api/status")["paused"])
        self.assertTrue(self.call("/api/vocals", "POST", {"only_sung": True})["only_sung"])
        off = self.call("/api/vocals", "POST", {"on": False})
        self.assertEqual((off["on"], off["chosen"]), (False, True))
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/analyse-again", "POST", {"what": "everything"})
        self.assertEqual(caught.exception.code, 400)
        self.wait_done()

        status = self.call("/api/status")
        self.assertNotIn("plugin", status)
        # Nothing but the music server is asked anything (0.43).
        self.assertFalse([path for path, _ in self.fake.requests if path.startswith(("/plugins/", "/api/sync"))])
        self.assertTrue(any("Library Music: 4 songs, 4 new" in e["message"] for e in status["events"]))
        self.assertTrue(any("Broken failed" in e["message"] for e in status["events"]))
        self.assertTrue(status["model_loaded"])

        _, csv = self.call("/api/export.csv", raw=True)
        lines = csv.decode().splitlines()
        self.assertTrue(lines[0].startswith("artist,title"))
        self.assertEqual(len(lines), 5)
        self.assertIn("BPM tag 61 is half of this", csv.decode())
        self.assertNotIn("plugin", csv.decode().splitlines()[0])

        self.assertEqual(self.call("/api/songs/bad", "DELETE"), {"removed": True})
        self.assertEqual(len(self.call("/api/songs")), 3)
        # Temporary downloads are gone.
        self.assertEqual([f for f in os.listdir(self.app.config.data_dir) if f.startswith("song-")], [])

    def test_status_shows_songs_being_worked_out_again(self):
        self.start()
        self.app.worker.regridding = {"done": 3, "total": 10}
        self.assertEqual(self.call("/api/status")["regridding"], {"done": 3, "total": 10})
        self.app.worker.regridding = None
        self.assertIsNone(self.call("/api/status")["regridding"])

    def test_the_pages_counts_are_kept_while_nothing_is_written(self):
        """0.35.1: counting 45,000 sounds took over a second every few seconds on a real server."""
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        store, asked = self.app.store, []
        counted, sources = store.sound_counts, store.sound_sources
        store.sound_counts = lambda server=None: (asked.append("counts"), counted(server))[1]
        store.sound_sources = lambda server=None: (asked.append("sources"), sources(server))[1]
        seen, quiet = store.writes, 0  # the sound, the styles and the loudness follow the beats: until all is still
        while quiet < 10:
            time.sleep(0.1)
            quiet = quiet + 1 if store.writes == seen else 0
            seen = store.writes
        first = self.call("/api/status")["sound"]
        asked.clear()
        for _ in range(3):
            self.assertEqual(self.call("/api/status")["sound"]["songs"], first["songs"])
        self.assertEqual(asked, [])  # nothing was written: nothing counted again
        store.event("something happened")  # anything written: counted again, at once
        self.assertEqual(self.call("/api/status")["sound"]["songs"], first["songs"])
        self.assertEqual(sorted(asked), ["counts", "sources"])
        self.assertIn("queue", self.app.status_parts)  # where a slow answer's time went, for the log

    def test_results_of_an_older_version_are_worked_out_again_from_their_beats(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        db = self.app.store
        with db.lock, db.db:  # as 0.2: no main tempo yet, and the whole-song line as the tempo
            db.db.execute("UPDATE results SET bpm=149.1, bpm_fit=NULL, main_share=NULL, analysis_version=NULL")
        self.assertEqual(self.app.worker.regrid(), 3)
        control = {s["id"]: s for s in self.call("/api/songs")}["t140"]["result"]
        self.assertAlmostEqual(control["bpm"], 140.0, delta=0.1)
        self.assertIsNotNone(control["main_share"])
        self.assertEqual(self.app.worker.regrid(), 0)
        self.assertEqual(self.tracker.calls, 3)  # no model needed

    def test_an_apps_request_is_a_line_in_the_log(self):
        # 0.95: a request that worked was a debug line without who or how long; now one info line, with the app's id.
        self.start()
        import logging

        from beats import log
        with self.assertLogs(log.logger, logging.DEBUG) as got:
            self.call("/api/v1/listens/totals?user=max", headers={"User-Agent": "Siansa/1.4.2 (Pixel 8) okhttp/4.12",
                                                               "X-Request-Id": "r42"})
            self.call("/api/status")
            time.sleep(0.2)  # the line is written as the answer starts
        lines = [(r.levelname, r.getMessage()) for r in got.records if r.name.endswith("requests")]
        app_line = [m for level, m in lines if level == "INFO" and "/api/v1/listens/totals" in m]
        self.assertEqual(1, len(app_line), lines)
        self.assertRegex(app_line[0], r"^max · Siansa/1\.4\.2 \(Pixel 8\) · GET /api/v1/listens/totals\?user=max → 200 · "
                                      r"\d+ (B|kB) · .* · id r42$")
        self.assertIn("DEBUG", [level for level, m in lines if "/api/status" in m])

    def test_a_kept_open_connection_doesnt_carry_one_requests_size_to_the_next(self):
        # Gitar, #238: one handler answers every request of a kept-open connection.
        self.start()
        import http.client
        import logging

        from beats import log
        host, port = urllib.parse.urlsplit(self.base).netloc.split(":")
        conn = http.client.HTTPConnection(host, int(port), timeout=10)
        auth = {"Authorization": "Basic " + base64.b64encode(f"siansa:{self.password}".encode()).decode()} if self.password else {}
        with self.assertLogs(log.logger, logging.DEBUG) as got:
            conn.request("GET", "/api/v1/capabilities", headers=auth)
            conn.getresponse().read()
            conn.request("BREW", "/api/v1/capabilities", headers=auth)  # answered by http.server itself
            conn.getresponse().read()
            time.sleep(0.2)
        conn.close()
        brewed = [r.getMessage() for r in got.records if r.name.endswith("requests") and "BREW" in r.getMessage()]
        self.assertEqual(1, len(brewed), brewed)
        self.assertNotRegex(brewed[0], r"\d+ (B|kB|MB) ·")  # no size: none was sent with it

    def test_a_song_counted_in_twos_is_counted_in_fours_after_the_update(self):
        # 1.10: only the songs with bars of 2 beats are worked out again, and only their vocals found again.
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        store, model = self.app.store, self.app.config.model
        beats = [round(0.5 + 0.5 * i, 2) for i in range(240)]
        for song_id in ("t140", "t128"):
            store.save_vocals(song_id, "separated", {"intro_vocal_free_bars": 8}, 1)
        with store.lock, store.db:
            store.db.execute("UPDATE results SET analysis_version = ?", (grid.ANALYSIS_VERSION - 1,))
            store.db.execute("UPDATE results SET beats = ?, downbeats = ?, beats_per_bar = 2 WHERE song_id = 't140'",
                             (json.dumps(beats), json.dumps(beats[::2])))
            store.db.execute("CREATE TRIGGER refused BEFORE UPDATE ON vocals BEGIN SELECT RAISE(ABORT, 'refused'); END")
        self.app.worker.regrid()  # the vocals can't be marked: the song isn't either, so the next start does both
        self.assertEqual(store.stale_results(grid.ANALYSIS_VERSION), [("t140", model)])
        with store.lock, store.db:
            store.db.execute("DROP TRIGGER refused")
        self.assertEqual(self.app.worker.regrid(), 1)
        self.assertEqual(store.result("t140", model)["beats_per_bar"], 4)
        versions = {r["song_id"]: r["version"] for r in store._rows("SELECT song_id, version FROM vocals")}
        self.assertEqual(versions, {"t140": 0, "t128": 1})

    def test_a_result_without_saved_beats_is_analysed_again_once(self):
        # 0.94.1: a result whose saved beats were empty was "worked out again" at every start, and never was.
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        db = self.app.store
        with db.lock, db.db:
            db.db.execute("UPDATE results SET beats='[]', analysis_version=NULL WHERE song_id='t140'")
        calls = self.tracker.calls
        self.assertEqual(self.app.worker.regrid(), 0)  # nothing to work out from its beats
        self.wait_done()
        self.assertEqual(self.tracker.calls, calls + 1)  # analysed again from its sound
        self.assertTrue(db.result("t140", self.app.config.model, with_beats=True)["beats"])
        self.assertEqual(self.app.worker.regrid(), 0)
        self.wait_done()
        self.assertEqual(self.tracker.calls, calls + 1)  # once: not again at the next start

    def test_the_genre_agreement_is_kept_until_a_genre_changes(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        worker, store = self.app.worker, self.app.store
        counted = []
        worker.taxonomy = lambda: (counted.append(1), D_TAXONOMY)[1]
        store.set_genres("t140", "sound", ["Rock---Punk"], [0.9])
        self.assertEqual(worker.compare_with_tags(), 1)
        report = worker.genre_report
        worker.genre_report = None
        self.assertEqual(worker.compare_with_tags(), 0)  # as at a start: read back, nothing counted
        self.assertEqual(worker.genre_report, report)
        self.assertEqual(len(counted), 1)
        before = store.setting("genres_changed")
        song = dict(store.song("t140"))
        song["genres"] = [label for label, _ in store.genre_rows(["t140"]).get("t140", {}).get("tag", [])]
        store.add_song(song)
        self.assertEqual(store.setting("genres_changed"), before)  # read again with the same tags: no change
        store.set_genres("t140", "sound", ["Electronic---House"], [0.8])
        self.assertGreater(store.setting("genres_changed"), before)
        self.assertEqual(worker.compare_with_tags(), 1)  # a genre changed: counted again
        self.assertEqual(len(counted), 2)

    def test_the_data_comes_out_for_tuning(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        data = self.call("/api/export.json")
        self.assertEqual(len(data["songs"]), 3)
        song = {s["id"]: s for s in data["songs"]}["t140"]
        self.assertTrue(song["beats"])
        self.assertIn("bpm", song["result"])
        self.assertNotIn(TOKEN, json.dumps(data))

    def test_the_data_is_streamed_as_it_is_made(self):
        """0.50.2 (Download data failed through a proxy): the export goes out in chunks as it's made, not gzipped, as one whole JSON file; HEAD sends none."""
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        r, body = self.call("/api/export.json", raw=True, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.headers.get("Transfer-Encoding"), "chunked")
        self.assertIsNone(r.headers.get("Content-Encoding"))
        self.assertIn("siansa-beats-data.json", r.headers.get("Content-Disposition"))
        self.assertEqual(r.headers.get("X-Accel-Buffering"), "no")
        data = json.loads(body)
        self.assertEqual(data["version"], __version__)
        self.assertEqual(len(data["songs"]), 3)
        self.assertEqual([s["id"] for s in json.loads(self.call("/api/export.json?find=nothing-at-all", raw=True)[1])["songs"]], [])
        head, empty = self.call("/api/export.json", method="HEAD", raw=True)
        self.assertEqual(empty, b"")
        # The same connection still answers after a streamed one.
        self.assertEqual(self.call("/api/status")["counts"]["done"], 3)

    def test_section_marks_are_kept_shown_and_exported(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        added = self.call("/api/songs/t140/marks", "POST", {"seconds": 67.4})
        self.call("/api/songs/t140/marks", "POST", {"seconds": 12.25})
        marks = self.call("/api/songs/t140")["marks"]
        self.assertEqual([m["seconds"] for m in marks], [12.25, 67.4])
        self.assertEqual({s["id"]: s["marks"] for s in self.call("/api/songs")}["t140"], 2)
        self.call("/api/analyse-all", "POST")  # analysing again keeps them
        self.wait_done()
        song = {s["id"]: s for s in self.call("/api/export.json")["songs"]}["t140"]
        self.assertEqual(song["marks"], [12.25, 67.4])
        left = self.call(f"/api/songs/t140/marks/{added['id']}", "DELETE")
        self.assertEqual([m["seconds"] for m in left["marks"]], [12.25])
        for bad in ({"seconds": "soon"}, {}, {"seconds": -1}):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/songs/t140/marks", "POST", bad)
            self.assertEqual(caught.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/songs/nope/marks", "POST", {"seconds": 1})
        self.assertEqual(caught.exception.code, 404)

    def test_grids_for_the_app(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        answer = self.call("/api/grids?ids=t140,nope,t122,t140")
        self.assertEqual(answer["missing"], ["nope"])
        grids = {g["track_id"]: g for g in answer["grids"]}
        self.assertEqual(set(grids), {"t140", "t122"})
        g = grids["t140"]
        for end in ("intro", "outro"):
            for field in ("bpm", "beat_ms", "bar_ms", "rhythm", "steady"):
                self.assertIsNotNone(g[f"{end}_{field}"], f"{end}_{field}")
        self.assertAlmostEqual(g["intro_bpm"], 140.0, delta=0.1)
        self.assertLess(g["intro_beat_ms"], g["outro_beat_ms"])
        self.assertEqual(g["intro_phrase_bars"], 8)
        self.assertIsNone(g["beats_until_ms"])  # it beats to its end: no beatless outro
        self.assertNotIn("ends", self.call("/api/songs")[0]["result"])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/grids?ids=" + ",".join(str(n) for n in range(2001)))
        self.assertEqual(caught.exception.code, 400)

    def test_the_voice_and_mood_page_asks(self):
        """0.52: the page's numbers and the songs of a line; on a build without Essentia's models, nothing is scored
        and the page says so."""
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        voice = self.call("/api/voice")
        self.assertEqual((voice["available"], voice["scored"], voice["sung"]), (False, 0, 0))
        self.assertEqual([line["key"] for line in voice["lines"]][:3], ["female", "male", "instrumental"])
        self.assertEqual(len(voice["lines"]), 16)
        self.assertEqual(self.call("/api/status")["traits"], {"available": False, "total": voice["total"], "scored": 0})
        got = self.call("/api/voice/songs?line=female&order=unsure&limit=50&offset=0")
        self.assertEqual((got["line"], got["order"], got["songs"], got["rows"]), ("female", "unsure", 0, []))
        for wrong in ("line=nothing", "line=female&order=sideways", "line=female&limit=many", "order=most"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/voice/songs?" + wrong)
            self.assertEqual(caught.exception.code, 400, wrong)

    def test_capabilities_keep_the_librarys_numbers(self):
        """0.58.1: a debug report, capabilities took 3 to 6.5 s counting the library each time. Asked again
        with nothing changed, it counts nothing again."""
        self.start()
        real, asked = self.app.store.counts, []
        self.app.store.counts = lambda only=None: asked.append(only) or real(only)
        first = self.call("/api/v1/capabilities")
        again = self.call("/api/v1/capabilities")
        self.assertEqual(len(asked), 1)
        self.assertEqual(first["songs"], again["songs"])

    def test_plans_for_the_app(self):
        """0.57: the app asks for its playlists' plans here; without an AI set up it's told so, and plans isn't offered."""
        self.start()
        self.assertEqual(self.call("/api/v1/capabilities")["features"]["plans"], {"available": False})
        for body, code in (({}, 400), ({"brief": "  "}, 400), ({"brief": "Time slot: Morning"}, 503)):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/v1/plan", "POST", body)
            self.assertEqual(caught.exception.code, code, body)
        # 0.76: the AI's pick among blends, the same way.
        self.assertEqual(self.call("/api/v1/capabilities")["features"]["blend_picks"], {"available": False})
        two = [{"id": 0, "technique": "bass swap"}, {"id": 1, "technique": "drop swap"}]
        for body, code in (({}, 400), ({"options": two[:1]}, 400), ({"options": [{"id": "a"}, {"id": 1}]}, 400),
                           ({"options": two, "facts": {"tempo_out": 124}}, 503)):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/v1/blend-pick", "POST", body)
            self.assertEqual(caught.exception.code, code, body)

    def test_the_portal_for_the_page_and_the_app(self):
        """1.3: a stretch of a listener's listening as things to play. The stand-in's songs have no sound, so there is
        nothing to make yet: the answer says so in its own shape, and what's asked wrong is refused."""
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.assertEqual(self.call("/api/v1/capabilities")["features"]["portal"], {"available": False, "ranges": ["90", "year", "all"]})
        page = self.call("/api/portal?tz=Europe/Helsinki")
        self.assertEqual((page["range"], page["days"], page["ranges"], page["listeners"]), ("90", 90, ["90", "year", "all"], []))
        app = self.call("/api/v1/portal?user=max&tz=Europe/Helsinki&range=all&at=1794890400")
        self.assertEqual((app["schema_version"], app["user"], app["range"], app["days"]), (1, "max", "all", None))
        self.assertEqual((app["sides"], app["heading"], app["then_now"], app["forgotten"], app["times"], app["charts"]), ([], None, [], None, [], []))
        self.assertEqual(app["map"], {"points": [], "all": None, "now": None})
        self.assertNotIn("listeners", app)
        for wrong in ("/api/v1/portal?range=week", "/api/v1/portal?at=soon", "/api/v1/portal?size=many", "/api/portal?range=week"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call(wrong)
            self.assertEqual(caught.exception.code, 400, wrong)
        self.assertIn("/api/v1/portal", self.call("/api/v1/openapi.json")["paths"])

    def test_on_this_day_for_the_page_and_the_app(self):
        """1.5: what a listener played a year ago, and lately, as lists to play. Made from the listens alone, so the
        stand-in's songs are enough, though none has a sound."""
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.assertEqual(self.call("/api/v1/capabilities")["features"]["on_this_day"], {"available": True, "covers": True})
        songs = [s["id"] for s in self.call("/api/songs?limit=10")][:3]
        self.assertEqual(len(songs), 3)
        noon = 1766484000  # 23 December 2025, 12:00 in Helsinki
        rows = [{"id": s, "at": noon + n * 600 + t, "artist": f"Artist {n}", "title": f"Song {n}", "duration": 200}
                for n, s in enumerate(songs) for t in range(3 - n)]
        self.call("/api/v1/listens", "POST", {"user": "max", "listens": rows})
        app = self.call("/api/v1/on-this-day?user=max&tz=Europe/Helsinki&day=2026-12-23")
        self.assertEqual((app["schema_version"], app["user"], app["day"], [m["id"] for m in app["lists"]]), (1, "max", "2026-12-23", ["day"]))
        day = app["lists"][0]
        self.assertEqual((day["name"], [(s["id"], s["plays"]) for s in day["songs"]], day["own"]), ("A year ago today", [(s, 3 - n) for n, s in enumerate(songs)], 3))
        self.assertEqual([p["song"] for p in day["people"]], songs)
        # Kept as a mix is: by its key, for days.
        self.assertEqual(self.call(f"/api/v1/mixes/kept?user=max&key={day['key']}")["mixes"][0]["songs"], songs)
        page = self.call("/api/on-this-day?user=max&tz=Europe/Helsinki")  # today's, whatever day that is
        self.assertEqual((page["user"], page["tz"]), ("max", "Europe/Helsinki"))
        for wrong in ("day=tomorrow", "day=0001-01-01", "day=2026-02-30"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/v1/on-this-day?user=max&" + wrong)
            self.assertEqual(caught.exception.code, 400, wrong)
        self.assertIn("/api/v1/on-this-day", self.call("/api/v1/openapi.json")["paths"])

    def test_mixes_for_the_page_and_the_app(self):
        """0.53: mixes made from a listener's own listening. The stand-in's songs have no sound, so there are none to
        make yet: the answer says so in its own shape, and what's asked wrong is refused."""
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.assertEqual(self.call("/api/v1/capabilities")["features"]["mixes"],
                         {"available": False, "listeners": 0, "ai_names": False, "ahead": True, "keep_days": 7, "about": True, "settings": True,
                          "covers": True, "pick": False, "today": False})  # 1.8: a mix picked for words, once the search by words is there
        page = self.call("/api/mixes?tz=Europe/Helsinki&part=early&days=weekdays")
        self.assertEqual((page["part"], page["days"], page["said"], page["hours"], page["basis"], page["songs"]),
                         ("early", "weekdays", "early morning", "05:00–09:00", "library", 0))
        self.assertEqual([p["key"] for p in page["parts"]], ["early", "morning", "afternoon", "evening", "night"])
        self.assertEqual((page["listeners"], [s["key"] for s in page["shelves"]], page["shelves"][0]["mixes"]), ([], ["now"], []))
        self.assertIn(page["daylight"]["light"], ("dark", "twilight", "light"))
        app = self.call("/api/v1/mixes?user=max&tz=Europe/Helsinki&at=1794890400&lat=60.17&lon=24.94")  # 17 Nov 2026, 06:40
        self.assertEqual((app["schema_version"], app["user"], app["part"], app["days"], app["daylight"]["light"]),
                         (1, "max", "early", "weekdays", "dark"))
        self.assertNotIn("listeners", app)
        self.assertEqual(app["keep_days"], 7)
        # 0.55: the mixes given out lately, kept for days; and how long, set on the page.
        self.assertEqual(self.call("/api/v1/mixes/kept?user=max"), {"schema_version": 1, "keep_days": 7, "mixes": []})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/v1/mixes/kept?user=max&key=2026-11-17-daily-1")
        self.assertEqual(caught.exception.code, 404)
        self.assertEqual(self.call("/api/mixes/keep", "POST", {"days": 14}), {"keep_days": 14})
        # 0.56: what goes into a listener's mixes, from the app and the page.
        got = self.call("/api/v1/mixes/settings?user=max")
        self.assertEqual((got["settings"]["size"], got["settings"]["daily"]), (40, True))
        self.assertIn({"name": "leave_genres", "kind": "words", "default": [], "low": None, "high": None, "label": "Genres to leave out"}, got["described"])
        got = self.call("/api/v1/mixes/settings", "POST", {"user": "max", "settings": {"size": 25, "leave_artists": ["A"], "keep_days": 30}})
        self.assertEqual((got["settings"]["size"], got["settings"]["leave_artists"], got["keep_days"]), (25, ["A"], 30))
        self.assertEqual(self.call("/api/mixes/settings?user=max")["settings"]["size"], 25)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/v1/mixes/settings", "POST", {"user": "max", "settings": {"size": "big"}})
        self.assertEqual(caught.exception.code, 400)
        # Made again by hand (0.60.4): from the page and from the app, counted per listener and day.
        self.assertEqual(self.call("/api/mixes/again", "POST", {"user": "max", "tz": "Europe/Helsinki"})["times"], 1)
        got = self.call("/api/v1/mixes/again", "POST", {"user": "max", "tz": "Europe/Helsinki"})
        self.assertEqual((got["user"], got["times"]), ("max", 2))
        self.call("/api/mixes/keep", "POST", {"days": 14})
        self.assertEqual(self.call("/api/mixes?tz=Europe/Helsinki")["keep_days"], 14)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/mixes/keep", "POST", {"days": "a week"})
        self.assertEqual(caught.exception.code, 400)
        for wrong in ("at=soon", "lat=60", "lat=95&lon=0", "part=teatime", "days=someday", "movement=flying", "room=purple"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/v1/mixes?" + wrong)
            self.assertEqual(caught.exception.code, 400, wrong)
        self.assertIn("/api/v1/mixes", self.call("/api/v1/openapi.json")["paths"])
        self.assertEqual(self.app.mixes.asked, {})  # asked for a moment of their own: not remembered
        self.call("/api/v1/mixes?user=max&tz=Europe/Helsinki")
        self.assertEqual(self.app.mixes.asked["max"][0], "Europe/Helsinki")  # asked for now: theirs are made ahead (0.54)

    def test_the_ai_service_for_mix_names(self):
        """0.54: set on the page, its key never sent back; a test with what's typed; refused when wrong."""
        self.start()
        first = self.call("/api/ai")
        self.assertEqual((first["on"], first["has_key"], first["ready"], len(first["providers"])), (False, False, False, len(A.PROVIDERS)))
        saved = self.call("/api/ai", "POST", {"on": True, "provider": "OLLAMA", "address": "127.0.0.1:9", "model": "llama3.2"})
        self.assertEqual((saved["ready"], saved["provider"]), (True, "OLLAMA"))
        saved = self.call("/api/ai", "POST", {"provider": "OPENAI", "key": "sk-never-shown"})
        self.assertTrue(saved["has_key"])
        self.assertNotIn("sk-never-shown", json.dumps(self.call("/api/ai")))
        self.assertTrue(self.call("/api/v1/capabilities")["features"]["mixes"]["ai_names"])
        tested = self.call("/api/ai/test", "POST", {"provider": "OLLAMA", "address": "127.0.0.1:9"})
        self.assertFalse(tested["ok"])
        self.assertIn("Ollama can't be reached", tested["said"])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/ai", "POST", {"provider": "NOPE"})
        self.assertEqual(caught.exception.code, 400)

    def test_v1_capabilities_and_profiles_for_the_app(self):
        self.start()
        empty = self.call("/api/v1/capabilities")
        self.assertEqual((empty["service"], empty["api"]), ("siansa-beats", 1))
        self.assertEqual(empty["features"]["beat_grids"]["songs"], 0)
        self.assertFalse(empty["features"]["similar"]["available"])  # no song's sound is here yet
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        caps = self.call("/api/v1/capabilities")
        # 0.51: Essentia's traits; none on a build without the models.
        self.assertFalse(caps["features"]["traits"]["available"])
        self.assertEqual((caps["features"]["traits"]["songs"], caps["features"]["traits"]["sung"]), (0, 0))
        self.assertIn("mirex_cheerful", caps["features"]["traits"]["names"])
        self.assertEqual(caps["songs"]["analysed"], 3)
        self.assertEqual(caps["features"]["beat_grids"]["songs"], 3)
        self.assertEqual(caps["features"]["loudness"]["songs"], 2)  # t96w couldn't be measured
        self.assertEqual(caps["limits"]["profile_ids"], 500)

        answer = self.call("/api/v1/profiles?ids=t140,nope,t96w,t140")
        self.assertEqual(answer["schema_version"], 1)
        self.assertEqual(answer["pending"], ["nope"])
        profiles = {p["track_id"]: p for p in answer["profiles"]}
        self.assertEqual(set(profiles), {"t140", "t96w"})
        p = profiles["t140"]
        self.assertEqual((p["ref_lufs"], p["start_ramp"], p["end_ramp"], p["duration_ms"]), (-9.5, "xAAA", "xAAB", 60000))
        self.assertEqual((p["key"], p["scale"], p["beat_grid"]), ("A", "minor", "siansa_beats"))
        self.assertAlmostEqual(p["intro_bpm"], 140.0, delta=0.1)
        self.assertNotIn("beats_until_ms", p)  # nulls are left out, as the plugin did
        # 0.74: each end's key and sound, those not known left out
        self.assertEqual((p["outro_key"], p["outro_scale"], p["intro_sound"], p["outro_sound"]), ("C", "major", [1.5, -1.5], [-0.5, 0.5]))
        self.assertNotIn("intro_key", p)
        grid_only = profiles["t96w"]  # its beats, without loudness: the app levels it by its tags
        self.assertEqual((grid_only["ref_lufs"], grid_only["start_ramp"], grid_only["duration_ms"]), (None, "", 0))
        self.assertNotIn("key", grid_only)
        self.assertEqual(grid_only["beat_grid"], "siansa_beats")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/v1/profiles?ids=" + ",".join(str(n) for n in range(501)))
        self.assertEqual(caught.exception.code, 400)
        self.assertEqual(self.call("/api/status")["loudness"]["measured"], 2)

        # 0.78: how each end meets each start, by the songs' maps; only songs with them.
        from beats import fingerprint as fp

        def song_map(which, seconds):
            n = int((seconds - fp.WINDOW_SECONDS) // fp.MAP_HOP_SECONDS) + 1
            v = np.zeros((n, fp.SIZE), np.float32)
            for i in range(n):
                v[i, which(i * fp.MAP_HOP_SECONDS)] = 1.0
            return {"hop": fp.MAP_HOP_SECONDS, "window": fp.WINDOW_SECONDS, "count": n,
                    "codes": (v * 127).astype(np.int8).tobytes(), "energy": np.zeros(n, np.int8).tobytes(),
                    "percussive": np.zeros(n, np.uint8).tobytes()}
        length = self.app.store.song("t140")["duration"]
        self.app.store.save_map("t140", song_map(lambda s: 5 if s >= length - 20 else 1, length), fp.VERSION)
        self.app.store.save_map("t96w", song_map(lambda s: 5 if 6 <= s < 12 else 2, 60), fp.VERSION)
        answer = self.call("/api/v1/meet", "POST", {"from": ["t140", "nope"], "to": ["t96w", "t140"]})
        self.assertEqual(len(answer["pairs"]), 1)  # not a song with itself, nor one without a map
        pair = answer["pairs"][0]
        self.assertEqual((pair["from"], pair["to"]), ("t140", "t96w"))
        self.assertGreater(pair["score"], 0.99)
        self.assertGreaterEqual(pair["out_ms"], (length - 20) * 1000 - fp.MAP_HOP_SECONDS * 1000)
        self.assertIn(pair["in_ms"], (6000, 9000))
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/v1/meet", "POST", {"from": "t140"})
        self.assertEqual(caught.exception.code, 400)
        self.assertEqual(self.call("/api/status")["fingerprints"]["done"], 2)
        self.assertFalse(self.call("/api/v1/capabilities")["features"]["meet"]["available"])  # no weights here

    def test_follow_tempo_changes_is_off_until_switched_on(self):
        """0.75: Setup's Follow tempo changes (beats.casm), read by the tracker before each song."""
        self.start()
        self.assertEqual(self.call("/api/beats/follow"), {"on": False})
        self.assertEqual(self.call("/api/beats/follow", "POST", {"on": True}), {"on": True})
        self.assertTrue(self.app.follows_tempo())
        if hasattr(self.app.tracker, "follow"):
            self.assertTrue(self.app.tracker.follow())
        self.assertEqual(self.call("/api/beats/follow", "POST", {"on": False}), {"on": False})

    def test_the_loudness_dashboard(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        report = self.call("/api/loudness")
        self.assertEqual((report["measured"], report["failed"], report["waiting"]), (2, 1, 0))
        self.assertEqual(report["sources"], {"beats": 2, "plugin": 0})
        self.assertEqual(report["with_key"], 2)
        self.assertEqual(report["keys"], {"A minor": 2})
        self.assertEqual(sum(report["lufs"]["counts"]), 2)
        self.assertEqual((report["lufs"]["quietest"], report["lufs"]["loudest"]), (-12.25, -9.5))
        self.assertEqual(report["failed_songs"][0]["title"], "Waltz")
        song = self.call("/api/songs/t140")
        self.assertEqual((song["measure"]["ref_lufs"], song["measure"]["key"], song["measure"]["source"]), (-9.5, "A", "beats"))
        row = next(s for s in self.call("/api/songs") if s["id"] == "t96w")
        self.assertIn("nope", row["sound"]["error"])
        status = self.call("/api/status")
        self.assertEqual(status["connections"], {
            "navidrome": True, "api_key": False, "password": False, "secret_key": "data folder",
            "left_in_container": ["NAVIDROME_PASSWORD", "AUDIOMUSE_URL", "AUDIOMUSE_TOKEN"]})

    def test_v1_genres_about_and_bad_blends(self):
        self.start(style=FakeStyle(os.path.join(self.tmp, "models"), on=True))
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.assertEqual(self.call("/api/v1/genres")["genres"], self.call("/api/genres")["genres"])
        listed = {g["style"]: g for g in self.call("/api/v1/genres")["genres"]}
        self.assertEqual(listed["Trance"]["libraries"], {"1": listed["Trance"]["songs"]})  # each library's songs
        trance = self.call("/api/v1/genre?name=Trance")
        self.assertEqual((set(trance["ids"]), trance["styles"]), ({"t140"}, ["Electronic---Trance"]))  # t96w is tagged Pop
        for path in ("/api/v1/genre", "/api/v1/genre/about", "/api/v1/genre?name=Trance&limit=x"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call(path)
            self.assertEqual(caught.exception.code, 400, path)
        self.app.store.set_setting("about:trance", {"summary": "Fast.", "url": "https://en.wikipedia.org/wiki/Trance_music",
                                                    "source": "Wikipedia", "title": "Trance music", "at": time.time(), "v": 2})
        about = self.call("/api/v1/genre/about?name=Trance")  # kept: not looked up on Wikipedia in the tests
        self.assertEqual((about["name"], about["about"]["summary"]), ("Trance", "Fast."))
        self.assertEqual(about["status"], "found")
        self.app.store.set_setting("about:polka", {"at": time.time(), "v": 2})  # Wikipedia has nothing on it
        self.assertEqual(self.call("/api/v1/genre/about?name=Polka")["status"], "missing")
        self.app.store.set_setting("about:surf", {"failed": True, "at": time.time(), "v": 2})
        self.assertEqual(self.call("/api/v1/genre/about?name=Surf")["status"], "failed")
        made = self.call("/api/v1/bad-blends", "POST", {"from_id": "t140", "to_id": "t122", "technique": "echo out"})
        self.assertEqual(self.call("/api/bad-blends")[0]["id"], made["id"])
        # Clear all: a fresh start for the next day's testing.
        self.call("/api/v1/bad-blends", "POST", {"from_id": "t122", "to_id": "t140", "technique": "quick swap"})
        self.assertEqual(self.call("/api/bad-blends", "DELETE")["removed"], 2)
        self.assertEqual(self.call("/api/bad-blends"), [])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/v1/bad-blends", "POST", {"from_id": "t140"})
        self.assertEqual(caught.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/v1/nothing")
        self.assertEqual(caught.exception.code, 404)
        spec = self.call("/api/v1/openapi.json")
        self.assertEqual(spec["info"]["version"], "1")
        for path in ("/api/v1/capabilities", "/api/v1/profiles", "/api/v1/genres", "/api/v1/genre", "/api/v1/genre/about",
                     "/api/v1/bad-blends", "/api/v1/listens", "/api/v1/skips", "/api/v1/listens/now", "/api/v1/listens/top", "/api/v1/listens/totals", "/api/v1/loves",
                     "/api/v1/songs/genres"):
            self.assertIn(path, spec["paths"])

    def test_v1_similar_albums_and_artists_need_the_songs_sound(self):
        self.start()
        self.assertFalse(self.call("/api/v1/capabilities")["features"]["similar"]["available"])
        albums = self.call("/api/v1/similar/albums?track_id=t140")
        self.assertEqual((albums["source"], albums["similar"]), ("beats", []))  # not known yet: empty, never an error
        for path, code in (("/api/v1/similar/albums", 400), ("/api/v1/similar/albums?artist=x", 400),
                           ("/api/v1/similar/albums?track_id=t140&server=nowhere", 400),
                           ("/api/v1/similar/artists?track_id=t140&server=nowhere", 400)):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call(path)
            self.assertEqual(caught.exception.code, code, path)

    def _signed_in(self):
        """A session cookie for this browser, as the sign-in page gets one."""
        r, _ = self.call("/api/signin", "POST", {"password": self.password}, password="", raw=True)
        return r.headers["Set-Cookie"].split(";", 1)[0]

    @staticmethod
    def _tv_code():
        """A device's code: its claim code, its private key, and its public key as the code says it."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        b64 = lambda raw: base64.urlsafe_b64encode(raw).decode().rstrip("=")  # noqa: E731
        private = ec.generate_private_key(ec.SECP256R1())
        public = private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return b64(os.urandom(16)), private, b64(public)

    def test_a_tv_added_from_its_qr_code_gets_a_key_of_its_own(self):
        # 0.96, 0.97: adding devices over the network is secure.
        from beats.devices import open_sealed

        self.start(password="s3cret")
        cookie = {"Cookie": self._signed_in()}
        code, private, pk = self._tv_code()
        # The page shows the same six digits as the device, from its public key.
        shown = self.call("/api/tv/check", "POST", {"pk": pk}, password="", headers=cookie)["check"]
        self.assertRegex(shown, r"^\d{3} \d{3}$")
        self.assertEqual(self.call(f"/api/tv/check?pk={pk}", password="", headers=cookie)["check"], shown)  # the old way
        for bad in ({"pk": "short"}, {"pk": 7}, {}, [], ["pk"], "pk", 7):  # not a key, or not an object at all
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/tv/check", "POST", bad, password="", headers=cookie)
            self.assertEqual(caught.exception.code, 400, bad)
        # The same for the requests that are open to anyone: a body that isn't an object is answered, not dropped.
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/signin", "POST", ["s3cret"], password="")
        self.assertEqual(caught.exception.code, 401)
        # The device asks while its code shows: nothing yet, and it needs no key to ask.
        self.assertEqual(self.call(f"/api/tv/claim?code={code}", password=""), {"waiting": True})
        added = self.call("/api/tv/add", "POST", {"code": code, "name": "Living room", "pk": pk}, password="", headers=cookie)
        sealed = self.call(f"/api/tv/claim?code={code}", password="")
        given = open_sealed(private, sealed)
        self.assertEqual((given["id"], given["name"]), (added["added"], "Living room"))
        # Again until the device says it has it; the same code can't be added twice meanwhile.
        self.assertEqual(self.call(f"/api/tv/claim?code={code}", password=""), sealed)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/tv/add", "POST", {"code": code, "name": "Living room", "pk": pk}, password="", headers=cookie)
        self.assertEqual(caught.exception.code, 409)
        # Only with the new key can it say it has it.
        for headers in ({}, {"Authorization": "Bearer not-the-key"}):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/tv/claimed", "POST", {"code": code}, password="", headers=headers)
            self.assertEqual(caught.exception.code, 404)
        bearer = {"Authorization": f"Bearer {given['key']}"}
        self.assertEqual(self.call("/api/tv/claimed", "POST", {"code": code}, password="", headers=bearer), {"claimed": True})
        self.assertEqual(self.call(f"/api/tv/claim?code={code}", password=""), {"waiting": True})
        # The device's key works as an app's key does, its use written down, and only until it's removed.
        self.assertEqual(self.call("/api/v1/capabilities", password="", headers={**bearer, "User-Agent": "Siansa TV/1.9"})["api"], 1)
        uses_written()
        listed = self.call("/api/devices", password="", headers=cookie)["devices"][0]
        self.assertEqual((listed["name"], listed["kind"]), ("Living room", "tv"))
        self.assertIsNotNone(listed["used"])
        # A device's key can't add or remove devices: only a browser signed in on the page.
        for method, path, body in (("POST", "/api/tv/add", {"code": self._tv_code()[0], "pk": pk}), ("DELETE", f"/api/devices/{given['id']}", None)):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call(path, method, body, password="", headers=bearer)
            self.assertEqual(caught.exception.code, 403, path)
        self.assertEqual(self.call(f"/api/devices/{given['id']}", "DELETE", password="", headers=cookie)["removed"], given["id"])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/v1/profiles?ids=t140", password="", headers=bearer)
        self.assertEqual(caught.exception.code, 401)

    def test_a_phone_adds_the_tv_it_set_up(self):
        # 0.98: Siansa Beats connects by itself when the TV is set up from the phone.
        from beats.devices import open_sealed

        self.start(password="s3cret", api_key="k3y")
        phone_id, phone_key = self.app.devices.add("Siansa (Pixel 8)", "phone")
        tv_id, tv_key = self.app.devices.add("Siansa TV (old)", "tv")
        app_id, app_key = self.app.devices.add("Another app", "app")
        code, private, pk = self._tv_code()
        bearer = {"Authorization": f"Bearer {phone_key}"}
        added = self.call("/api/tv/add", "POST", {"code": code, "name": "Siansa TV (SHIELD)", "pk": pk}, password="", headers=bearer)
        given = open_sealed(private, self.call(f"/api/tv/claim?code={code}", password=""))
        self.assertEqual(given["id"], added["added"])
        listed = next(d for d in self.call("/api/devices", password="", headers=bearer)["devices"] if d["id"] == added["added"])
        self.assertEqual((listed["kind"], listed["added_by"]), ("tv", "Siansa (Pixel 8)"))
        # Only a phone, only for a TV, only from the home network.
        for key, kind, extra in ((phone_key, "phone", {}), (tv_key, "tv", {}), (app_key, "tv", {}), ("k3y", "tv", {}),
                                 ("not-a-key", "tv", {}), (phone_key, "tv", {"X-Forwarded-For": "8.8.8.8"})):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/tv/add", "POST", {"code": self._tv_code()[0], "pk": pk, "kind": kind}, password="",
                          headers={"Authorization": f"Bearer {key}", **extra})
            self.assertIn(caught.exception.code, (401, 403), (kind, extra))
        # Its key lasts as long as the phone's: removing the phone removes the TV it added, and nothing else
        # (Gitar's review of #242). Removing the TV alone leaves the phone.
        self.assertEqual(self.call("/api/v1/capabilities", password="", headers={"Authorization": f"Bearer {given['key']}"})["api"], 1)
        self.assertTrue(self.app.devices.remove(phone_id))
        self.assertIsNone(self.app.devices.kind_of(added["added"]))
        self.assertEqual({tv_id, app_id}, {d["id"] for d in self.app.devices.listed()})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/v1/capabilities", password="", headers={"Authorization": f"Bearer {given['key']}"})
        self.assertEqual(caught.exception.code, 401)
        other_phone, _ = self.app.devices.add("Siansa (Pixel 9)", "phone")
        tv2, _ = self.app.devices.add("Siansa TV (2)", "tv", added_by=other_phone)
        self.assertTrue(self.app.devices.remove(tv2))
        self.assertEqual(self.app.devices.kind_of(other_phone), "phone")

    def test_a_phone_is_added_the_same_way(self):
        self.start()
        code, private, pk = self._tv_code()
        self.call("/api/tv/add", "POST", {"code": code, "name": "Siansa (Pixel 8)", "pk": pk, "kind": "phone"})
        self.assertEqual(self.call("/api/devices")["devices"][0]["kind"], "phone")

    def test_a_tv_is_added_only_from_the_home_network(self):
        self.start()
        code, _, pk = self._tv_code()
        outside = {"X-Forwarded-For": "8.8.8.8"}
        for method, path, body in (("POST", "/api/tv/add", {"code": code, "pk": pk}), ("GET", f"/api/tv/claim?code={code}", None),
                                   ("POST", "/api/tv/claimed", {"code": code}), ("GET", f"/add-tv?code={code}&pk={pk}", None)):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call(path, method, body, headers=outside, raw=True)
            self.assertEqual(caught.exception.code, 403, path)
        self.assertEqual(self.app.devices.listed(), [])
        r, page = self.call(f"/add-tv?code={code}&pk={pk}&name=TV", raw=True)
        self.assertIn(b"Add this TV", page)
        self.assertEqual(r.headers["Referrer-Policy"], "no-referrer")
        # Only with a device's claim code and public key.
        for body in ({"code": "short", "pk": pk}, {"code": code, "pk": "short"}, {"pk": pk}):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/tv/add", "POST", body)
            self.assertEqual(caught.exception.code, 400, body)
        for path in ("/api/tv/claim?code=short", "/api/tv/check?pk=short"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call(path)
            self.assertEqual(caught.exception.code, 400, path)

    def test_without_a_password_only_the_home_network_is_let_in(self):
        self.start()
        outside = {"X-Forwarded-For": "8.8.8.8"}
        for method, path, body in (("GET", "/api/status", None), ("GET", "/api/servers", None),
                                   ("POST", "/api/access/password", {"password": "longenough"}), ("GET", "/", None)):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call(path, method, body, password="", headers=outside, raw=True)
            self.assertEqual(caught.exception.code, 403, path)
            self.assertIn(b"no password yet", caught.exception.read(), path)
        self.assertFalse(self.app.access().get("password"))
        self.assertEqual(self.call("/api/health", password="", headers=outside)["status"], "ok")  # Docker's check stays open
        self.assertIn("servers", self.call("/api/servers", password=""))  # the home network: open, as before

    def test_with_a_password_it_is_asked_for_from_anywhere(self):
        self.start(password="s3cret")
        outside = {"X-Forwarded-For": "8.8.8.8"}
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/servers", password="", headers=outside, raw=True)
        self.assertEqual(caught.exception.code, 401)
        self.assertIn("servers", self.call("/api/servers", headers=outside))  # the password itself, from anywhere

    def test_an_api_key_for_the_app(self):
        self.start(password="s3cret", api_key="k3y")
        self.assertEqual(self.call("/api/v1/capabilities", password="", headers={"Authorization": "Bearer k3y"})["api"], 1)
        self.assertEqual(self.call("/api/v1/capabilities", password="", headers={"Authorization": "Bearer s3cret"})["api"], 1)
        self.assertEqual(self.call("/api/v1/capabilities")["api"], 1)  # Basic with the password
        for header in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic " + base64.b64encode(b"siansa:k3y").decode()}):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/v1/profiles?ids=t140", password="", headers=header)
            self.assertEqual(caught.exception.code, 401, header)
        self.assertEqual(self.call("/api/health", password="")["status"], "ok")

    def test_songs_analysed_before_get_their_loudness_while_the_queue_is_empty(self):
        Worker.MEASURE_IDLE_SECONDS = 0.5
        self.addCleanup(setattr, Worker, "MEASURE_IDLE_SECONDS", 60.0)
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        with self.app.store.lock, self.app.store.db:  # as 0.19 left them: beats, no loudness
            self.app.store.db.execute("DELETE FROM measures")
        end = time.time() + 20
        while time.time() < end and self.app.store.measure_counts(1)["waiting"]:
            time.sleep(0.2)
        self.assertEqual(self.app.store.measure_counts(1), {"measured": 2, "whole": 2, "failed": 1, "waiting": 0, "total": 3})
        self.assertEqual(self.call("/api/v1/profiles?ids=t122")["profiles"][0]["ref_lufs"], -12.25)

    def test_the_log_shows_every_step_with_debug_details_and_no_secrets(self):
        from beats import log

        self.start()
        log.setup("info")
        self.assertEqual(self.call("/api/log/level", "POST", {"level": "debug"}), {"level": "debug"})
        self.assertEqual(self.app.store.setting("log_level"), "debug")
        self.assertEqual(self.call("/api/status")["log_level"], "debug")
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        lines = self.call("/api/log?limit=5000")["lines"]
        text = "\n".join(l["message"] for l in lines)
        self.assertIn("downloaded", text)
        self.assertIn("the model found", text)
        self.assertIn("getMusicFolders", text)  # the requests to Navidrome, with their times
        self.assertTrue(any(l["level"] == "error" and "Broken failed" in l["message"] for l in lines))
        self.assertNotRegex(text, r"[?&]t=[0-9a-f]{6}")  # Subsonic's login token never reaches the log
        newer = self.call(f"/api/log?after={lines[-1]['n']}")["lines"]
        self.assertTrue(all(l["n"] > lines[-1]["n"] for l in newer))
        self.assertEqual(self.call("/api/log?level=warn&limit=5000")["lines"],
                         [l for l in self.call("/api/log?limit=5000")["lines"] if l["level"] in ("warn", "error")])
        # The Overview's analysis log (0.88.1): the songs and the libraries, not the rest, and only of the last minutes.
        log.get("mixes").info("Mixes for max made")
        self.app.store.event("A new key for the app was made")
        own = "\n".join(l["message"] for l in self.call("/api/log?analysis=1&level=info&limit=5000")["lines"])
        self.assertIn("Broken failed", own)
        self.assertIn("Read the libraries", own)
        self.assertNotIn("Mixes for max", own)
        self.assertNotIn("A new key", own)
        self.assertNotIn("getMusicFolders", "\n".join(l["message"] for l in self.call("/api/log?analysis=1&limit=5000")["lines"]))
        with mock.patch.object(log, "ANALYSIS_SECONDS", -1):
            self.assertEqual(self.call("/api/log?analysis=1")["lines"], [])
        r, body = self.call("/api/log/download", raw=True)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        self.assertIn(b"ERROR", body)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/log/level", "POST", {"level": "loud"})
        self.assertEqual(e.exception.code, 400)
        self.call("/api/log/level", "POST", {"level": "info"})
        before = self.call("/api/log?limit=1")["lines"][-1]["n"]
        self.call("/api/songs/t140/analyse", "POST")
        self.wait_done()
        self.assertFalse([l for l in self.call(f"/api/log?after={before}&limit=5000")["lines"] if l["level"] == "debug"])

    def test_songs_that_failed_on_a_fixed_bug_are_analysed_again(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.app.store.set_state("t140", "failed", "'bars'")
        calls = self.tracker.calls
        self.app.worker.regrid()
        self.wait_done()
        self.assertEqual(self.tracker.calls, calls + 1)
        states = {s["id"]: s["state"] for s in self.call("/api/songs")}
        self.assertEqual(states["t140"], "done")
        self.assertEqual(states["bad"], "failed")  # its own error, not a fixed bug: left alone

    def test_genres_come_from_the_tags_and_the_sound(self):
        style = FakeStyle(os.path.join(self.tmp, "models"))
        self.start(style=style)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        songs = {s["id"]: s for s in self.call("/api/songs")}
        self.assertEqual({g["source"] for s in songs.values() for g in s["genres"]} - {"tag", "sound"}, set())  # no vote
        self.assertEqual({sid for sid, _ in style.calls}, {"t140", "t122", "t96w"})  # from the samples on hand
        self.assertEqual(self.call("/api/genres/rules")["rules"], {"top": 0.3, "other": 0.5, "tag": 0.3, "tags": True})
        # Tagged Trance, heard as Trance: Trance. Tagged Pop, heard as Trance: Pop, as tagged, never Trance.
        radio = self.call("/api/genre?name=" + urllib.parse.quote("Electronic / Trance"))
        self.assertEqual((radio["styles"], radio["ids"], radio["songs"], radio["weights"]),
                         (["Electronic---Trance"], ["t140"], 1, [0.71]))
        self.assertEqual(self.call("/api/genre?name=Pop")["ids"], ["t96w"])
        self.assertEqual(self.call("/api/genre?name=Ballad")["ids"], [])
        # Tagged House, heard as Deep House first and House second: House, the tag it hears.
        self.assertEqual(self.call("/api/genre?name=House")["ids"], ["t122"])
        self.assertEqual(self.call("/api/genre?name=" + urllib.parse.quote("Deep House"))["ids"], [])
        # A family has the songs in any of its styles.
        self.assertEqual(set(self.call("/api/genre?name=Electronic")["ids"]), {"t140", "t122"})
        self.assertEqual(self.call("/api/genre?name=Opera")["ids"], [])
        listed = self.call("/api/genres")
        self.assertEqual(listed["genres"][0], {"label": "Electronic---House", "genre": "Electronic", "style": "House",
                                               "songs": 1, "name": "House", "by": "sound", "libraries": {"1": 1}})
        self.assertEqual({g["name"]: g["songs"] for g in listed["genres"]}, {"House": 1, "Pop": 1, "Trance": 1})
        self.assertEqual(listed["rules"]["tags"], True)
        # By the sound alone: the strict rule, nothing re-heard.
        calls = len(style.calls)
        rules = self.call("/api/genres/rules", "POST", {"tags": False})["rules"]
        self.assertEqual(rules, {"top": 0.3, "other": 0.5, "tag": 0.3, "tags": False})
        self.assertEqual(self.call("/api/genre?name=Trance")["ids"], ["t140", "t96w"])
        self.assertEqual({g["name"]: g["songs"] for g in self.call("/api/genres")["genres"]},
                         {"Trance": 2, "Deep House": 1, "House": 1})  # Progressive Trance 0.40 is under 0.50
        self.call("/api/genres/rules", "POST", {"other": 0.4})
        self.assertIn("Progressive Trance", {g["name"] for g in self.call("/api/genres")["genres"]})
        self.call("/api/genres/rules", "POST", {"top": 0.6})
        self.assertEqual(self.call("/api/genre?name=Trance")["ids"], ["t140"])  # t96w's 0.55 isn't enough now
        self.assertEqual(len(style.calls), calls)
        status = self.call("/api/status")["styles"]
        self.assertTrue(status["available"])
        self.assertEqual(status["done"], 3)
        self.assertEqual(status["failed"], 0)  # the broken one failed before: not asked for its style
        _, csv_body = self.call("/api/export.csv", raw=True)
        self.assertIn("Trance 0.71 / Progressive Trance 0.40", csv_body.decode())

    def test_by_the_sound_alone_a_genre_needs_a_strong_score(self):
        # t122: a country song with a synthy sheen, Electro House its faint fourth guess; t96w heard only faintly.
        class Country(FakeStyle):
            HEARD = dict(FakeStyle.HEARD, t96w=[("Pop---Ballad", 0.08), ("Electronic---Trance", 0.05)],
                         t122=[("Folk, World, & Country---Country", 0.5), ("Pop---Ballad", 0.3), ("Electronic---Synth-pop", 0.2),
                               ("Electronic---Electro House", 0.18), ("Electronic---House", 0.16)])
        style = Country(os.path.join(self.tmp, "models"))
        self.start(style=style)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        # With its tags, t122 stays House: the sound doesn't hear it (0.16), and never adds Country of its own.
        self.assertEqual(self.call("/api/v1/genre?name=House")["ids"], ["t122"])
        self.assertEqual(self.call("/api/v1/genre?name=Country")["ids"], [])
        self.call("/api/genres/rules", "POST", {"tags": False})
        self.assertEqual(self.call("/api/v1/genre?name=Ballad")["ids"], [])  # t96w's best is under 0.30, t122's second under 0.50
        trance = self.call("/api/v1/genre?name=Trance")
        self.assertEqual((trance["ids"], trance["weights"], trance["sure"]), (["t140"], [0.71], 1))
        for faint in ("Synth-pop", "Electro House", "House"):
            self.assertEqual(self.call("/api/v1/genre?name=" + urllib.parse.quote(faint))["ids"], [], faint)
        everything = self.call("/api/v1/genre?name=Electronic")  # no limit asked: all of them
        self.assertEqual((set(everything["ids"]), everything["songs"]), ({"t140"}, 1))
        self.assertEqual(self.call("/api/v1/genre?name=Country")["ids"], ["t122"])
        one = self.call("/api/v1/genre?name=Trance&limit=1")
        self.assertEqual((len(one["ids"]), one["songs"]), (1, 1))
        # A song with nothing strong enough is in no genre, so it isn't counted.
        self.assertNotIn("t96w", {i for g in ("Ballad", "Trance") for i in self.call(f"/api/v1/genre?name={g}")["ids"]})

    def test_each_songs_own_genres_for_what_a_mix_has_to_offer(self):
        style = FakeStyle(os.path.join(self.tmp, "models"))
        style.HEARD = dict(style.HEARD, t96w=[("Pop---Ballad", 0.08), ("Electronic---Trance", 0.05)])
        self.start(style=style)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        caps = self.call("/api/v1/capabilities")
        self.assertTrue(caps["features"]["genres"]["per_song"])
        self.assertEqual(caps["limits"]["genre_ids"], 500)
        answer = self.call("/api/v1/songs/genres?ids=t96w,t140,nothing")
        self.assertEqual(set(answer["songs"]), {"t96w", "t140"})  # a song not here isn't in it
        self.assertEqual([(g["name"], g["genre"], g["score"]) for g in answer["songs"]["t96w"]], [("Ballad", "Pop", 0.08)])  # its best, however low
        scores = [g["score"] for g in answer["songs"]["t140"]]
        self.assertEqual(scores, sorted(scores, reverse=True))  # its best first
        self.assertTrue(all(s >= answer["minimum"] for s in scores[1:]))
        self.assertIn("Trance", [g["name"] for g in answer["songs"]["t140"]])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/v1/songs/genres")
        self.assertEqual(caught.exception.code, 400)

    def test_the_genres_are_sorted_again_only_when_something_changed(self):
        """1.11.1: they were for their age alone, each time the app was opened after a while, and every other answer
        waited behind it."""
        from beats.kept import Kept

        self.start(style=FakeStyle(os.path.join(self.tmp, "models")))
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        sorts, sort = [], self.app._genre_songs_of

        def counted(server):
            sorts.append(server)
            return sort(server)

        def songs(name):
            return next((g["songs"] for g in self.app.genre_list() if g["name"] == name), 0)

        def soon(name, count):
            end = time.monotonic() + 10
            while songs(name) != count and time.monotonic() < end:
                time.sleep(0.02)
            self.assertEqual(songs(name), count)

        self.app._kept.clear()
        self.app._genre_songs_of = counted
        before = songs("Trance")
        self.assertGreater(before, 0)
        self.assertEqual(len(sorts), 1)
        for kept in self.app._kept.values():
            kept.at -= 7200  # nobody asked for two hours, and nothing changed
        with mock.patch.object(Kept, "refresh") as again:
            self.assertEqual(songs("Trance"), before)
            self.app.genre_songs("Trance")
        again.assert_not_called()
        self.assertEqual(len(sorts), 1)

        # Everything it's made from is noticed: a library read with a new song in it, a song heard, the rules, a song gone.
        store = self.app.store
        for song_id, tags in (("new", ["Christian"]), ("plain", [])):
            store.link_songs("main", "1", [{"id": song_id, "title": song_id, "artist": "A", "album": "B", "duration": 60,
                                            "suffix": "mp3", "tag_bpm": None, "genres": tags, "path": f"A/B/{song_id}.mp3"}])
        soon("Christian", 1)
        store.set_genres("plain", "sound", ["Electronic---Trance"], [0.9])
        soon("Trance", before + 1)
        self.app.set_genre_rules({"tags": False})
        soon("Christian", 0)
        self.app.set_genre_rules({"tags": True})
        soon("Christian", 1)
        store.remove("new")
        soon("Christian", 0)

    def test_the_genre_list_follows_a_sort_that_takes_long(self):
        """A list asked for while the songs were still being sorted is of the old ones: it mustn't stay (1.11.1)."""
        self.start(style=FakeStyle(os.path.join(self.tmp, "models")))
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.app.genre_list()
        gate, sorting, sort = threading.Event(), threading.Event(), self.app._genre_songs_of

        def slow(server):
            sorting.set()
            gate.wait(10)
            return sort(server)

        self.app._genre_songs_of = slow
        for kept in self.app._kept.values():
            kept.took = 0.0  # however long it took here: a change is looked at straight away
        self.app.store.set_genres("t96w", "tag", ["Christian"])
        self.assertNotIn("Christian", [g["name"] for g in self.app.genre_list()])  # the last one, at once
        self.assertTrue(sorting.wait(5))
        self.assertNotIn("Christian", [g["name"] for g in self.app.genre_list()])
        gate.set()
        end = time.monotonic() + 10
        while "Christian" not in [g["name"] for g in self.app.genre_list()] and time.monotonic() < end:
            time.sleep(0.02)
        self.assertIn("Christian", [g["name"] for g in self.app.genre_list()])

    def test_the_genre_list_follows_the_songs_when_a_server_is_added_meanwhile(self):
        """With a second server the songs are kept under another name: the list has to follow those (1.11.1)."""
        self.start(style=FakeStyle(os.path.join(self.tmp, "models")))
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.app._kept.clear()
        only, sort = self.app.only, self.app._genre_songs_of

        def added_meanwhile(server):
            self.app.only = lambda server: server  # as it answers with two servers
            return sort(server)

        self.app._genre_songs_of = added_meanwhile
        self.assertIsNone(only("main"))
        self.app.genre_list()
        self.app.store.set_genres("t96w", "tag", ["Christian"])
        end = time.monotonic() + 10
        while "Christian" not in [g["name"] for g in self.app.genre_list()] and time.monotonic() < end:
            time.sleep(0.02)
        self.assertIn("Christian", [g["name"] for g in self.app.genre_list()])

    def test_genres_voted_before_are_removed(self):
        style = FakeStyle(os.path.join(self.tmp, "models"))
        self.start(style=style)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.app.store.set_genres("t96w", "vote", ["Pop---Ballad"], [0.45])  # as 0.27 kept it, from its Pop tag
        self.assertEqual(self.app.store.drop_votes(), 1)
        self.assertEqual(self.app.store.drop_votes(), 0)
        self.assertEqual([g for g in self.app.store.genres("t96w") if g["source"] == "vote"], [])
        self.assertEqual(self.call("/api/genre?name=Ballad")["ids"], [])

    def test_songs_analysed_before_get_their_styles_while_the_queue_is_empty(self):
        style = FakeStyle(os.path.join(self.tmp, "models"), on=False)
        self.start(style=style)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.assertEqual(style.calls, [])
        style.on = True  # an update brings the model
        end = time.time() + 20
        while time.time() < end and self.call("/api/status")["styles"].get("done", 0) < 3:
            time.sleep(0.2)
        self.assertEqual(self.call("/api/status")["styles"]["done"], 3)
        self.call("/api/genres/rules", "POST", {"tags": False})  # the sound alone: t96w is tagged Pop
        self.assertEqual(set(self.call("/api/genre?name=Trance")["ids"]), {"t140", "t96w"})

    def test_on_a_gpu_songs_analysed_before_are_heard_two_at_a_time(self):
        """0.41: a GPU hears the waiting songs in passes of two, the next ones fetched meanwhile;
        each song still gets its own styles, and a pass that fails is heard one by one. A pass that runs out of the
        GPU's memory (0.42.2) is the last pass of two: one a pass from then on, said once in Activity."""
        class Gpu(FakeStyle):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.passes, self.fail_once, self.songs_at_once, self.problem = [], True, 2, None

            def one_at_a_time(self, why):
                self.songs_at_once, self.problem = 1, f"the style model hears one song at a time on the GPU: {why}"
                return True

            def many(self, songs):
                self.loaded = True
                ids = [samples.song_id for samples, _ in songs]
                self.passes.append(ids)
                if self.fail_once:
                    self.fail_once = False
                    raise RuntimeError("CUDA out of memory. Tried to allocate 2.03 GiB")
                return [self.HEARD.get(i, []) for i in ids]

        style = Gpu(os.path.join(self.tmp, "models"), on=False)
        self.start(style=style)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        style.on = True
        end = time.time() + 20
        while time.time() < end and self.call("/api/status")["styles"].get("done", 0) < 3:
            time.sleep(0.2)
        self.assertEqual(self.call("/api/status")["styles"]["done"], 3)
        self.assertEqual([len(p) for p in style.passes], [2])  # the one pass of two, which didn't fit
        self.assertEqual(len(style.calls), 3)  # its two heard one by one, then the third alone: one a pass now
        self.assertEqual(style.songs_at_once, 1)
        self.assertIn("one song at a time", " ".join(e["message"] for e in self.app.store.events()))
        self.call("/api/genres/rules", "POST", {"tags": False})  # the sound alone: t96w is tagged Pop
        self.assertEqual(set(self.call("/api/genre?name=Trance")["ids"]), {"t140", "t96w"})
        self.assertEqual(self.call("/api/genre?name=" + urllib.parse.quote("Deep House"))["ids"], ["t122"])

    def test_a_gpu_that_disagrees_is_let_go_and_every_song_is_heard_again(self):
        """0.37.1 (a country album scored 0.7 as electro house): the model checks the GPU's scores
        against the CPU's on the first real song; when they differ, the songs' styles are doubted, kept in use, and
        each is heard again on the CPU, which replaces them."""
        style = FakeStyle(os.path.join(self.tmp, "models"))
        self.start(style=style)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.assertEqual(self.call("/api/status")["styles"]["done"], 3)
        self.call("/api/genres/rules", "POST", {"tags": False})  # the sound alone: t96w is tagged Pop
        self.assertEqual(set(self.call("/api/genre?name=Trance")["ids"]), {"t140", "t96w"})
        # The check comes back bad: the styles are doubted (still there for a radio) and heard again.
        style.checked = {"diff": 0.3, "ok": False}
        style.problem = "the style model's scores on the GPU differ from ONNX Runtime's by 0.30"
        before = len(style.calls)
        self.app.worker._style_checked()
        self.call("/api/genres/rules", "POST", {"tags": False})  # the sound alone: t96w is tagged Pop
        self.assertEqual(set(self.call("/api/genre?name=Trance")["ids"]), {"t140", "t96w"})
        self.assertEqual(self.call("/api/status")["styles"]["done"], 0)
        end = time.time() + 20
        while time.time() < end and self.call("/api/status")["styles"].get("done", 0) < 3:
            time.sleep(0.2)
        self.assertEqual(self.call("/api/status")["styles"]["done"], 3)
        self.assertGreaterEqual(len(style.calls), before + 3)
        self.call("/api/genres/rules", "POST", {"tags": False})  # the sound alone: t96w is tagged Pop
        self.assertEqual(set(self.call("/api/genre?name=Trance")["ids"]), {"t140", "t96w"})
        self.assertTrue(any("differ from ONNX Runtime" in e["message"] for e in self.call("/api/status")["events"]))
        # Hearing a song again both ways, for a look.
        again = self.call("/api/v1/songs/styles/again?ids=t140")
        self.assertEqual(again["songs"]["t140"]["cpu"][0], ["Trance", 0.71])
        self.assertIsNone(again["songs"]["t140"]["gpu"])
        self.assertEqual(again["songs"]["t140"]["song"]["title"], "Control")
        self.assertEqual(again["songs"]["t140"]["from"][0][1], "t140")
        self.assertGreater(again["songs"]["t140"]["file"]["seconds"], 0)

    def test_the_style_model_can_be_changed_in_setup_and_every_song_is_heard_again(self):
        """0.39: Discogs-EffNet or MAEST, chosen on the page; the choice is kept, the songs'
        styles are doubted (still used) and heard again with the new model; one not in the image can't be chosen."""

        models = os.path.join(self.tmp, "models")
        made = []
        def factory(spec):
            made.append(spec.id)
            return FakeStyle(models, spec=spec)
        self.start(style=FakeStyle(models), style_factory=factory)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        listed = self.call("/api/style/models")
        self.assertEqual(listed["chosen"], "effnet")
        # 0.58: each with its benefit and risk; picked once songs are heard; how far it is, for the warnings.
        self.assertTrue(all(m["good"] and m["risk"] for m in listed["models"]))
        self.assertEqual((listed["picked"], listed["heard"], listed["old"], listed["switching"]), (True, 3, 0, None))
        self.assertEqual([m["id"] for m in listed["models"]], ["effnet", "maest"])
        self.assertEqual([m["available"] for m in listed["models"]], [False, False])  # no files in a test
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/style/model", "POST", {"model": "maest"})
        self.assertEqual(e.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/style/model", "POST", {"model": "nope"})
        self.assertEqual(e.exception.code, 400)
        # With MAEST in the image: the switch doubts every song's styles and hears them again.
        for name in ("discogs-maest-30s-pw-1.onnx", "discogs-maest-30s-pw-1.json"):
            with open(os.path.join(self.app.config.models_dir, name), "w") as f:
                f.write("{}")
        before = self.call("/api/status")["styles"]["done"]
        self.assertEqual(before, 3)
        r = self.call("/api/style/model", "POST", {"model": "maest"})
        self.assertEqual((r["doubted"], r["chosen"], made), (3, "maest", ["maest"]))
        self.call("/api/genres/rules", "POST", {"tags": False})  # the sound alone: t96w is tagged Pop
        self.assertEqual(set(self.call("/api/genre?name=Trance")["ids"]), {"t140", "t96w"})  # still there meanwhile
        # The switch is shown while it runs (0.40.1): marking, then hearing, then gone when every song is heard.
        end = time.time() + 90  # done in a second or two alone; with every test file at once and coverage, far longer
        seen = set()
        while time.time() < end:
            styles = self.call("/api/status")["styles"]
            if styles.get("switch"):
                seen.add(styles["switch"]["phase"])
                self.assertEqual(styles["switch"]["model_name"], "MAEST (2023)")
            elif styles.get("done", 0) >= 3 and "hearing" in seen:
                break
            time.sleep(0.1)
        self.assertIn("hearing", seen)
        self.assertIsNone(self.call("/api/status")["styles"]["switch"])
        self.assertEqual(self.call("/api/status")["styles"]["done"], 3)
        self.assertEqual(self.call("/api/status")["styles"]["model"], "maest")
        self.assertEqual(self.app.store.setting("style_model"), "maest")
        # The same model again changes nothing.
        self.assertEqual(self.call("/api/style/model", "POST", {"model": "maest"})["doubted"], 0)

    def test_the_genre_model_is_chosen_at_setup(self):
        """0.58: a new install asks for the genre model before its first analysis; choosing the one in use keeps the
        choice and hears nothing again."""
        self.start()
        first = self.call("/api/style/models")
        self.assertEqual((first["picked"], first["heard"], first["old"]), (False, 0, 0))
        chosen = first["chosen"]
        if chosen:
            r = self.call("/api/style/model", "POST", {"model": chosen})
            self.assertEqual((r["doubted"], r["picked"]), (0, True))
            self.assertEqual(self.app.store.setting("style_model"), chosen)

    def test_without_the_style_model_the_app_falls_back_to_tags(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        radio = self.call("/api/genre?name=Trance")
        self.assertEqual(radio["ids"], [])
        self.assertIn("no style model", radio["why"])
        self.assertFalse(self.call("/api/status")["styles"]["available"])

    def test_the_debug_report_says_where_everything_is_without_secrets(self):
        self.start(password="pagepass")
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        r, body = self.call("/api/debug", raw=True)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        report = json.loads(body)
        self.assertEqual(report["versions"]["siansa_beats"], __version__)
        self.assertEqual([(s["id"], s["signed_in"]) for s in report["setup"]["servers"]], [("main", True)])
        self.assertEqual(report["setup"]["secrets_left_in_container"], ["NAVIDROME_PASSWORD", "BEATS_PASSWORD", "AUDIOMUSE_URL", "AUDIOMUSE_TOKEN"])
        self.assertEqual(report["setup"]["page_password"], "set")
        self.assertNotIn("audiomuse_token", report["setup"])
        self.assertNotIn(f'"{TOKEN}"', body.decode())
        self.assertIn("beats-model", report["threads"])
        self.assertEqual(report["status"]["counts"]["failed"], 1)
        self.assertNotIn("pagepass", body.decode())
        self.assertNotRegex(body.decode(), r"[?&]t=[0-9a-f]{6}")

    def test_the_audio_is_passed_through_with_seeking(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        r, data = self.call("/api/audio/t122", raw=True)
        self.assertEqual((r.status, data), (200, b"t122"))
        r, data = self.call("/api/audio/t122", headers={"Range": "bytes=2-"}, raw=True)
        self.assertEqual((r.status, data, r.headers["Content-Range"]), (206, b"22", "bytes 2-3/4"))
        stream = [q for p, q in self.fake.requests if p == "/rest/stream" and q.get("format") == "mp3"]
        self.assertTrue(stream and stream[0]["maxBitRate"] == "320")
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/audio/unknown")
        self.assertEqual(e.exception.code, 404)

    def test_an_unknown_library_lists_the_ones_there_are(self):
        self.start()
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/libraries", "POST", {"ids": ["9"]})
        self.assertEqual(e.exception.code, 400)
        self.assertIn("1 Music, 2 Compilations", json.loads(e.exception.read())["error"])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/libraries", "POST", {})
        self.assertEqual(e.exception.code, 400)
        self.assertEqual(self.call("/api/status")["counts"]["songs"], 0)

    def test_pause_and_carry_on(self):
        self.start()
        self.assertEqual(self.call("/api/pause", "POST"), {"paused": True})
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        time.sleep(0.5)
        self.assertEqual(self.tracker.calls, 0)
        self.assertEqual(self.call("/api/resume", "POST"), {"paused": False})
        self.wait_done()
        self.assertEqual(self.tracker.calls, 3)

    def test_a_password_guards_everything_but_health(self):
        self.start(password="s3cret")
        self.assertEqual(self.call("/api/health", password="")["status"], "ok")
        for path in ("/api/status", "/api/songs", "/api/audio/t140", "/api/export.csv"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call(path, password="")
            self.assertEqual(e.exception.code, 401, path)
            self.assertIsNone(e.exception.headers["WWW-Authenticate"])  # no browser's own password box (0.43)
        with self.assertRaises(urllib.error.HTTPError):
            self.call("/api/status", password="wrong")
        self.assertIn("counts", self.call("/api/status"))
        _, page = self.call("/", raw=True)
        self.assertIn(b"<title>Siansa Beats</title>", page)

    def test_the_status_is_quick_while_the_counts_are_slow(self):
        """0.101.1, a real log, 13 Dec 2026 (47,562 songs, a 2.5 GB database): GET /api/status 1.2 s at every ask,
        "settle 0.2 s, the rest 1.0 s". The counts over all songs held the database's readers, and the status's own
        small reads waited their turn behind them."""
        import threading

        self.start(password="s3cret")
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        store, app = self.app.store, self.app
        rows = store._rows

        def slow_rows(sql, args=()):  # a count worked out behind the answer holds its reader for half a second
            if threading.current_thread().name != "beats-kept":
                return rows(sql, args)
            reader = store._readers.get()
            try:
                time.sleep(0.5)
                return [dict(r) for r in reader.execute(sql, args).fetchall()]
            finally:
                store._readers.put(reader)

        app.STATUS_SETTLE = 0.2  # as it runs (the tests wait longer)
        self.addCleanup(lambda: setattr(type(app), "STATUS_SETTLE", type(app).STATUS_SETTLE))
        self.call("/api/status")
        store._rows = slow_rows
        took = []
        for n in range(6):
            store.set_setting("something", n)  # anything written: every count is due again
            started = time.monotonic()
            self.assertIn("counts", self.call("/api/status"))
            took.append(time.monotonic() - started)
            time.sleep(0.3)
        # The first asks may wait the 0.2 s for counts not yet known to be slow; after that there's no wait at all.
        self.assertLess(max(took), 0.6, took)
        self.assertLess(max(took[3:]), 0.15, took)
        # A wrong password (one every six seconds from a plugin) is checked outside the lock every
        # kept answer is found by.
        check, held = app.vault.check_password, []

        def checked(given, kept):
            held.append(not app._kept_lock.acquire(blocking=False) or app._kept_lock.release())
            return check(given, kept)

        app.vault.check_password = checked
        with self.assertRaises(urllib.error.HTTPError):
            self.call("/api/status", password="wrong")
        self.assertEqual(held, [None])  # the lock was free

    def test_the_artist_list_is_kept_ready_and_follows_the_songs(self):
        """0.101.2: GET /api/browse?kind=artists took 2.2 s at each opening."""
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        store = self.app.store
        for kind in ("artists", "albums"):
            for ask in ("", "&letter=E", "&letter=%23", "&look=1", "&limit=1&offset=1"):
                query = dict(urllib.parse.parse_qsl(ask.lstrip("&")))
                want = store.browse(kind, query.get("letter"), None, query.get("look") == "1", None, None,
                                    int(query.get("limit", 25)), int(query.get("offset", 0)))
                self.assertEqual(self.call(f"/api/browse?kind={kind}{ask}"), want, (kind, ask))
        # Asked again, the songs aren't read again.
        read = []
        whole = store.browse_all
        store.browse_all = lambda kind, server=None: read.append(kind) or whole(kind, server)
        first = self.call("/api/browse?kind=artists")
        self.assertEqual(self.call("/api/browse?kind=artists&letter=E")["letters"], first["letters"])
        self.assertEqual(read, [])
        # A search, or one artist's albums, is read from the database as before.
        self.assertEqual(self.call("/api/browse?kind=artists&find=ecs"), store.browse("artists", find="ecs"))
        self.assertEqual(self.call("/api/browse?kind=albums&artist=Ecsape"), store.browse("albums", artist="Ecsape"))
        self.assertEqual(read, [])
        # A change to the songs shows at the next look, while the list is quick to read (here it is).
        with store._write():
            store.db.execute("UPDATE songs SET artist='Zeta Nine' WHERE id='t140'")
        self.assertIn("Zeta Nine", [r["name"] for r in self.call("/api/browse?kind=artists")["rows"]])
        self.assertEqual(read, ["artists"])
        # On a big library the list takes seconds to read, and anything written anywhere marks it as changed (on a real
        # one, something is every five seconds). So a slow list isn't waited for: the look has the last list at
        # once, and a later look, once it's read, the new one (Gitar's review of #253: said plainly, and tested).
        from beats.server import Kept

        def slowly(kind, server=None):
            read.append(kind)
            time.sleep(Kept.WAIT + 0.3)
            return whole(kind, server)

        store.browse_all = slowly
        names = lambda: [r["name"] for r in self.call("/api/browse?kind=artists")["rows"]]  # noqa: E731
        with store._write():
            store.db.execute("UPDATE songs SET artist='Yotta Eight' WHERE id='t140'")
        self.assertNotIn("Yotta Eight", names())  # not yet known to be slow: waited for, half a second, in vain
        kept = self.app.kept("browse-artists", self.app.servers.default_id, None, 300, None)
        end = time.monotonic() + 5
        while kept.took < Kept.WAIT and time.monotonic() < end:  # read behind the answer
            time.sleep(0.02)
        self.assertGreater(kept.took, Kept.WAIT)
        self.assertIn("Yotta Eight", names())
        kept.at -= Kept.SPARED  # past the rest a slow one is given
        with store._write():
            store.db.execute("UPDATE songs SET artist='Xenon Seven' WHERE id='t140'")
        started = time.monotonic()
        self.assertNotIn("Xenon Seven", names())  # the last list, at once
        self.assertLess(time.monotonic() - started, 0.3)
        end = time.monotonic() + 5
        while "Xenon Seven" not in names() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertIn("Xenon Seven", names())  # a later look has it

    def test_the_library_list_and_the_vocals_box_dont_count_at_every_ask(self):
        """0.101.3, a real log, 13 Dec 2026 (47,562 songs): GET /api/libraries 0.5 s at each ask, twice as the
        page opens; GET /api/vocals 0.3 to 0.4 s, four times in three seconds. Each counted over every song anew."""
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        from beats.vocals import VERSION as vocals_version

        store, app = self.app.store, self.app
        was = self.call("/api/libraries")
        self.assertEqual(was, app.worker.libraries())  # the same answer as counting now
        vocals = self.call("/api/vocals")
        self.assertEqual({k: vocals[k] for k in ("separated", "none", "failed", "waiting")}, store.vocal_counts(vocals_version))
        counted = []
        folders, sung = store.folder_counts, store.vocal_counts
        store.folder_counts = lambda *a, **k: counted.append("libraries") or folders(*a, **k)
        store.vocal_counts = lambda *a, **k: counted.append("vocals") or sung(*a, **k)
        for _ in range(4):
            self.assertEqual(self.call("/api/libraries"), was)
            self.assertEqual(self.call("/api/vocals")["waiting"], vocals["waiting"])
        self.assertEqual(counted, [])
        # Which libraries are chosen, and what each is left out of, is read at each ask: a change shows at once.
        self.call("/api/libraries", "POST", {"ids": ["1"], "skips": {"1": ["vocals"]}})
        now = self.call("/api/libraries")
        self.assertEqual([f["skip"] for f in now if f["id"] == "1"], [["vocals"]])
        # And the counts follow the songs: written to, they're counted again.
        self.assertIn("libraries", counted)
        self.assertEqual(now, app.worker.libraries())
        self.assertEqual(self.call("/api/vocals")["waiting"], store.vocal_counts(vocals_version)["waiting"])
        # After a change to the vocals' settings the answer is counted then and there, as before.
        counted.clear()
        self.call("/api/vocals", "POST", {"only_sung": False})
        self.assertIn("vocals", counted)

    def test_a_browser_signs_in_on_a_page_of_its_own(self):
        """0.43: with a password set, opening the page gives the sign-in page; the right password
        gives a session in a cookie scripts can't read; signing out, a changed password and the reset from Docker end
        it; a few wrong tries and the address must wait."""
        from beats import reset
        from beats import server as server_module

        self.start(password="correct horse")
        r, page = self.call("/", password="", raw=True)
        self.assertEqual(r.status, 200)
        self.assertIn(b"Sign in", page)
        self.assertNotIn(b"api/status", page)  # nothing of the page itself
        self.assertNotIn(b"correct horse", page)

        def signin(password):
            request = urllib.request.Request(self.base + "/api/signin", method="POST",
                                             data=json.dumps({"password": password}).encode())
            return urllib.request.urlopen(request, timeout=10)

        with self.assertRaises(urllib.error.HTTPError) as e:
            signin("wrong")
        self.assertEqual((e.exception.code, e.exception.headers["Set-Cookie"]), (401, None))
        cookie = signin("correct horse").headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        token = cookie.split(";")[0]
        self.assertTrue(token.startswith(server_module.SESSION_COOKIE + "="))
        self.assertIn("counts", self.call("/api/status", password="", headers={"Cookie": token}))
        self.assertIn(b"<title>Siansa Beats</title>", self.call("/", password="", headers={"Cookie": token}, raw=True)[1])
        self.assertNotIn(token.split("=", 1)[1], json.dumps(self.app.store.setting("sessions")))  # only its hash is kept
        # Signing out ends it, and the browser forgets the cookie.
        out, _ = self.call("/api/signout", "POST", {}, password="", headers={"Cookie": token}, raw=True)
        self.assertIn("Max-Age=0", out.headers["Set-Cookie"])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/status", password="", headers={"Cookie": token})
        self.assertEqual(e.exception.code, 401)
        # A changed password signs every other browser out; the one that changed it gets a new session.
        other = signin("correct horse").headers["Set-Cookie"].split(";")[0]
        mine = signin("correct horse").headers["Set-Cookie"].split(";")[0]
        changed, _ = self.call("/api/access/password", "POST", {"password": "a newer password"}, password="",
                               headers={"Cookie": mine}, raw=True)
        fresh = changed.headers["Set-Cookie"].split(";")[0]
        self.assertIn("counts", self.call("/api/status", password="", headers={"Cookie": fresh}))
        for old in (other, mine):
            with self.assertRaises(urllib.error.HTTPError):
                self.call("/api/status", password="", headers={"Cookie": old})
        # The reset from Docker: the password and every session go; the page is open.
        reset.reset(os.path.join(self.tmp, "data"))
        self.assertIsNone(self.app.store.setting("sessions"))
        self.assertIn("counts", self.call("/api/status", password=""))
        # Wrong tries: after a few, that address waits.
        self.call("/api/access/password", "POST", {"password": "third password"}, password="")
        codes = []
        for _ in range(server_module.SIGN_IN_TRIES + 1):
            with self.assertRaises(urllib.error.HTTPError) as e:
                signin("nope")
            codes.append(e.exception.code)
        self.assertEqual(codes, [401] * server_module.SIGN_IN_TRIES + [429])
        with self.assertRaises(urllib.error.HTTPError) as e:
            signin("third password")  # even the right one waits now
        self.assertEqual(e.exception.code, 429)
        # The same limit for a password said in a request itself (Basic, or a Bearer that isn't the key).
        for headers in ({"Authorization": "Bearer nope"}, {"Authorization": "Basic " + base64.b64encode(b"siansa:nope").decode()}):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call("/api/status", password="", headers=headers)
            self.assertEqual(e.exception.code, 429, headers)

    def test_chosen_libraries(self):
        for song in self.fake.songs:
            song["library"] = "2" if song["id"] == "t96w" else "1"  # the waltz is on a compilation
        self.start()
        self.assertEqual([(l["name"], l["on"]) for l in self.call("/api/libraries")],
                         [("Music", False), ("Compilations", False)])
        self.assertEqual(self.call("/api/libraries", "POST", {"ids": ["1"]}), {"songs": 3, "queued": 3})
        counts = self.wait_done()
        self.assertEqual((counts["songs"], counts["done"], counts["failed"]), (3, 2, 1))
        self.assertNotIn("t96w", [s["id"] for s in self.call("/api/songs")])
        status = self.call("/api/status")
        self.assertEqual(status["libraries"]["chosen"], ["1"])
        self.assertIsNotNone(status["libraries"]["read_at"])
        libraries = {l["name"]: l for l in self.call("/api/libraries")}
        self.assertEqual((libraries["Music"]["on"], libraries["Music"]["songs"], libraries["Music"]["done"]), (True, 3, 2))
        self.assertFalse(libraries["Compilations"]["on"])

        self.assertEqual(self.call("/api/libraries", "POST", {"ids": ["1", "2"]}), {"songs": 4, "queued": 1})
        self.wait_done()
        self.assertEqual([s["id"] for s in self.call("/api/songs?find=waltz")], ["t96w"])
        self.assertEqual([s["id"] for s in self.call("/api/songs?show=failed")], ["bad"])
        failed = self.call("/api/failed/export")["failed"]
        self.assertEqual([f["id"] for f in failed], ["bad"])
        self.assertTrue(failed[0]["error"])
        self.assertEqual(failed[0]["library"], "1")
        self.assertIn("error", self.call("/api/export.csv?show=failed", raw=True)[1].decode().splitlines()[0].split(","))
        self.assertEqual(sorted(s["id"] for s in self.call("/api/songs?show=done")), ["t122", "t140", "t96w"])
        self.assertEqual(len(self.call("/api/songs?limit=2")), 2)
        self.assertEqual(len(self.call("/api/songs")), 4)
        self.assertEqual(len(self.call("/api/export.json")["songs"]), 3)
        self.assertEqual([s["id"] for s in self.call("/api/export.json?find=waltz")["songs"]], ["t96w"])
        _, csv_body = self.call("/api/export.csv?find=waltz", raw=True)
        self.assertEqual(len(csv_body.decode().strip().splitlines()), 2)
        self.assertEqual(self.call("/api/grids?ids=t122")["grids"][0]["track_id"], "t122")  # the app finds them all
        self.assertEqual(self.call("/api/libraries/read", "POST"), {"songs": 4, "queued": 0})

    def test_the_songs_of_a_library_left_out_can_be_removed(self):
        for song in self.fake.songs:
            song["library"] = "2" if song["id"] in ("t96w", "t122") else "1"  # 2: long DJ mixes, say
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1", "2"]})
        self.wait_done()
        self.call("/api/songs/t122/marks", "POST", {"seconds": 12.0})
        with self.assertRaises(urllib.error.HTTPError) as e:  # still being analysed
            self.call("/api/libraries/2/songs", "DELETE")
        self.assertEqual(e.exception.code, 409)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.assertEqual(self.call("/api/libraries/2/songs", "DELETE"), {"removed": 2})
        self.assertEqual(sorted(s["id"] for s in self.call("/api/songs")), ["bad", "t140"])
        self.assertEqual(self.call("/api/grids?ids=t122")["missing"], ["t122"])
        libraries = {l["id"]: l for l in self.call("/api/libraries")}
        self.assertEqual((libraries["2"]["songs"], libraries["1"]["songs"]), (0, 2))
        self.assertEqual(self.app.store.marks("t122"), [])

    def test_the_libraries_of_0_9_0s_whole_library(self):
        self.start()
        self.app.store.set_setting("library", True)
        self.assertEqual(self.app.worker.chosen(), ["1", "2"])
        self.assertEqual(self.call("/api/status")["libraries"]["chosen"], ["1", "2"])

    def test_the_library_album_by_album_when_search_finds_nothing(self):
        self.fake.search_all = False
        nd = Subsonic(self.fake.url, USER, PASSWORD)
        self.assertEqual(sorted(s["id"] for s in nd.all_songs()), ["bad", "t122", "t140", "t96w"])
        self.fake.songs[0]["library"] = "2"
        self.assertEqual([s["id"] for s in nd.all_songs("2")], ["t140"])
        self.fake.search_all = True
        self.assertEqual(len(nd.all_songs(page=3)), 4)  # paged
        self.assertEqual(len(nd.all_songs("1", page=2)), 3)

    def test_leaving_a_library_out_empties_its_queue(self):
        for song in self.fake.songs:
            song["library"] = "2" if song["id"] in ("t96w", "t122") else "1"
        self.start()
        self.call("/api/pause", "POST")
        self.call("/api/libraries", "POST", {"ids": ["1", "2"]})
        self.assertEqual(self.call("/api/status")["counts"]["queued"], 4)
        self.assertEqual(self.call("/api/libraries", "POST", {"ids": ["1"]}), {"songs": 2, "queued": 0})
        self.assertEqual(self.call("/api/status")["counts"]["queued"], 2)
        self.assertEqual(self.call("/api/libraries", "POST", {"ids": []}), {"songs": 0, "queued": 0})
        self.assertEqual(self.call("/api/status")["counts"].get("queued", 0), 0)

    def test_the_next_song_is_downloaded_while_the_model_works(self):
        self.start()
        self.tracker.delay = 0.4
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        end, seen = time.time() + 10, False
        while time.time() < end and not seen:
            status = self.call("/api/status")
            seen = bool(status["current"] and status["next"])
            time.sleep(0.05)
        self.assertTrue(seen, "never a song in the model and the next one being prepared at once")
        self.wait_done()

    def test_bad_blends_from_the_app(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.assertEqual(self.call("/api/status")["bad_blends"], 0)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/bad-blends", "POST", {"from_id": "t140"})
        self.assertEqual(e.exception.code, 400)
        made = self.call("/api/bad-blends", "POST", {"from_id": "t140", "to_id": "t122", "technique": "bass swap",
                                                    "details": {"bars": 16, "from_rhythm": 0.56}})
        self.call("/api/bad-blends", "POST", {"from_id": "gone", "to_id": "t140", "details": "not a dict"})
        rows = self.call("/api/bad-blends")
        self.assertEqual(len(rows), 2)
        first = rows[1]
        self.assertEqual((first["id"], first["technique"], first["details"]["bars"]), (made["id"], "bass swap", 16))
        self.assertTrue(first["from_title"])
        self.assertIsNone(rows[0]["from_title"])  # a song that isn't here
        self.assertEqual(rows[0]["details"], {})
        self.assertEqual(self.call("/api/status")["bad_blends"], 2)
        self.assertTrue(any("Bad blend marked" in e["message"] for e in self.call("/api/status")["events"]))
        export = self.call("/api/bad-blends/export")
        marked = next(b for b in export["bad_blends"] if b["id"] == made["id"])
        self.assertEqual((marked["from"]["id"], marked["to"]["id"]), ("t140", "t122"))
        self.assertTrue(marked["from"]["beats"])
        self.assertIsNone(next(b for b in export["bad_blends"] if b["from_id"] == "gone")["from"])
        # Both songs analysed again from the list (0.48.0): one that isn't here is left out.
        self.wait_done()
        self.assertEqual(self.call(f"/api/bad-blends/{made['id']}/analyse", "POST"), {"queued": 2, "songs": ["t140", "t122"]})
        self.assertEqual(self.call(f"/api/bad-blends/{rows[0]['id']}/analyse", "POST")["songs"], ["t140"])
        self.assertTrue(any("analysed again" in e["message"] for e in self.call("/api/status")["events"]))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/bad-blends/9999/analyse", "POST")
        self.assertEqual(e.exception.code, 404)
        self.wait_done()
        self.assertEqual(self.call(f"/api/bad-blends/{made['id']}", "DELETE"), {"removed": True})
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call(f"/api/bad-blends/{made['id']}", "DELETE")
        self.assertEqual(e.exception.code, 404)
        grids = self.call("/api/grids?ids=t140")["grids"][0]
        for key in ("intro_lock_ms", "outro_lock_ms", "mix_track", "intro_bass_bars", "drops_ms", "intro_energy"):
            self.assertIn(key, grids)

    def test_unknown_routes_and_songs(self):
        self.start()
        for path in ("/api/nothing", "/api/songs/none", "/api/beats/none"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call(path)
            self.assertEqual(e.exception.code, 404, path)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/songs/none/analyse", "POST")
        self.assertEqual(e.exception.code, 404)



class KeptTest(unittest.TestCase):
    """Answers kept ready: fresh when the data changed and the database is quiet, the last one at once when it's busy."""

    def test_a_change_is_seen_when_the_database_answers_in_time(self):
        from beats.server import Kept

        state = {"changes": 0, "value": 1}
        kept = Kept(lambda: state["value"], seconds=300, changes=lambda: state["changes"])
        self.assertEqual(kept.get(), 1)
        state["value"] = 2
        self.assertEqual(kept.get(), 1)  # nothing changed: the kept one, without asking
        state["changes"] += 1
        self.assertEqual(kept.get(), 2)

    def test_a_hurried_ask_doesnt_wait_at_all(self):
        """The Overview's status asks many kept answers in a row: hurried, a stale one comes back at once (28 Nov:
        the page took ~3.5 s), and the fresh one is there for the next ask."""
        import threading

        from beats.server import Kept

        gate = threading.Event()
        state = {"changes": 0, "calls": 0}

        def work():
            state["calls"] += 1
            if state["calls"] > 1:
                gate.wait(5)
            return state["calls"]

        kept = Kept(work, seconds=300, changes=lambda: state["changes"])
        self.assertEqual(kept.get(), 1)
        state["changes"] += 1
        started = time.monotonic()
        with Kept.hurried():
            self.assertEqual(kept.get(), 1)
        self.assertLess(time.monotonic() - started, 0.1)
        gate.set()
        end = time.monotonic() + 5
        while kept.value != 2 and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(kept.get(), 2)
        # Outside it, an ask waits as before.
        self.assertFalse(getattr(Kept._hurry, "on", False))

    def test_answers_worked_out_again_together_wait_once(self):
        """Several stale answers hurried and settled: fresh when the database answers in time, and the wait is one
        WAIT for them all, not one each."""
        import threading

        from beats.server import Kept

        gate = threading.Event()
        state = {"changes": 0}
        quick = [Kept(lambda i=i: (i, state["changes"]), seconds=300, changes=lambda: state["changes"]) for i in range(3)]
        slow = [Kept(lambda: (gate.wait(5), state["changes"])[1], seconds=300, changes=lambda: state["changes"]) for _ in range(4)]
        gate.set()
        for k in quick + slow:
            k.get()
        gate.clear()
        state["changes"] += 1
        started = time.monotonic()
        with Kept.hurried() as refreshing:
            for k in quick + slow:
                k.get()
            Kept.settle(refreshing)
            values = [k.get() for k in quick + slow]
        self.assertLess(time.monotonic() - started, Kept.WAIT + 0.4)
        self.assertEqual([v[1] for v in values[:3]], [1, 1, 1])  # the quick ones fresh
        self.assertEqual(values[3:], [0, 0, 0, 0])  # the busy ones the last answer
        gate.set()

    def test_a_slow_answer_isnt_worked_out_again_at_every_change(self):
        """0.101.1: on 47,562 songs the counts take a second or so, anything written
        set all of them off again at each ask of the status, and the database's readers were never free."""
        from beats.server import Kept

        state = {"changes": 0, "calls": 0, "takes": 0.0}

        def work():
            state["calls"] += 1
            time.sleep(state["takes"])
            return state["calls"]

        # A quick one: worked out again at every change, as before.
        kept = Kept(work, seconds=300, changes=lambda: state["changes"])
        for n in range(1, 4):
            self.assertEqual(kept.get(), n)
            state["changes"] += 1
        # A slow one: its last answer for a while after a change, however often it's asked for.
        state.update(calls=0, takes=Kept.SLOW + 0.05)
        kept = Kept(work, seconds=300, changes=lambda: state["changes"])
        self.assertEqual(kept.get(), 1)
        self.assertGreaterEqual(kept.took, Kept.SLOW)
        started = time.monotonic()
        for _ in range(20):
            state["changes"] += 1
            self.assertEqual(kept.get(), 1)
        self.assertLess(time.monotonic() - started, 0.1)  # handed out at once
        self.assertEqual(state["calls"], 1)
        # Once it's old enough it's worked out again, behind the answer.
        kept.at -= Kept.SPARED
        kept.get()
        end = time.monotonic() + 5
        while kept.value != 2 and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(kept.value, 2)
        # The status doesn't wait for one that took longer than its wait the last time.
        state["changes"] += 1
        kept.at -= Kept.SPARED
        started = time.monotonic()
        with Kept.hurried() as refreshing:
            kept.get()
            self.assertEqual(refreshing, [kept])
            Kept.settle(refreshing, wait=0.1)
        self.assertLess(time.monotonic() - started, 0.08)
        kept._done.wait(5)

    def test_an_answer_that_cant_be_there_in_time_isnt_waited_for(self):
        """0.101.2: Genres took 1.5 s to open: half a second's wait each for answers
        that take 0.8 s and 3.5 s to work out, whose data hadn't changed (they had only got old)."""
        from beats.server import Kept

        state = {"changes": 0, "calls": 0, "takes": 0.0}

        def work():
            state["calls"] += 1
            time.sleep(state["takes"])
            return state["calls"]

        def settled(kept, value):
            end = time.monotonic() + 5
            while kept.value != value and time.monotonic() < end:
                time.sleep(0.01)
            self.assertEqual(kept.value, value)

        # Only old, nothing changed: the last answer at once, a new one behind it.
        state["takes"] = 0.3
        kept = Kept(work, seconds=0.05, changes=lambda: state["changes"])
        self.assertEqual(kept.get(), 1)
        time.sleep(0.1)
        started = time.monotonic()
        self.assertEqual(kept.get(), 1)
        self.assertLess(time.monotonic() - started, 0.2)  # it took 0.3 s to wait for it
        settled(kept, 2)
        # Changed, and it takes longer than the wait: the same.
        state.update(calls=0, takes=Kept.WAIT + 0.2)
        kept = Kept(work, seconds=300, changes=lambda: state["changes"])
        kept.get()
        state["changes"] += 1
        kept.at -= Kept.SPARED
        started = time.monotonic()
        self.assertEqual(kept.get(), 1)
        self.assertLess(time.monotonic() - started, 0.3)  # the wait was Kept.WAIT, half a second
        settled(kept, 2)
        # Changed, and quick: waited for, so the answer is the new one (as before).
        state.update(calls=0, takes=0.02)
        kept = Kept(work, seconds=300, changes=lambda: state["changes"])
        kept.get()
        state["changes"] += 1
        self.assertEqual(kept.get(), 2)

    def test_no_more_than_two_are_worked_out_at_once(self):
        """The store has four readers: two stay free for the quick reads every request makes (0.101.1)."""
        import threading

        from beats.server import Kept

        gate, lock, state = threading.Event(), threading.Lock(), {"changes": 0, "now": 0, "most": 0, "first": True}

        def work():
            if state["first"]:
                return 0
            with lock:
                state["now"] += 1
                state["most"] = max(state["most"], state["now"])
            gate.wait(5)
            with lock:
                state["now"] -= 1
            return 1

        many = [Kept(work, seconds=300, changes=lambda: state["changes"]) for _ in range(6)]
        for k in many:
            k.get()
        state["first"] = False
        state["changes"] += 1
        with Kept.hurried():
            for k in many:
                k.get()
        time.sleep(0.2)
        self.assertEqual(state["most"], 2)
        gate.set()
        for k in many:
            k._done.wait(5)
        self.assertEqual([k.value for k in many], [1] * 6)
        self.assertEqual(state["most"], 2)

    def test_a_busy_database_doesnt_hold_the_answer_up(self):
        import threading

        from beats.server import Kept

        gate = threading.Event()
        state = {"changes": 0, "calls": 0}

        def work():
            state["calls"] += 1
            if state["calls"] > 1:
                gate.wait(5)  # a database busy with analysis
            return state["calls"]

        kept = Kept(work, seconds=300, changes=lambda: state["changes"])
        self.assertEqual(kept.get(), 1)
        state["changes"] += 1
        started = time.monotonic()
        self.assertEqual(kept.get(), 1)  # the last one, after at most Kept.WAIT
        self.assertLess(time.monotonic() - started, Kept.WAIT + 0.4)
        gate.set()
        end = time.monotonic() + 5
        while kept.value != 2 and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(kept.value, 2)


if __name__ == "__main__":
    unittest.main()
