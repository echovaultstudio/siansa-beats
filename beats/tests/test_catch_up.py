"""0.81: one catch-up job. What's kept of a song says what it still lacks (its loudness and ends, its map, its sound),
and the song is downloaded once for all of it. Before, each of the three had a loop that got the song for itself."""

import os
import sys
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
import unittest.mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import fingerprint as fp  # noqa: E402
from beats import loudness, worker  # noqa: E402
from beats.store import Store  # noqa: E402
from beats.worker import Worker  # noqa: E402


def a_map():
    return {"hop": 1.0, "window": 2.0, "count": 1, "codes": b"\x00", "energy": b"\x00", "percussive": b"\x00"}


class WhatASongLacks(unittest.TestCase):
    def store(self, songs=("both", "ends_only", "map_only", "sound_only", "whole", "queued")):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(os.path.join(folder, "beats.db"))
        with store._write():
            for n, song_id in enumerate(songs):
                store.db.execute("INSERT INTO songs (id, title) VALUES (?, ?)", (song_id, song_id))
                state = "queued" if song_id == "queued" else "done"
                store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, ?, ?)", (song_id, state, 100.0 - n))
        return store

    def heard(self, store, song_id):
        store.save_sound([{"song_id": song_id, "musicnn": b"\x00" * 8, "clap": None}], source="beats")

    def test_a_song_is_listed_once_with_everything_it_lacks(self):
        store = self.store()
        # As versions before left them. both: nothing but its beats. ends_only: measured by the old version, mapped,
        # heard. map_only: measured and heard. sound_only: measured and mapped. whole: all of it.
        for song_id in ("ends_only",):
            store.save_measure(song_id, {"ref_lufs": -9.0}, 1)
        for song_id in ("map_only", "sound_only", "whole"):
            store.save_measure(song_id, {"ref_lufs": -9.0}, loudness.VERSION)
        for song_id in ("ends_only", "sound_only", "whole"):
            store.save_map(song_id, a_map(), fp.VERSION)
        for song_id in ("ends_only", "map_only", "whole"):
            self.heard(store, song_id)
        lacks = dict(store.missing(loudness.VERSION, maps_version=fp.VERSION, sound=True))
        self.assertEqual(lacks, {"both": {"loudness", "map", "sound"}, "ends_only": {"loudness"},
                                 "map_only": {"map"}, "sound_only": {"sound"}})
        self.assertNotIn("whole", lacks, "nothing missing: never downloaded again")
        self.assertNotIn("queued", lacks, "its beats come first, and the rest on the way")

    def test_only_what_this_install_can_make_is_asked_for(self):
        store = self.store(("both",))
        self.assertEqual(store.missing(loudness.VERSION), [("both", {"loudness"})])  # no fingerprint model, no hearer
        self.assertEqual(store.missing(loudness.VERSION, maps_version=fp.VERSION), [("both", {"loudness", "map"})])
        store.save_measure("both", {"ref_lufs": -9.0}, loudness.VERSION)
        self.assertEqual(store.missing(loudness.VERSION), [], "nothing to start for")

    def test_a_failure_kept_isnt_asked_for_again(self):
        store = self.store(("both",))
        store.save_measure("both", {}, loudness.VERSION, "ffmpeg couldn't read it")
        store.save_map("both", None, fp.VERSION, "ffmpeg couldn't read it")
        store.sound_failed("both", "ffmpeg couldn't read it")
        self.assertEqual(store.missing(loudness.VERSION, maps_version=fp.VERSION, sound=True), [])

    def test_a_library_switched_off_gets_no_new_maps(self):
        store = self.store(("both",))
        store.save_measure("both", {"ref_lufs": -9.0}, loudness.VERSION)
        self.assertEqual(store.missing(loudness.VERSION, maps_version=fp.VERSION, ticked=[]), [])
        self.assertEqual(store.missing(loudness.VERSION, maps_version=fp.VERSION, ticked=None), [("both", {"map"})])

    def test_the_three_take_turns_and_a_song_in_two_lists_is_once(self):
        songs = [f"s{n:02d}" for n in range(30)]
        store = self.store(songs)
        for song_id in songs[:25]:  # the newest 25 are measured: only the last five lack their loudness
            store.save_measure(song_id, {"ref_lufs": -9.0}, loudness.VERSION)
        found = store.missing(loudness.VERSION, maps_version=fp.VERSION, limit=10)
        ids = [song_id for song_id, _ in found]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 10)
        self.assertIn("s25", ids, "the songs lacking their loudness aren't kept waiting behind the maps")
        self.assertEqual(dict(found)["s25"], {"loudness", "map"})

    def test_asking_among_a_few_songs_is_the_same_question(self):
        store = self.store(("both", "whole"))
        store.save_measure("whole", {"ref_lufs": -9.0}, loudness.VERSION)
        self.assertEqual(store.without_measure(loudness.VERSION, among=["both", "whole"]), ["both"])
        self.assertEqual(store.without_measure(loudness.VERSION, among=["whole"]), [])
        self.assertEqual(store.without_measure(loudness.VERSION, among=[]), [])
        self.assertEqual(sorted(store.without_maps(fp.VERSION, among=["both", "whole"])), ["both", "whole"])
        self.assertEqual(store.without_sound(among=["whole"]), ["whole"])


