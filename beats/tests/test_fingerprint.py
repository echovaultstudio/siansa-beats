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


def unit(rng, n=fp.SIZE):
    v = rng.standard_normal(n).astype(np.float32)
    return v / np.linalg.norm(v)


class FrontEndTest(unittest.TestCase):
    def test_a_second_becomes_the_models_patch(self):
        t = np.arange(fp.SEGMENT) / fp.RATE
        patch = fp.mel_patch(0.3 * np.sin(2 * np.pi * 440 * t))
        self.assertEqual(patch.shape, (fp.BANDS, fp.FRAMES))
        self.assertAlmostEqual(float(patch.max()), 1.0, places=5)  # against the segment's own loudest
        self.assertGreaterEqual(float(patch.min()), -1.0)
        # 440 Hz is loudest in its own band, near the bottom of 160 Hz..4 kHz
        self.assertLess(int(np.argmax(patch.mean(axis=1))), fp.BANDS // 2)

    def test_segments_every_half_second(self):
        self.assertEqual(list(fp.segment_starts(3 * fp.RATE)), [0, 4000, 8000, 12000, 16000])
        self.assertEqual(len(fp.segment_starts(fp.SEGMENT - 1)), 0)

    def test_tensorflows_same_padding(self):
        self.assertEqual(fp._tf_same(33, 3, 2), (1, 1))
        self.assertEqual(fp._tf_same(32, 3, 2), (0, 1))
        self.assertEqual(fp._tf_same(256, 1, 1), (0, 0))


class WindowsTest(unittest.TestCase):
    def test_windows_every_second_of_heard_segments(self):
        rng = np.random.default_rng(1)
        starts = np.arange(0, 29.5, 0.5)
        prints = np.stack([unit(rng) for _ in starts])
        at, vectors = fp.windows(starts, prints)
        self.assertEqual(at[:3], [0.0, 1.0, 2.0])
        self.assertEqual(at[-1], 26.0)  # the last window of 4 s that the 30 s hold
        self.assertTrue(np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5))
        # A silent stretch (its segments left out) has no window over it.
        kept = (starts < 10) | (starts >= 14)
        at, _ = fp.windows(starts[kept], prints[kept])
        self.assertFalse(any(6.5 < a < 14 for a in at))
        self.assertEqual(fp.windows([], np.zeros((0, fp.SIZE)))[0], [])

    def test_packed_in_8_bits_and_back(self):
        rng = np.random.default_rng(2)
        vectors = np.stack([unit(rng) for _ in range(5)])
        packed = fp.pack([0.0, 1.0, 2.0, 3.0, 4.0], vectors)
        self.assertEqual(len(packed["codes"]), 5 * fp.SIZE)
        starts, back = fp.unpack(packed)
        self.assertEqual(starts, [0.0, 1.0, 2.0, 3.0, 4.0])
        self.assertGreater(float(np.min(np.sum(vectors * back, axis=1))), 0.999)

    def test_an_end_meets_the_start_that_sounds_most_like_it(self):
        rng = np.random.default_rng(3)
        shared = unit(rng)
        outro = np.stack([unit(rng) for _ in range(10)])
        outro[7] = shared
        alike = np.stack([unit(rng) for _ in range(10)])
        alike[2] = shared
        other = np.stack([unit(rng) for _ in range(10)])
        at = [float(i) for i in range(10)]
        met = fp.meet(fp.pack(at, outro), fp.pack(at, alike))
        self.assertEqual((met["out_s"], met["in_s"]), (7.0, 2.0))  # where one leaves and the other comes in
        self.assertGreater(met["score"], 0.99)
        self.assertLess(fp.meet(fp.pack(at, outro), fp.pack(at, other))["score"], met["score"])
        self.assertIsNone(fp.meet(None, fp.pack(at, alike)))


class StoreTest(unittest.TestCase):
    def test_fingerprints_are_kept_and_counted(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(os.path.join(folder, "beats.db"))
        with store._write():
            for song_id in ("a", "b", "c"):
                store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', ?)", (song_id, 1.0))
        self.assertEqual(sorted(store.without_prints(fp.VERSION)), ["a", "b", "c"])
        rng = np.random.default_rng(4)
        packed = fp.pack([0.0, 1.0], np.stack([unit(rng), unit(rng)]))
        store.save_prints("a", packed, None, fp.VERSION)
        store.save_prints("b", None, None, fp.VERSION, "ffmpeg couldn't read it")
        kept = store.prints(["a", "b"])
        self.assertEqual(list(kept), ["a"])
        self.assertEqual(kept["a"]["intro"]["starts"], [0.0, 1.0])
        self.assertEqual(kept["a"]["intro"]["codes"], packed["codes"])
        self.assertIsNone(kept["a"]["outro"])
        self.assertEqual(store.without_prints(fp.VERSION), ["c"])
        self.assertEqual(store.print_counts(fp.VERSION), {"done": 1, "failed": 1, "waiting": 1})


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
