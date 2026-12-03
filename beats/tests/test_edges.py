"""The key and sound of a song's first and last 30 seconds (beats.edges), for ordering a DJ mix."""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import edges  # noqa: E402

RATE = 22_050


def chord(freqs, seconds, rate=RATE):
    t = np.arange(int(seconds * rate)) / rate
    return (sum(0.2 * np.sin(2 * np.pi * f * t) for f in freqs)).astype(np.float32)


A_MINOR = (110, 220, 261.63, 329.63)
C_MAJOR = (130.81, 261.63, 329.63, 392.0)
F_SHARP_MAJOR = (185.0, 369.99, 466.16, 554.37)


def noise(seconds, colour, seed=1, rate=RATE):
    """Noise of a colour: "dark" (most of it low), "bright" (most of it high) or "white"."""
    x = np.random.default_rng(seed).standard_normal(int(seconds * rate))
    if colour == "dark":
        x = np.convolve(x, np.ones(40) / 40, mode="same")
    elif colour == "bright":
        x = np.diff(x, prepend=0.0)
    return (0.2 * x / np.abs(x).max()).astype(np.float32)


class EdgesTest(unittest.TestCase):
    def test_each_end_gets_its_own_key(self):
        song = np.concatenate([chord(C_MAJOR, 30), chord(A_MINOR, 60), chord(F_SHARP_MAJOR, 30)])
        found = edges.measure(song, RATE)
        self.assertEqual((found["intro_key"], found["intro_scale"]), ("C", "major"))
        self.assertEqual((found["outro_key"], found["outro_scale"]), ("F#", "major"))
        self.assertEqual(len(found["intro_sound"]), edges.BANDS)
        self.assertEqual(len(found["outro_sound"]), edges.BANDS)

    def test_a_key_that_isnt_clear_is_left_out(self):
        # Every note at once: no key fits better than the others.
        noise = chord([261.63 * 2 ** (i / 12) for i in range(12)], 40)
        self.assertIsNone(edges.clear_key(noise, RATE))

    def test_ends_that_sound_alike_flow_better_than_ends_that_dont(self):
        dark, also_dark, bright = noise(30, "dark", 1), noise(30, "dark", 2), noise(30, "bright", 3)
        dark_shape, also_dark_shape, bright_shape = (edges.sound(x, RATE) for x in (dark, also_dark, bright))
        self.assertGreater(edges.flow(dark_shape, also_dark_shape), 0.95)
        self.assertLess(edges.flow(dark_shape, bright_shape), 0.5)
        self.assertAlmostEqual(sum(dark_shape), 0.0, delta=0.5)  # about its mean
        self.assertIsNone(edges.flow(None, dark_shape))

    def test_a_quieter_end_of_the_same_sound_reads_the_same(self):
        loud = noise(20, "white")
        self.assertAlmostEqual(edges.flow(edges.sound(loud, RATE), edges.sound(loud * 0.1, RATE)), 1.0, places=3)

    def test_silence_after_the_end_is_left_out(self):
        music = noise(60, "dark")
        with_silence = np.concatenate([music, np.zeros(20 * RATE, np.float32)])
        outro = edges.measure(with_silence, RATE)["outro_sound"]
        self.assertIsNotNone(outro)
        self.assertGreater(edges.flow(outro, edges.measure(music, RATE)["outro_sound"]), 0.99)

    def test_short_songs_and_silence(self):
        found = edges.measure(chord(C_MAJOR, 20), RATE)  # ends of 10 s, half the song each
        self.assertEqual(found["intro_key"], "C")
        empty = edges.measure(np.zeros(RATE * 40, np.float32), RATE)
        self.assertTrue(all(v is None for v in empty.values()))
        self.assertTrue(all(v is None for v in edges.measure(chord(C_MAJOR, 3), RATE).values()))


if __name__ == "__main__":
    unittest.main()