class OneDownloadASong(unittest.TestCase):
    def worker(self, store, download=None):
        w = object.__new__(Worker)
        w.store = store
        w.data_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, w.data_dir, ignore_errors=True)
        self.downloads, self.made = [], []

        def got(song_id, path):
            self.downloads.append(song_id)
            with open(path, "w") as f:
                f.write(song_id)

        w.download = download or got
        w.last_work = 0
        w.hearing = w.measuring = w.printing = None
        w.fingerprinter = type("P", (), {"available": True})()
        w.hearer = type("H", (), {"available": True, "loaded": True})()
        w.decode_ends = None
        w._put_off, w._put_off_in_a_row, w._rests_until = {}, 0, 0.0
        w.away = lambda: ()
        w.ticked = lambda: None
        w.decode_rate = 22_050
        w.decode = lambda path: [0.0]
        w._hear = lambda song, path: self.made.append(("sound", song["id"], os.path.exists(path)))
        w._measure = lambda song, path, samples, rate: (self.made.append(("loudness", song["id"], os.path.exists(path))),
                                                        store.save_measure(song["id"], {"ref_lufs": -9.0}, loudness.VERSION))
        w._print_from = lambda song_id, path, prints=None: (self.made.append(("map", song_id, os.path.exists(path))),
                                                           store.save_map(song_id, a_map(), fp.VERSION))
        return w

    def rounds(self, w, n):
        """``w``'s loops run for ``n`` rounds: what stops them says so after that many."""
        w._stop = unittest.mock.Mock(wait=unittest.mock.Mock(side_effect=[False] * n + [True]), is_set=lambda: False)
        w.paused = w.held = w.styling = w.regridding = False
        w.current, w.preparing = None, []
        w.queue_waits = lambda: False

    def test_a_song_asked_for_isnt_kept_waiting_by_the_list_under_way(self):
        """1.11: the catch-up and the style loop leave the songs they had listed for a list that starts with it."""
        w = self.worker(self.a_store())
        done = []

        def lacking():
            return [("c", {"sound"}), ("b", {"sound"})] if w.store.asks else [("a", {"sound"}), ("b", {"sound"})]

        def catch_up(song_id, lacks, fetched=None):
            done.append(song_id)
            if song_id == "a":
                w.store.ask_first("c")

        w._lacking, w._catch_up, w._try_again, w._fetch_ahead = lacking, catch_up, lambda: None, lambda *a, **k: None
        w.CATCH_UP_REST = 0
        self.rounds(w, 5)  # a round, the rest after a; a round, the rest after c and after b
        w._catch_up_loop()
        self.assertEqual(done, ["a", "c", "b"])

        heard = []

        def style_pass(group):
            heard.extend(g["song"] for g in group)
            w.store.ask_first("z")

        w.style, w._fetch_for_style, w._style_pass = None, lambda song_id: {"song": song_id}, style_pass
        self.assertEqual(w._style_round(["a", "b", "c"], w.store.asks), 1)
        self.assertEqual(heard, ["a"])

    def test_a_fetch_that_breaks_leaves_no_file_of_the_others(self):
        store = self.a_store()
        w = self.worker(store)
        w.paused, w.held, w.queue_waits = False, False, lambda: False
        w._stop = threading.Event()
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)

        def fetch(song_id):
            if song_id == "b":
                raise OSError("no room for its file")
            path = os.path.join(folder, song_id)
            open(path, "w").close()
            return {"song": {"id": song_id}, "path": path, "samples": None, "rate": 1}
        w.style, w._fetch_for_style = unittest.mock.Mock(songs_at_once=2), fetch
        with self.assertRaisesRegex(OSError, "no room"):
            w._style_round(["a", "b", "c"])
        self.assertEqual(os.listdir(folder), [])

    def a_store(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(os.path.join(folder, "beats.db"))
        with store._write():
            store.db.execute("INSERT INTO songs (id, title) VALUES ('t1', 't1')")
            store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES ('t1', 'done', 1.0)")
        return store

    def test_everything_a_song_lacks_comes_from_one_download(self):
        store = self.a_store()
        w = self.worker(store)
        w._catch_up("t1", {"loudness", "map", "sound"})
        self.assertEqual(self.downloads, ["t1"])
        self.assertEqual(self.made, [("sound", "t1", True), ("loudness", "t1", True), ("map", "t1", True)])
        self.assertEqual(os.listdir(os.path.join(w.data_dir, "tmp")), [], "the download is removed")
        self.assertEqual((w.hearing, w.measuring), (None, None))
        self.assertEqual(store.missing(loudness.VERSION, maps_version=fp.VERSION), [])

    def test_only_what_it_lacks_is_made(self):
        w = self.worker(self.a_store())
        w._catch_up("t1", {"map"})
        self.assertEqual(self.made, [("map", "t1", True)])

    def test_a_download_made_ahead_isnt_made_again(self):
        w = self.worker(self.a_store())
        path, samples = w._fetch_ahead("t1", for_map=False).result(timeout=5)
        self.assertIsNone(samples)
        self.downloads.clear()
        w._catch_up("t1", {"loudness"}, (path, samples))
        self.assertEqual(self.downloads, [])
        self.assertEqual(self.made, [("loudness", "t1", True)])
        self.assertFalse(os.path.exists(path))

    def test_a_song_that_cant_be_had_is_kept_as_failed_for_what_it_lacked(self):
        store = self.a_store()

        def away(song_id, path):
            raise OSError("the server is away")

        w = self.worker(store, away)
        w._catch_up("t1", {"loudness", "map"})
        self.assertEqual(self.made, [])
        self.assertEqual(os.listdir(os.path.join(w.data_dir, "tmp")), [])
        self.assertEqual(store.measure("t1")["error"], "the server is away")
        self.assertTrue(store.has_map("t1", fp.VERSION))
        self.assertEqual(store.missing(loudness.VERSION, maps_version=fp.VERSION), [], "not asked for again and again")
        self.assertIn("t1", store.without_sound(), "its sound wasn't lacking here, so nothing is said of it")

    def test_a_loudness_thats_known_is_never_replaced_by_a_failure(self):
        """A song measured by an older version, whose ends are new: the server is away when it's asked for. Its
        loudness from before stays, and it isn't asked for again."""
        store = self.a_store()
        store.save_measure("t1", {"ref_lufs": -9.5, "key": "A", "scale": "minor"}, 1)

        def away(song_id, path):
            raise OSError("the server is away")

        w = self.worker(store, away)
        self.assertEqual(store.missing(loudness.VERSION), [("t1", {"loudness"})])
        w._catch_up("t1", {"loudness"})
        kept = store.measure("t1")
        self.assertEqual((kept["ref_lufs"], kept["key"], kept["error"]), (-9.5, "A", None))
        self.assertEqual(store.missing(loudness.VERSION), [])

    def test_a_song_measured_before_gets_its_keys_alone_read_again(self):
        """1.10: keys are found another way. The loudness and fades stay to the letter, and nothing measures them again."""
        store = self.a_store()
        store.save_measure("t1", {"ref_lufs": -9.5, "start_ramp": "AAAA", "end_ramp": "BBBB", "duration_ms": 60_000,
                                  "key": "A", "scale": "minor", "key_strength": 0.4, "outro_key": "A", "outro_scale": "minor"},
                           loudness.KEYS_VERSION - 1)
        self.assertEqual(store.missing(loudness.VERSION), [("t1", {"loudness"})])
        w = self.worker(store)
        t = np.arange(60 * 22_050) / 22_050
        w.decode = lambda path: sum(0.2 * np.sin(2 * np.pi * f * t) for f in (185.0, 369.99, 466.16, 554.37)).astype(np.float32)
        w._catch_up("t1", {"loudness"})
        kept = store.measure("t1")
        self.assertEqual(self.made, [], "its loudness isn't measured again")
        self.assertEqual((kept["ref_lufs"], kept["start_ramp"], kept["end_ramp"], kept["duration_ms"]), (-9.5, "AAAA", "BBBB", 60_000))
        self.assertEqual((kept["key"], kept["scale"], kept["outro_key"], kept["outro_scale"]), ("F#", "major", "F#", "major"))
        self.assertEqual(store.missing(loudness.VERSION), [])

    def test_a_song_whose_key_was_only_its_drums_has_none_after(self):
        store = self.a_store()
        store.save_measure("t1", {"ref_lufs": -9.5, "key": "A", "scale": "minor", "intro_key": "A", "intro_scale": "minor"}, 2)
        w = self.worker(store)
        w.decode = lambda path: np.random.default_rng(1).standard_normal(60 * 22_050).astype(np.float32) * 0.1
        w._catch_up("t1", {"loudness"})
        kept = store.measure("t1")
        self.assertEqual((kept["ref_lufs"], kept["key"], kept["scale"], kept["intro_key"], kept["error"]), (-9.5, None, None, None, None))

    def test_a_full_disk_doesnt_mark_old_keys_as_read_again(self):
        store = self.a_store()
        store.save_measure("t1", {"ref_lufs": -9.5, "key": "A", "scale": "minor"}, loudness.KEYS_VERSION - 1)

        def broken(song_id, path):
            raise RuntimeError("stream: HTTP 500")

        w = self.worker(store, broken)
        for _ in range(worker.TRIES_AGAIN):
            w._catch_up("t1", {"loudness"})
            self.assertEqual(store.missing(loudness.VERSION), [("t1", {"loudness"})], "still due")
            self.assertGreater(w._put_off["t1"][1], time.monotonic() + 3000, "but not at once")
        w._catch_up("t1", {"loudness"})  # and not for ever
        self.assertEqual(store.missing(loudness.VERSION), [])
        self.assertEqual((store.measure("t1")["ref_lufs"], w._put_off), (-9.5, {}))

    def test_a_full_disk_rests_the_catching_up_and_costs_no_song_a_try(self):
        store = self.a_store()
        store.save_measure("t1", {"ref_lufs": -9.5, "key": "A", "scale": "minor"}, loudness.KEYS_VERSION - 1)

        def full(song_id, path):
            raise OSError(28, "No space left on device")

        w = self.worker(store, full)
        for _ in range(worker.TRIES_AGAIN + 2):
            w._catch_up("t1", {"loudness"})
            self.assertEqual(w._lacking(), [("t1", {"loudness", "map", "sound"})], "still due")
            self.assertGreater(w._rests_until, time.monotonic() + worker.TRY_AGAIN_EVERY - 60)
        self.assertEqual(w._put_off, {})

    def test_a_full_disk_after_the_last_try_doesnt_mark_the_old_key_as_read(self):
        store, _ = self.songs_measured_before(1)
        why = ["stream: HTTP 500"]

        def failing(song_id, path):
            raise RuntimeError(why[0])

        w = self.worker(store, failing)
        for _ in range(worker.TRIES_AGAIN):
            w._catch_up("s00", {"loudness"})
        why[0] = "[Errno 28] No space left on device"
        w._catch_up("s00", {"loudness"})
        self.assertEqual(store.measure("s00")["version"], loudness.KEYS_VERSION - 1)
        why[0] = "stream: HTTP 500"
        w._catch_up("s00", {"loudness"})  # its own last try, once there's room
        self.assertEqual(store.measure("s00")["version"], loudness.VERSION)

    def test_a_loudness_asked_for_while_the_keys_are_read_is_still_measured(self):
        store, _ = self.songs_measured_before(1)
        seen = store.measure("s00")["version"]
        store.measure_again(["s00"])  # asked for while the song was being decoded
        store.save_keys("s00", {"key": "C", "scale": "major"}, loudness.VERSION, seen)
        self.assertEqual(store.without_measure(loudness.VERSION), ["s00"])
        self.assertEqual(store.measure("s00")["version"], 0)

    def test_a_song_asked_for_by_itself_isnt_put_off_any_longer(self):
        store, names = self.songs_measured_before(2)
        w = self.worker(store)
        w.fingerprinter = w.hearer = None
        w._put_off = {"s01": (1, time.monotonic() + 3000)}
        w.paused = True
        store.one_again("s01", "loudness")
        w._wake, asks = threading.Event(), store.asks
        w.asked_for("s01")
        self.assertGreater(store.asks, asks, "a list made without it is left")
        self.assertEqual([s for s, _ in w._lacking()], ["s01", "s00"])
        self.assertFalse(w.paused)

    def songs_measured_before(self, count, version=loudness.KEYS_VERSION - 1):
        store = self.a_store()
        names = [f"s{i:02d}" for i in range(count)]
        with store._write():
            store.db.execute("DELETE FROM jobs")
            for name in names:
                store.db.execute("INSERT INTO songs (id, title) VALUES (?, ?)", (name, name))
                store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', 1.0)", (name,))
        for name in names:
            store.save_measure(name, {"ref_lufs": -9.5, "start_ramp": "AAAA", "key": "A", "scale": "minor"}, version)
        return store, names

    def test_a_song_asked_for_while_its_keys_couldnt_be_read_isnt_put_off(self):
        store, (name,) = self.songs_measured_before(1)
        w = self.worker(store)
        w.paused, w.wake = False, lambda: None

        def decode(path):
            store.one_again(name, "loudness")
            w.asked_for(name)
            raise RuntimeError("stream: HTTP 500")
        w.decode = decode
        w._measure_from(store.song(name), "x")
        self.assertEqual(w._put_off, {})
        self.assertIn("loudness", dict(w._lacking())[name])

    def test_songs_put_off_dont_hold_up_the_ones_after_them(self):
        store, names = self.songs_measured_before(25)
        w = self.worker(store)
        w.fingerprinter = w.hearer = None
        later = time.monotonic() + 3000
        w._put_off = {name: (1, later) for name in names[:20]}
        self.assertEqual([s for s, _ in w._lacking()], names[20:])
        w._put_off = {name: (1, time.monotonic() - 1) for name in names[:20]}
        self.assertEqual([s for s, _ in w._lacking()], names[:20], "their hour is over")

    def test_a_song_put_off_still_gets_its_map(self):
        store, _ = self.songs_measured_before(1)
        w = self.worker(store)
        w.hearer = None
        w._put_off = {"s00": (1, time.monotonic() + 3000)}
        self.assertEqual(w._lacking(), [("s00", {"map"})])

    def test_a_server_failing_every_song_rests_the_catching_up(self):
        store, names = self.songs_measured_before(12)

        def broken(song_id, path):
            raise RuntimeError("stream: HTTP 503")

        w = self.worker(store, broken)
        for name in names[:worker.PUT_OFF_IN_A_ROW - 1]:
            w._catch_up(name, {"loudness"})
        self.assertEqual(w._rests_until, 0.0)
        w._catch_up(names[worker.PUT_OFF_IN_A_ROW - 1], {"loudness"})
        self.assertGreater(w._rests_until, time.monotonic() + worker.TRY_AGAIN_EVERY - 60)

    def test_so_does_one_that_reads_but_cant_have_its_keys_found(self):
        store, names = self.songs_measured_before(5)
        w = self.worker(store)
        w.decode = lambda path: np.ones(22_050 * 8, dtype=np.float32)
        with unittest.mock.patch.object(worker.key_finder, "find", side_effect=MemoryError("Unable to allocate 1 GiB")):
            for name in names:
                w._catch_up(name, {"loudness"})
        self.assertGreater(w._rests_until, time.monotonic() + worker.TRY_AGAIN_EVERY - 60)

    def test_a_full_disk_marks_no_songs_map_or_sound_as_failed(self):
        store = self.a_store()

        def full(song_id, path):
            raise OSError(28, "No space left on device")

        w = self.worker(store, full)
        w._catch_up("t1", {"map", "sound"})
        self.assertGreater(w._rests_until, time.monotonic() + worker.TRY_AGAIN_EVERY - 60)
        self.assertEqual(w._lacking(), [("t1", {"loudness", "map", "sound"})])

    def test_a_database_with_no_room_for_the_new_key_leaves_the_old_one_due(self):
        store, _ = self.songs_measured_before(1)
        w = self.worker(store)
        w.decode = lambda path: np.zeros(22_050 * 8, dtype=np.float32)
        with unittest.mock.patch.object(store, "save_keys", side_effect=sqlite3.OperationalError("database or disk is full")):
            w._catch_up("s00", {"loudness"})
        self.assertEqual(store.measure("s00")["version"], loudness.KEYS_VERSION - 1)
        self.assertGreater(w._rests_until, time.monotonic() + worker.TRY_AGAIN_EVERY - 60)

    def test_a_song_over_a_limit_set_since_isnt_decoded_for_its_keys(self):
        for table, field, length in (("songs", "duration", 7200), ("measures", "duration_ms", 7_200_000)):
            with self.subTest(known_from=table), unittest.mock.patch.dict(os.environ, {"BEATS_MAX_MINUTES": "60"}):
                store, _ = self.songs_measured_before(1)
                with store._write():
                    store.db.execute(f"UPDATE {table} SET {field} = ?", (length,))
                w = self.worker(store)
                w.decode = unittest.mock.Mock()
                w._catch_up("s00", {"loudness"})
                w.decode.assert_not_called()
                kept = store.measure("s00")
                self.assertEqual((kept["ref_lufs"], kept["key"], kept["error"]), (-9.5, "A", None))
                self.assertEqual(store.without_measure(loudness.VERSION), [], "not asked for again")

    def test_the_loudness_of_the_first_version_stays_when_its_keys_are_read_again(self):
        store, _ = self.songs_measured_before(1, version=1)
        w = self.worker(store)
        w.decode = lambda path: np.zeros(22_050 * 8, dtype=np.float32)
        w._catch_up("s00", {"loudness"})
        self.assertEqual(self.made, [], "its loudness isn't measured again")
        kept = store.measure("s00")
        self.assertEqual((kept["ref_lufs"], kept["version"], kept["key"]), (-9.5, loudness.VERSION, None))

    def test_one_part_failing_doesnt_stop_the_others(self):
        store = self.a_store()
        w = self.worker(store)

        def unreadable(path):
            raise ValueError("ffmpeg couldn't read it")

        w.decode = unreadable
        w._catch_up("t1", {"loudness", "map"})
        self.assertEqual(store.measure("t1")["error"], "ffmpeg couldn't read it")
        self.assertEqual(self.made, [("map", "t1", True)])
        self.assertIsNone(w.measuring)


if __name__ == "__main__":
    unittest.main()
