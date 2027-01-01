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

    def test_everything_of_a_library_without_beats_is_the_rest_of_it(self):
        self.store.set_skips(MAIN, "1", ["beats", "sound"])
        self.assertEqual(self.ask(what="all", library="1")["songs"], 2)
        self.assertEqual(self.lacking(), {"loudness": ["a", "b"], "genres": ["a", "b"]})
        self.assertEqual(self.ask(what="all")["songs"], 4)  # beside a library that has its beats
        self.assertEqual(self.lacking()["beats"], ["bad", "c"])

    def test_a_song_whose_beats_failed_gets_the_rest_once_they_arent_wanted(self):
        for how in ("before", "after"):
            with self.subTest(how):
                self.setUp()
                if how == "before":
                    self.store.set_state("a", "failed", "no beats")
                self.store.set_skips(MAIN, "1", ["beats"])
                if how == "after":  # as a service from before 1.11 left it
                    self.store.set_state("a", "failed", "no beats")
                self.assertEqual(self.ask(what="all", library="1")["songs"], 2)
                self.assertEqual(self.lacking(), {what: ["a", "b"] for what in ("loudness", "genres", "sound")})

    def test_sound_taken_over_from_elsewhere_isnt_counted(self):
        self.store.set_skips(MAIN, "1", ["beats", "loudness", "styles", "vocals"])
        self.store.db.execute("UPDATE sound SET source = 'audiomuse' WHERE song_id = 'a'")
        self.assertEqual(self.ask(what="all", library="1")["songs"], 1)
        self.assertEqual(self.lacking(), {"sound": ["b"]})

    def test_one_part_of_a_song_whose_beats_failed(self):
        self.store.set_state("a", "failed", "no beats")
        for what in ("loudness", "genres", "sound", "vocals"):
            self.assertEqual(self.ask(what=what, library="1")["songs"], 1, "not done without its beats, so not counted")
        self.assertTrue(self.store.one_again("a", "loudness"))
        self.assertEqual(self.lacking()["beats"], ["a"])
        self.assertFalse(self.store.only_beats("a"), "the loudness comes with them")
        self.store.set_state("a", "failed", "no beats")
        self.store.set_skips(MAIN, "1", ["loudness"])
        self.assertFalse(self.store.one_again("a", "loudness"), "its library doesn't want it")

    def test_a_list_under_way_is_left_once_the_song_asked_for_is_in_the_next(self):
        kept, seen = self.store.measure_again, []

        def slow(among=None):
            seen.append(self.store.asks)
            return kept(among)
        self.store.measure_again = slow
        self.assertTrue(self.store.one_again("a", "loudness"))
        self.assertEqual((seen, self.store.asks), ([0], 1))

    def test_one_part_of_a_song_whose_beats_failed_is_that_part(self):
        self.store.set_state("a", "failed", "no beats")
        self.assertTrue(self.store.one_again("a", "vocals"))
        self.assertEqual(self.store.vocals(["a"])["a"]["version"], 0, "found again once its beats are there")
        self.store.set_state("b", "failed", "no beats")
        self.store.db.execute("UPDATE sound SET source = 'audiomuse' WHERE song_id = 'b'")
        self.assertFalse(self.store.one_again("b", "sound"), "taken over from elsewhere: it stays")
        self.assertEqual(self.lacking()["beats"], ["a"])

    def test_a_song_whose_beats_alone_are_being_worked_on_gets_the_rest_after(self):
        self.ask(what="beats", library="1")
        self.store.set_state("a", "analysing")
        self.assertTrue(self.store.one_again("a"))
        self.store.set_state("a", "done")
        self.assertEqual({k: v for k, v in self.lacking().items() if k != "beats"}, {"loudness": ["a"], "genres": ["a"], "sound": ["a"]})
        self.store.queue("a", force=True)
        self.store.set_state("a", "analysing")
        self.assertFalse(self.store.one_again("a"), "all of it is being done already")
        self.ask(what="beats", library="2")
        self.store.set_state("c", "analysing")
        self.store.set_skips(MAIN, "2", ["loudness", "styles", "sound"])
        self.assertFalse(self.store.one_again("c"), "its library wants no more than the beats")

    def test_one_part_of_a_song_that_never_had_it(self):
        for what, table in (("loudness", "measures"), ("genres", "genres"), ("sound", "sound"), ("vocals", "vocals")):
            self.store.db.execute(f"DELETE FROM {table} WHERE song_id = 'a'")
            self.assertTrue(self.store.one_again("a", what), what)
            self.assertIn("a", self.lacking()[what])
        self.store.set_skips(MAIN, "1", ["loudness"])
        self.assertFalse(self.store.one_again("a", "loudness"), "its library doesn't want it")

    def test_a_failure_from_before_a_song_was_asked_for_isnt_its(self):
        self.store.one_again("a", "loudness")
        self.store.measure_failed("a", loudness.VERSION, "gone", seen=2)
        self.assertEqual(self.lacking(), {"loudness": ["a"]})
        self.store.measure_failed("a", loudness.VERSION, "gone", seen=0)
        self.assertEqual(self.lacking(), {})

    def test_no_vocals_are_promised_for_a_song_that_gets_no_beats(self):
        self.store.set_state("a", "failed", "no beats")
        self.store.set_skips(MAIN, "1", ["beats"])
        self.assertFalse(self.store.one_again("a", "vocals"))
        self.assertEqual(self.store.vocals(["a"])["a"]["version"], V.VERSION)
        self.assertEqual(self.ask(what="vocals", library="1")["songs"], 1)
        self.assertEqual(self.lacking(), {"vocals": ["b"]})

    def test_nothing_is_promised_for_a_song_no_library_has_analysed(self):
        with self.store._write():
            for table in ("jobs", "measures", "sound", "vocals"):
                self.store.db.execute(f"DELETE FROM {table} WHERE song_id='a'")
        for what in ("loudness", "sound", "vocals"):
            self.assertFalse(self.store.one_again("a", what), what)

    def test_the_catch_ups_list_starts_with_a_song_asked_for(self):
        self.ask(what="loudness", library="1")
        self.ask(what="sound", library="1")
        self.assertTrue(self.store.one_again("c", "sound"))
        self.assertEqual(self.store.missing(loudness.VERSION, sound=True)[0], ("c", {"sound"}))
        self.assertEqual(self.store.missing(loudness.VERSION, sound=True, limit=1), [("c", {"sound"})])

    def test_songs_that_failed_are_counted_once_and_only_those_done_again(self):
        self.store.save_measure("a", {}, loudness.VERSION, "cut off")
        self.store.db.execute("UPDATE sound SET musicnn = NULL, error = 'cut off' WHERE song_id = 'a'")
        self.store.set_skips(MAIN, "2", ["beats", "loudness", "styles", "sound", "vocals"])  # what failed there isn't wanted
        self.assertEqual(self.ask(what="all", only_failed=True)["songs"], 1)
        self.assertEqual(self.lacking(), {"loudness": ["a"], "sound": ["a"]})

    def test_beats_alone_stay_alone_when_tried_again_by_themselves(self):
        self.ask(what="beats", library="1")
        for song in ("a", "b"):
            self.store.set_state(song, "failed", "out of memory")
        self.store.queue("b", force=True)  # asked for whole
        self.store.set_state("b", "failed", "out of memory")
        self.assertEqual(self.store.try_again(lambda why: why == "out of memory", 3, 0), {"beats": 2})
        self.assertEqual([self.store.only_beats(song) for song in ("a", "b")], [True, False])

    def test_a_song_asked_for_leaves_the_queue_first(self):
        self.ask(what="beats")
        self.store.ask_first("c")
        self.assertEqual(self.store.next_queued(), "c")
        self.assertEqual([self.store.claim_next(), self.store.claim_next()], ["c", "a"])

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
