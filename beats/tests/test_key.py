"""The key finder (beats.key): drums mustn't become a key, and the music's must be found through them (1.10)."""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import edges, key  # noqa: E402

RATE = 22_050
SECONDS = 24


def drums(seed, seconds=SECONDS):
    """A kick on each beat, a snare on every other and a hat between them, each loop with its own sound and tempo."""
    rng = np.random.default_rng(seed)
    beat, out = 60 / rng.uniform(118, 142), np.zeros(seconds * RATE)
    low, high, t = rng.uniform(42, 62), rng.uniform(110, 220), np.arange(RATE // 4) / RATE
    kick = np.sin(2 * np.pi * (low * t + (high - low) * (1 - np.exp(-t * 30)) / 30)) * np.exp(-t * rng.uniform(8, 16))

    def hit(at, sound):
        at = int(at * RATE)
        out[at:at + len(sound)] += sound[:max(0, len(out) - at)]

    for i in range(int(seconds / beat)):
        hit(i * beat, kick)
        hit((i + 0.5) * beat, rng.standard_normal(RATE // 20) * np.exp(-np.arange(RATE // 20) / RATE * 80) * 0.3)
        if i % 2:
            hit(i * beat, rng.standard_normal(RATE // 6) * np.exp(-np.arange(RATE // 6) / RATE * 25) * 0.6)
    return out


def tune(tonic, scale, cents=0.0, seconds=SECONDS):
    """Four chords round and round (I IV V I, or i iv V i) with a bass and overtones, ``cents`` off A440."""
    t, third, out = np.arange(RATE) / RATE, 4 if scale == "major" else 3, []
    for i in range(seconds):
        root = (0, 5, 7, 0)[i // 2 % 4]
        notes = (root - 24, root, root + (4 if root == 7 else third), root + 7)
        out.append(sum(np.sin(2 * np.pi * 261.6256 * 2 ** ((tonic + n + cents / 100) / 12) * h * t) / h
                       for n in notes for h in range(1, 6)) * np.exp(-1.5 * t))
    out = np.concatenate(out)
    return out / np.abs(out).max()


KEYS = [(tonic, scale) for tonic in range(12) for scale in ("major", "minor")]


class KeyTest(unittest.TestCase):
    def named(self, samples):
        found = key.find(samples, RATE)
        return (found["key"], found["scale"]) if found else None

    def test_drums_alone_have_no_key(self):
        for seed in range(12):  # each of them was A minor before 1.10
            self.assertIsNone(self.named(drums(seed)), seed)
            self.assertIsNone(edges.clear_key(drums(seed), RATE), seed)

    def test_noise_has_no_key(self):
        noise = np.random.default_rng(1).standard_normal(SECONDS * RATE)
        for sound in (noise, np.convolve(noise, np.ones(40) / 40, mode="same"), np.diff(noise)):
            self.assertIsNone(self.named(sound))

    def test_every_key_is_found_alone_and_under_loud_drums(self):
        for tonic, scale in KEYS:
            for name, loud in (("alone", 0.0), ("under drums", 1.0)):
                with self.subTest(key=key.NAMES[tonic], scale=scale, how=name):
                    self.assertEqual(self.named(tune(tonic, scale) + loud * drums(tonic)), (key.NAMES[tonic], scale))

    def test_a_song_tuned_off_a440_keeps_its_key(self):
        for cents in (-35, 35):
            for tonic, scale in ((0, "major"), (6, "minor"), (9, "minor")):
                self.assertEqual(self.named(tune(tonic, scale, cents)), (key.NAMES[tonic], scale), cents)

    def test_no_note_is_favoured(self):
        """The same music in every key matches its key as well: nothing in the measure leans to one of them."""
        for scale in ("major", "minor"):
            strengths = [key.find(tune(tonic, scale), RATE)["key_strength"] for tonic in range(12)]
            self.assertLess(max(strengths) - min(strengths), 0.1, strengths)

    def test_a_long_song_and_odd_sounds(self):
        self.assertEqual(self.named(np.tile(tune(2, "minor"), 12)), ("D", "minor"))  # more frames than are read
        self.assertIsNone(self.named(np.zeros(RATE * 10, np.float32)))
        self.assertIsNone(self.named(np.ones(RATE * 10, np.float32)))
        self.assertIsNone(self.named(np.zeros(10, np.float32)))


if __name__ == "__main__":
    unittest.main()
