"""Grid fixes from the app's grid check (0.80): each end of a song gets one fix, never more."""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import api_v1, gridfix  # noqa: E402
from beats.store import Store  # noqa: E402

MODEL = "beat_this"


class GridFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(os.path.join(self.tmp, "beats.db"))
        self.app = SimpleNamespace(store=self.store, config=SimpleNamespace(model=MODEL))
        for song in ("music-people", "skyfall", "crush", "believer"):
            self.store.add_song({"id": song, "title": song.replace("-", " ").title(), "artist": "A", "album": "B",
                                 "duration": 300, "suffix": "flac", "tag_bpm": None})
            self.analysed(song)
        self.queued = []
        self.store.queue = lambda song_id, force=False: self.queued.append((song_id, force)) or True

    def tearDown(self):
        self.store.close() if hasattr(self.store, "close") else None
        shutil.rmtree(self.tmp, ignore_errors=True)

    def analysed(self, song, at=None):
        ends = {"intro_bpm": 125.7, "intro_beat_ms": 500.0, "intro_bar_ms": 500.0, "intro_phrase_ms": 15800.0,
                "intro_steady": 1.0, "outro_bpm": 125.7, "outro_beat_ms": 351_900.0, "outro_bar_ms": 351_900.0,
                "outro_steady": 0.99, "outro_lock_ms": 351_900.0}
        with self.store._write():
            self.store.db.execute("INSERT OR REPLACE INTO results (song_id, model, analysed_at, ends) VALUES (?,?,?,?)",
                                  (song, MODEL, at or time.time() - 3600, json.dumps(ends)))

    def report(self, song, partner, off, end="outro", kicks=68, beat_ms=None):
        r = {"id": song, "partner": partner, "end": end, "off_ms": off, "kicks": kicks}
        if beat_ms is not None:
            r["beat_ms"] = beat_ms
        answer, problem = gridfix.add_reports(self.app, {"reports": [r]})
        self.assertIsNone(problem)
        return answer

    def profile(self, song):
        return api_v1.profiles(self.app, [song])["profiles"][0]

    def test_a_fixed_song_is_named_by_the_id_it_was_reported_by(self):
        with self.store._write():
            self.store.db.execute("INSERT INTO links (item_id, server, song_id) VALUES (?,?,?)", ("nd-1", "main", "music-people"))
        self.report("nd-1", "skyfall", 33)
        self.assertEqual([("nd-1", "shifted")], [(f["id"], f["state"]) for f in self.report("nd-1", "crush", 29)["fixed"]])
        self.assertEqual(["music-people"], list(self.store.grid_fixes(["music-people"])))

    def test_one_blend_isnt_enough_two_that_agree_move_the_grid(self):
        # A real mix, 5 Dec: Music People's kicks 33 ms after its grid.
        self.assertEqual(self.report("music-people", "skyfall", 33)["fixed"], [])
        self.report("music-people", "skyfall", 31)  # the same partner again: still one blend's worth
        self.assertEqual(self.store.grid_fixes(["music-people"]), {})
        fixed = self.report("music-people", "crush", 29)["fixed"]
        self.assertEqual(fixed, [{"id": "music-people", "end": "outro", "state": "shifted", "shift_ms": 30.0}])
        profile = self.profile("music-people")
        self.assertEqual((profile["outro_beat_ms"], profile["outro_bar_ms"], profile["outro_lock_ms"]),
                         (351_930.0, 351_930.0, 351_930.0))
        self.assertEqual(profile["outro_grid_shift_ms"], 30.0)
        self.assertEqual(profile["intro_beat_ms"], 500.0)  # the other end stays as it was
        self.assertEqual(self.queued, [])

    def test_reports_that_disagree_analyse_it_again_once(self):
        self.report("skyfall", "music-people", 22)
        fixed = self.report("skyfall", "believer", -35)["fixed"]
        self.assertEqual(fixed[0]["state"], "redone")
        self.assertEqual(self.queued, [("skyfall", True)])
        # Reports before the new analysis is in say nothing about it.
        self.report("skyfall", "crush", 25)
        self.report("skyfall", "believer", 25)
        self.assertEqual(self.store.grid_fixes(["skyfall"])["skyfall"]["outro"]["state"], "redone")
        self.assertEqual(len(self.queued), 1)

    def test_still_off_after_its_fix_it_isnt_beat_matched_and_nothing_is_tried_again(self):
        self.report("crush", "music-people", -23)
        self.report("crush", "skyfall", -21)
        self.assertEqual(self.profile("crush")["outro_beat_ms"], 351_878.0)
        time.sleep(0.01)
        # Off again against the moved grid, in blends with two songs: given up on.
        self.report("crush", "skyfall", 24, beat_ms=351_878.0)
        fixed = self.report("crush", "believer", 26, beat_ms=351_878.0)["fixed"]
        self.assertEqual(fixed[0]["state"], "untrusted")
        profile = self.profile("crush")
        self.assertEqual((profile["outro_steady"], profile["outro_grid_trusted"]), (0.0, False))
        for partner in ("music-people", "skyfall", "believer"):
            self.assertEqual(self.report("crush", partner, 40, beat_ms=351_900.0)["fixed"], [])
        self.assertEqual(self.queued, [])

    def test_a_report_against_an_older_grid_is_left_out(self):
        self.report("crush", "music-people", -23)
        self.report("crush", "skyfall", -21)
        # The app still had the grid from before the move (it keeps profiles for hours).
        self.assertEqual(self.report("crush", "believer", -22, beat_ms=351_900.0)["kept"], 0)

    def test_only_an_end_heard_off_counts(self):
        for off, kicks in ((15, 68), (-19, 68), (40, 7)):
            self.assertEqual(self.report("believer", "crush", off, kicks=kicks)["kept"], 0)
        for body in ({}, {"reports": []}, {"reports": "x"}, {"reports": [{}] * 51}):
            self.assertIsNotNone(gridfix.add_reports(self.app, body)[1])
        answer, problem = gridfix.add_reports(self.app, {"reports": [{"id": "believer", "partner": "crush", "end": "middle",
                                                                      "off_ms": 40, "kicks": 20}]})
        self.assertEqual((answer["kept"], problem), (0, None))

    def test_a_song_removed_takes_its_reports_and_fixes(self):
        self.report("music-people", "skyfall", 33)
        self.report("music-people", "crush", 31)
        self.store.remove("music-people")
        self.assertEqual(self.store.grid_fixes(["music-people"]), {})
        self.assertEqual(self.store.grid_reports("music-people", "outro"), [])


if __name__ == "__main__":
    unittest.main()
