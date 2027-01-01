"""Songs whose analysis failed for a reason that passes are tried again (1.10); the others stay failed."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import fingerprint, loudness, vocals, worker  # noqa: E402
from beats.store import Store  # noqa: E402

OOM = "CUDA out of memory. Tried to allocate 1.20 GiB. GPU 0 has a total capacity of 5.79 GiB"
BROKEN = "ffmpeg couldn't read the song: Invalid data found when processing input"
TASKS = ("beats", "loudness", "sound", "styles", "vocals", "maps")


class PassesTest(unittest.TestCase):
    def test_what_passes_and_what_doesnt(self):
        for why in (OOM, "MemoryError", "[Errno 28] No space left on device", "database is locked", "stream: HTTP 503",
                    "stream: timed out", "stream: cut off after 1,000 of 2,000 bytes", "[Errno 12] Cannot allocate memory"):
            self.assertTrue(worker.passes(why), why)
        for why in (BROKEN, "No steady bars to mark the vocals on", "stream: HTTP 404", "The song is silent, or nothing of it could be read",
                    "the song has less than a second of audio", "too long to analyse (125 min)", "", None,
                    "Command '['ffmpeg']' timed out after 600 seconds"):
            self.assertFalse(worker.passes(why), why)


class TryAgainTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.store = Store(os.path.join(folder, "beats.db"))
        self.addCleanup(self.store.close)
        for song_id in ("passes", "broken", "fine"):
            self.store.add_song({"id": song_id, "title": song_id, "artist": "A", "album": "B", "duration": 60.0, "suffix": "flac",
                                 "tag_bpm": None, "genres": []}, folder="1")
            self.store.queue(song_id)

    def broke(self, song_id, why):
        self.store.set_state(song_id, "failed", why)
        self.store.save_measure(song_id, {}, loudness.VERSION, why)
        self.store.sound_failed(song_id, why)
        self.store.set_genres(song_id, "sound-failed", [why])
        self.store.save_vocals(song_id, "failed", None, vocals.VERSION, error=why)
        self.store.save_map(song_id, None, fingerprint.VERSION, why)

    def failed(self):
        return {task: sorted(song_id for song_id, _ in self.store.failures(task)) for task in TASKS}

    def again(self, now):
        return self.store.try_again(worker.passes, 3, 3600, now)

    def test_only_what_passes_is_asked_for_again_and_what_worked_stays(self):
        self.broke("passes", OOM)
        self.broke("broken", BROKEN)
        self.store.save_measure("fine", {"ref_lufs": -9.0}, loudness.VERSION)
        self.store.save_vocals("fine", "separated", {}, vocals.VERSION)
        self.assertEqual(self.again(1000.0), dict.fromkeys(TASKS, 1))
        self.assertEqual(self.failed(), dict.fromkeys(TASKS, ["broken"]))
        self.assertIn("passes", [r["song_id"] for r in self.store._rows("SELECT song_id FROM jobs WHERE state = 'queued'")])
        self.assertEqual(self.store.measure("fine")["ref_lufs"], -9.0)
        self.assertEqual(self.store.vocals(["fine"])["fine"]["how"], "separated")
        self.store.set_state("passes", "done")  # its beats worked this time: each other job finds it lacking again
        self.assertIn("passes", self.store.without_vocals(vocals.VERSION))
        self.assertIn("passes", self.store.songs_without_style())
        self.assertEqual(dict(self.store.missing(loudness.VERSION, fingerprint.VERSION, sound=True))["passes"], {"loudness", "map", "sound"})

    def test_a_song_left_out_of_an_analysis_keeps_its_reason_and_its_tries(self):
        self.broke("passes", OOM)
        with self.store._write():
            self.store.db.execute("INSERT OR REPLACE INTO links (server, item_id, song_id, folder) VALUES ('main', 'passes', 'passes', '1')")
            self.store.db.executemany("INSERT INTO library_skips (server, folder, task) VALUES ('main', '1', ?)", [("vocals",), ("maps",)])
        self.assertEqual(self.again(1000.0), dict.fromkeys(("beats", "loudness", "sound", "styles"), 1))
        self.assertEqual({t for t, songs in self.failed().items() if songs}, {"vocals", "maps"})
        with self.store._write():
            self.store.db.execute("DELETE FROM library_skips")
        self.assertEqual(self.again(1001.0), {"vocals": 1, "maps": 1})

    def test_three_times_an_hour_apart_and_then_no_more(self):
        self.broke("passes", OOM)
        tried = 0
        for minute in range(0, 24 * 60, 15):
            if self.again(minute * 60.0):
                tried += 1
                self.assertEqual(minute % 60, 0)
                self.broke("passes", OOM)
        self.assertEqual(tried, 3)
        self.assertEqual(self.failed(), dict.fromkeys(TASKS, ["passes"]))

    def test_a_song_thats_removed_takes_its_count_along(self):
        self.broke("passes", OOM)
        self.again(1000.0)
        self.store.remove("passes")
        self.assertEqual(self.store._rows("SELECT * FROM retries"), [])

    def test_the_debug_report_says_why_songs_failed(self):
        self.broke("passes", OOM)
        self.broke("broken", BROKEN)
        self.store.save_vocals("fine", "failed", None, vocals.VERSION, error=BROKEN)
        reasons = self.store.failure_reasons()
        self.assertEqual(reasons["vocals"], {BROKEN: 2, OOM: 1})
        self.assertEqual(set(reasons), set(TASKS))
        self.assertEqual(len(self.store.failure_reasons(1)["vocals"]), 1)

    def test_the_worker_looks_now_and_then_and_says_so(self):
        self.broke("passes", OOM)
        w = worker.Worker(self.store, None, None, lambda path: None, tempfile.gettempdir(), "final0")
        w._try_again()
        self.assertEqual(self.failed()["vocals"], [])
        self.assertIn("1 for their vocals", self.store.events(1)[0]["message"])
        self.assertTrue(w._wake.is_set(), "the queue has a song again")
        self.broke("passes", "MemoryError")
        w._try_again()
        self.assertEqual(self.failed()["vocals"], ["passes"], "not looked for again right away")


if __name__ == "__main__":
    unittest.main()
