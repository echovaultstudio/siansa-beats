"""Beats that follow a changing tempo (beats.casm): Beat This!'s frame scores read as one path."""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import casm  # noqa: E402

FPS = casm.FPS


def scores(beat_times, seconds, strengths=None, extra=(), downbeats=()):
    """Frame logits like Beat This!'s: a peak at each beat (its strength in logits), -6 elsewhere; ``extra`` weak
    peaks between the beats; a downbeat peak at each of ``downbeats``."""
    n = int(seconds * FPS)
    beat = np.full(n, -6.0)
    down = np.full(n, -6.0)
    for i, t in enumerate(beat_times):
        f = int(round(t * FPS))
        if 0 <= f < n:
            s = strengths[i] if strengths is not None else 4.0
            beat[f] = max(beat[f], s)
            if f > 0:
                beat[f - 1] = max(beat[f - 1], s - 3)
            if f + 1 < n:
                beat[f + 1] = max(beat[f + 1], s - 3)
    for t in extra:
        beat[int(round(t * FPS))] = -1.0  # an unsure peak: about one chance in four
    for t in downbeats:
        down[int(round(t * FPS))] = 4.0
    return beat, down


def speeding_up(start_bpm, end_bpm, seconds):
    """Beat times of a tempo rising evenly from ``start_bpm`` to ``end_bpm``."""
    times, t = [], 0.5
    while t < seconds - 0.5:
        times.append(t)
        bpm = start_bpm + (end_bpm - start_bpm) * t / seconds
        t += 60.0 / bpm
    return np.array(times)


class CasmTest(unittest.TestCase):
    def test_a_steady_beat_reads_as_its_peaks(self):
        times = np.arange(0.5, 30, 60 / 120)
        beats, bars = casm.decode(*scores(times, 30, downbeats=times[::4]))
        self.assertEqual(len(beats), len(times))
        self.assertLess(np.abs(beats - times).max(), 1.5 / FPS)
        self.assertLess(np.abs(bars - times[::4]).max(), 1.5 / FPS)

    def test_a_soft_beat_in_a_speeding_up_song_is_kept(self):
        times = speeding_up(96, 132, 60)
        strengths = np.full(len(times), 4.0)
        strengths[10::7] = -0.5  # a soft beat every 7: under even odds, so the plain peaks lose it
        beat, down = scores(times, 60, strengths=strengths)
        plain = casm.plain_peaks(beat) / FPS
        self.assertLess(len(plain), len(times))
        beats, _ = casm.decode(beat, down)
        self.assertEqual(len(beats), len(times))
        self.assertLess(np.abs(beats - times).max(), 1.5 / FPS)

    def test_unsure_peaks_between_beats_are_left_out(self):
        times = speeding_up(100, 120, 40)
        between = (times[:-1] + times[1:]) / 2
        beat, down = scores(times, 40, extra=between[::3])
        beats, _ = casm.decode(beat, down)
        self.assertEqual(len(beats), len(times))

    def test_bars_follow_the_downbeats_and_keep_their_length(self):
        times = np.arange(0.5, 40, 60 / 110)
        firsts = times[::4]
        # The model misses a few downbeats: the bars carry on every 4 beats.
        heard = np.delete(firsts, [3, 4, 9])
        beats, bars = casm.decode(*scores(times, 40, downbeats=heard))
        self.assertEqual(len(bars), len(firsts))
        self.assertLess(np.abs(bars - firsts).max(), 1.5 / FPS)

    def test_nothing_and_bad_input(self):
        empty = casm.decode(np.full(500, -6.0), np.full(500, -6.0))
        self.assertEqual((len(empty[0]), len(empty[1])), (0, 0))
        self.assertEqual(len(casm.decode(np.zeros(0), np.zeros(0))[0]), 0)
        with self.assertRaises(ValueError):
            casm.decode(np.zeros(10), np.zeros(11))
        with self.assertRaises(ValueError):
            casm.decode(np.array([np.nan, 0.0]), np.zeros(2))


if __name__ == "__main__":
    unittest.main()
