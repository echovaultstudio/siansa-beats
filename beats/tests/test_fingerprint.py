"""Each end's neural fingerprint (beats.fingerprint): the front end, the windows, how an end meets a start."""

import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import fingerprint as fp  # noqa: E402
from beats.store import Store  # noqa: E402

# Where the weights are, to check the model itself (the image does: its weights aren't in the repository).
WEIGHTS = os.environ.get("FINGERPRINT_MODELS_DIR", "")


class FrontEndTest(unittest.TestCase):
    def test_a_second_becomes_the_models_patch(self):
        t = np.arange(fp.SEGMENT) / fp.RATE
        patch = fp.mel_patch(0.3 * np.sin(2 * np.pi * 440 * t))
        self.assertEqual(patch.shape, (fp.BANDS, fp.FRAMES))
        self.assertAlmostEqual(float(patch.max()), 1.0, places=5)  # against the segment's own loudest
        self.assertGreaterEqual(float(patch.min()), -1.0)
        # 440 Hz is loudest in its own band, near the bottom of 160 Hz..4 kHz
        self.assertLess(int(np.argmax(patch.mean(axis=1))), fp.BANDS // 2)

    def test_a_segment_every_second(self):
        self.assertEqual(list(fp.segment_starts(3 * fp.RATE)), [0, 8000, 16000])
        self.assertEqual(len(fp.segment_starts(fp.SEGMENT - 1)), 0)

    def test_tensorflows_same_padding(self):
        self.assertEqual(fp._tf_same(33, 3, 2), (1, 1))
        self.assertEqual(fp._tf_same(32, 3, 2), (0, 1))
        self.assertEqual(fp._tf_same(256, 1, 1), (0, 0))


class FakePrinter:
    """Stands in for the model: each second's fingerprint is set by a function of its start (seconds)."""

    def __init__(self, which):
        self.which = which

    def fingerprints(self, samples):
        starts = fp.segment_starts(len(samples)) / fp.RATE
        heard = [s for s in starts if np.abs(samples[int(s * fp.RATE):int(s * fp.RATE) + fp.SEGMENT]).max() >= fp.SILENT]
        return np.asarray(heard), np.stack([self.which(s) for s in heard]) if heard else np.zeros((0, fp.SIZE))


def basis(i):
    v = np.zeros(fp.SIZE, np.float32)
    v[i % fp.SIZE] = 1.0
    return v


def tone(seconds, hz=330, level=0.3):
    t = np.arange(int(seconds * fp.RATE)) / fp.RATE
    return (level * np.sin(2 * np.pi * hz * t)).astype(np.float32)


class SongMapTest(unittest.TestCase):
    def test_a_window_every_three_seconds_with_its_loudness_and_percussion(self):
        song = np.concatenate([tone(30), tone(30, level=0.03)])
        clicks = np.zeros(30 * fp.RATE, np.float32)
        clicks[::fp.RATE // 4] = 0.9  # four hits a second
        song = np.concatenate([song, clicks])
        m = fp.song_map(FakePrinter(lambda s: basis(int(s // 30))), song)
        self.assertEqual(m["count"], int((90 - fp.WINDOW_SECONDS) // fp.MAP_HOP_SECONDS) + 1)
        starts, vectors, energy, percussive = fp.unpack(m)
        self.assertEqual(list(starts[:3]), [0.0, 3.0, 6.0])
        self.assertTrue(np.allclose(vectors[0], basis(0)))  # the first part's seconds
        self.assertTrue(np.allclose(vectors[12], basis(1)))  # the quieter part's (from 36 s)
        self.assertAlmostEqual(energy[12] - energy[0], -20.0, delta=1.0)  # a tenth as loud
        self.assertLess(percussive[0], 0.2)  # a steady tone
        self.assertGreater(percussive[-1], 0.6)  # clicks

    def test_silence_has_no_fingerprint_and_the_floor_as_loudness(self):
        song = np.concatenate([tone(12), np.zeros(12 * fp.RATE, np.float32)])
        starts, vectors, energy, _ = fp.unpack(fp.song_map(FakePrinter(lambda s: basis(1)), song))
        self.assertEqual(float(np.abs(vectors[-1]).sum()), 0.0)
        self.assertEqual(energy[-1], fp.FLOOR_DB)
        self.assertEqual(fp.unpack(None)[0].size, 0)


class MeetTest(unittest.TestCase):
    def maps(self):
        printer_a = FakePrinter(lambda s: basis(7) if s >= 110 else basis(2))  # a's last part sounds like 7
        printer_b = FakePrinter(lambda s: basis(7) if 6 <= s < 14 else basis(3))  # b has 7 just after its start
        return fp.song_map(printer_a, tone(130)), fp.song_map(printer_b, tone(120))

    def test_an_end_meets_the_start_that_sounds_like_it_and_where(self):
        a, b = self.maps()
        met = fp.meet(a, b, 130)
        self.assertGreater(met["score"], 0.99)
        self.assertGreaterEqual(met["out_s"], 110)
        self.assertTrue(6 <= met["in_s"] <= 10)  # where b starts to sound like a's end
        self.assertLess(fp.meet(b, a, 120)["score"], 0.5)  # b's end and a's start don't
        self.assertIsNone(fp.meet(None, b, 130))

    def test_the_best_pair_anywhere_in_two_songs(self):
        a, b = self.maps()
        score, at_a, at_b = fp.best_pair(fp.unpack(a), b, (0, 130), (0, 120))
        self.assertGreater(score, 0.99)
        self.assertIsNone(fp.best_pair(a, b, (200, 300), (0, 120)))


class StoreTest(unittest.TestCase):
    def test_maps_are_kept_and_counted(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(os.path.join(folder, "beats.db"))
        with store._write():
            for song_id in ("a", "b", "c", "gone"):
                store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', ?)", (song_id, 1.0))
                if song_id != "gone":  # a song no longer on any server: neither printed nor counted
                    store.db.execute("INSERT INTO songs (id, title) VALUES (?, ?)", (song_id, song_id))
        self.assertEqual(sorted(store.without_maps(fp.VERSION)), ["a", "b", "c"])
        made = fp.song_map(FakePrinter(lambda s: basis(1)), tone(20))
        store.save_map("a", made, fp.VERSION)
        store.save_map("b", None, fp.VERSION, "ffmpeg couldn't read it")
        kept = store.maps(["a", "b"])
        self.assertEqual(list(kept), ["a"])
        self.assertEqual(kept["a"]["codes"], made["codes"])
        self.assertEqual(kept["a"]["count"], made["count"])
        self.assertEqual(store.without_maps(fp.VERSION), ["c"])
        self.assertEqual(store.map_counts(fp.VERSION), {"done": 1, "failed": 1, "waiting": 1})


class LoudnessApartFromEndsTest(unittest.TestCase):
    """0.78.2 (the owner, 4 Dec: "why is loudness and keys being done again?"): a song measured before its ends were
    has its loudness and key all the same; only its ends are still due."""

    def test_measured_at_all_counts_apart_from_its_ends(self):
        from beats import loudness

        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(os.path.join(folder, "beats.db"))
        with store._write():
            for song_id in ("old", "new", "none"):
                store.db.execute("INSERT INTO songs (id, title) VALUES (?, ?)", (song_id, song_id))
                store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', ?)", (song_id, 1.0))
        store.save_measure("old", {"ref_lufs": -9.0}, 1)
        store.save_measure("new", {"ref_lufs": -9.0}, loudness.VERSION)
        counts = store.measure_counts(loudness.VERSION)
        self.assertEqual((counts["whole"], counts["measured"], counts["total"]), (2, 1, 3))
        self.assertFalse(store.has_queued())
        with store._write():
            store.db.execute("UPDATE jobs SET state='queued' WHERE song_id='none'")
        self.assertTrue(store.has_queued())


class OneLoopASongTest(unittest.TestCase):
    """0.78.3: while the maps are made, a song measured before and still due its map is the maps' loop's alone; the
    loudness loop takes the rest, as before."""

    def test_the_loudness_loop_leaves_songs_due_their_map(self):
        from beats import loudness

        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(os.path.join(folder, "beats.db"))
        with store._write():
            for song_id in ("old_unmapped", "old_mapped", "never"):
                store.db.execute("INSERT INTO songs (id, title) VALUES (?, ?)", (song_id, song_id))
                store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', ?)", (song_id, 1.0))
        store.save_measure("old_unmapped", {"ref_lufs": -9.0}, 1)
        store.save_measure("old_mapped", {"ref_lufs": -9.0}, 1)
        store.save_map("old_mapped", fp.song_map(FakePrinter(lambda s: basis(1)), tone(20)), fp.VERSION)
        self.assertEqual(sorted(store.without_measure(loudness.VERSION)), ["never", "old_mapped", "old_unmapped"])
        self.assertEqual(sorted(store.without_measure(loudness.VERSION, maps_version=fp.VERSION)), ["never", "old_mapped"])
        self.assertTrue(store.has_map("old_mapped", fp.VERSION))
        self.assertFalse(store.has_map("old_unmapped", fp.VERSION))
        store.save_map("old_unmapped", None, fp.VERSION, "ffmpeg couldn't read it")
        self.assertTrue(store.has_map("old_unmapped", fp.VERSION))  # failed: nothing left to make


class FetchAheadTest(unittest.TestCase):
    """0.78.2: the next song is downloaded while one is worked on."""

    def worker(self, download):
        from beats.worker import Worker

        w = object.__new__(Worker)
        w.data_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, w.data_dir, ignore_errors=True)
        w.download = download
        w.fingerprinter = None  # no model: downloaded, not decoded
        return w

    def test_the_next_song_is_had_in_the_background(self):
        def download(song_id, path):
            with open(path, "w") as f:
                f.write(song_id)

        w = self.worker(download)
        path, samples = w._fetch_ahead("t1").result(timeout=5)
        self.assertEqual(open(path).read(), "t1")
        self.assertIsNone(samples)

    def test_one_that_cant_be_had_is_asked_for_again_in_its_turn(self):
        def download(song_id, path):
            raise OSError("away")

        w = self.worker(download)
        self.assertIsNone(w._fetch_ahead("t1").result(timeout=5))
        self.assertEqual(os.listdir(w.data_dir), [])  # nothing left behind


@unittest.skipUnless(WEIGHTS and os.path.exists(os.path.join(WEIGHTS, fp.WEIGHTS_FILE)), "needs the model's weights")
class ModelTest(unittest.TestCase):
    def test_it_matches_the_authors_model_and_tells_songs_apart(self):
        model = fp.Fingerprinter(WEIGHTS, "cpu")
        model.load()  # checks the probe
        t = np.arange(20 * fp.RATE) / fp.RATE
        rng = np.random.default_rng(5)

        def song(seed):
            r = np.random.default_rng(seed)
            x = np.zeros_like(t)
            for k in range(40):
                on = (t >= k * 0.5) & (t < k * 0.5 + 0.4)
                x[on] += 0.3 * np.sin(2 * np.pi * 220 * 2 ** (r.integers(0, 12) / 12) * t[on])
            return x.astype(np.float32)

        a, b = song(1), song(7)
        _, pa = model.fingerprints(a)
        _, worse = model.fingerprints(0.3 * a + 0.01 * rng.standard_normal(a.size).astype(np.float32))
        _, pb = model.fingerprints(b)
        self.assertGreater(float(np.mean(np.sum(pa * worse, axis=1))), 0.8)
        self.assertLess(float(np.mean(np.sum(pa * pb, axis=1))), 0.3)
        starts, prints = model.fingerprints(np.zeros(10 * fp.RATE, np.float32))
        self.assertEqual(len(starts), 0)  # silence: none


if __name__ == "__main__":
    unittest.main()
