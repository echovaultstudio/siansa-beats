"""1.11: one part of the analysis again, for every song, one library, the songs it failed for, or one song."""
import os
import shutil
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from beats import loudness, server  # noqa: E402
from beats import vocals as V  # noqa: E402
from beats.store import MAIN, Store  # noqa: E402


class Again(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.path = os.path.join(folder, "beats.db")
        self.store = Store(self.path)
        self.addCleanup(self.store.close)
        with self.store._write():
            for n, (song, library) in enumerate((("a", "1"), ("b", "1"), ("c", "2"), ("bad", "2"))):
                self.store.db.execute("INSERT INTO songs (id, title) VALUES (?, ?)", (song, song))
                self.store.db.execute("INSERT INTO links VALUES (?, ?, ?, ?)", (MAIN, "i-" + song, song, library))
                self.store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', ?)", (song, 100.0 - n))
        for song in ("a", "b", "c"):
            self.store.save_measure(song, {"ref_lufs": -9.0}, loudness.VERSION)
            self.store.set_genres(song, "sound", ["Techno"], [0.9])
            self.store.save_sound([{"song_id": song, "musicnn": b"\x00" * 8, "clap": None}], source="beats")
            self.store.save_vocals(song, "separated", {}, V.VERSION)
        self.store.save_measure("bad", {}, loudness.VERSION, "ffmpeg couldn't read it")
        self.store.set_genres("bad", "sound-failed", ["ffmpeg couldn't read it"])
        self.store.sound_failed("bad", "ffmpeg couldn't read it")
        self.store.save_vocals("bad", "failed", None, V.VERSION, error="ffmpeg couldn't read it")
        self.app = types.SimpleNamespace(store=self.store)

    def lacking(self):
        """What the loops would do now: ``{kind: songs}``."""
        queued = [r["song_id"] for r in self.store._rows("SELECT song_id FROM jobs WHERE state = 'queued'")]
        return {k: sorted(v) for k, v in {
            "beats": queued, "loudness": self.store.without_measure(loudness.VERSION), "genres": self.store.songs_without_style(),
            "sound": self.store.without_sound(), "vocals": self.store.without_vocals(V.VERSION)}.items() if v}

    def ask(self, **body):
        return server._again(self.app, body, MAIN)

    def test_each_part_of_one_library_and_nothing_else(self):
        self.assertEqual(self.lacking(), {})
        for what in ("loudness", "genres", "sound", "vocals"):
            with self.subTest(what):
                self.setUp()
                self.assertEqual(self.ask(what=what, library="1"), {"what": what, "songs": 2})
                self.assertEqual(self.lacking(), {what: ["a", "b"]})

    def test_only_what_failed(self):
        for what in ("loudness", "genres", "sound", "vocals"):
            with self.subTest(what):
                self.setUp()
                self.assertEqual(self.ask(what=what, only_failed=True)["songs"], 1)
                self.assertEqual(self.lacking(), {what: ["bad"]})
                self.assertEqual(self.ask(what=what, only_failed=True)["songs"], 0, "asked for already")

    def test_everything_that_failed_is_each_part_that_did(self):
        self.store.set_state("c", "failed", "gone")
        self.assertEqual(self.ask(what="all", only_failed=True), {"what": "all", "songs": 2})
        self.assertEqual(self.lacking(), {"beats": ["c"], "loudness": ["bad"], "genres": ["bad"], "sound": ["bad"], "vocals": ["bad"]})

    def test_what_failed_of_one_library(self):
        self.assertEqual(self.ask(what="vocals", only_failed=True, library="1")["songs"], 0)
        self.assertEqual(self.lacking(), {})

    def test_every_song(self):
        self.assertEqual(self.ask(what="loudness")["songs"], 4)
        self.assertEqual(self.lacking(), {"loudness": ["a", "b", "bad", "c"]})
        self.assertEqual(self.store.measure("a")["ref_lufs"], -9.0, "in use until it's measured again")

    def test_a_library_left_out_of_a_part_isnt_asked_for_it(self):
        self.store.set_skips(MAIN, "1", ["vocals"])
        self.assertEqual(self.ask(what="vocals", library="1")["songs"], 0)
        self.assertEqual(self.store.vocals(["a"])["a"]["version"], V.VERSION)

    def test_what_cant_be_asked_for(self):
        for body in ({}, {"what": "moods"}, {"what": "beats", "library": "9"}, {"what": "beats", "only_failed": "yes"}):
            with self.assertRaises(ValueError):
                self.ask(**body)
        self.assertEqual(self.lacking(), {})

    def test_beats_again_are_the_beats_alone(self):
        self.assertEqual(self.ask(what="beats", library="2")["songs"], 2)
        self.assertTrue(self.store.only_beats("c"))
        self.assertFalse(self.store.only_beats("a"))
        # Asked for whole while it waits: everything of it.
        self.assertTrue(self.store.queue("c", force=True))
        self.assertFalse(self.store.only_beats("c"))
        self.ask(what="all", library="1")
        self.assertFalse(self.store.only_beats("a"))
        self.store.close()
        self.store = Store(self.path)  # kept across a restart
        self.assertTrue(self.store.only_beats("bad"))

    def test_one_song_asked_for_goes_first(self):
        kinds = {"loudness": lambda: self.store.without_measure(loudness.VERSION, limit=1), "genres": lambda: self.store.songs_without_style(limit=1),
                 "sound": lambda: self.store.without_sound(limit=1), "vocals": lambda: self.store.without_vocals(V.VERSION, limit=1)}
        for what, first in kinds.items():
            with self.subTest(what):
                self.setUp()
                self.ask(what=what)
                self.assertNotEqual(first(), ["c"])
                self.store.ask_first("c")
                self.assertEqual(self.store.again(what, ["c"]), 1)
                self.assertEqual(first(), ["c"])


if __name__ == "__main__":
    unittest.main()
