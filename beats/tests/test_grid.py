import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import grid  # noqa: E402


def beats_at(bpm, seconds, start=0.5, jitter=0.0, quantum=0.02, seed=1):
    """Beats as Beat This! gives them: on a 20 ms grid, optionally a little off."""
    rng = random.Random(seed)
    period, out, t = 60.0 / bpm, [], start
    while t < seconds:
        v = t + rng.uniform(-jitter, jitter)
        out.append(round(v / quantum) * quantum if quantum else v)
        t += period
    return out


class TempoTest(unittest.TestCase):
    def test_a_steady_beat_reads_to_a_fraction_of_a_bpm_despite_the_20_ms_grid(self):
        for bpm in (87.0, 122.0, 128.0, 140.0, 174.0):
            t = grid.tempo(beats_at(bpm, 180))
            self.assertAlmostEqual(t["bpm"], bpm, delta=0.05, msg=bpm)
            self.assertGreater(t["steady"], 0.95)
            self.assertGreater(t["grid_share"], 0.95)

    def test_a_missed_beat_doesnt_bend_the_tempo(self):
        beats = beats_at(140, 120)
        del beats[40], beats[80]
        self.assertAlmostEqual(grid.tempo(beats)["bpm"], 140.0, delta=0.05)

    def test_a_live_drummer_reads_as_less_steady(self):
        t = grid.tempo(beats_at(100, 120, jitter=0.035, quantum=0))
        self.assertAlmostEqual(t["bpm"], 100.0, delta=0.5)
        self.assertLess(t["steady"], 0.9)
        self.assertLess(t["grid_share"], 0.95)

    def test_too_few_beats_give_no_tempo(self):
        self.assertIsNone(grid.tempo([1.0, 1.5, 2.0]))
        self.assertIsNone(grid.tempo([]))

    def test_each_end_is_read_on_its_own(self):
        beats = beats_at(120, 60) + [b + 60.0 for b in beats_at(140, 60, start=0.0)]
        result = grid.analyse(beats, beats[::4], 120.0)
        self.assertAlmostEqual(result["intro_bpm"], 120.0, delta=0.1)
        self.assertAlmostEqual(result["outro_bpm"], 140.0, delta=0.1)


class BarsTest(unittest.TestCase):
    def test_four_and_three_beats_a_bar(self):
        beats = beats_at(128, 60)
        self.assertEqual(grid.bars(beats, beats[::4]), (4, 1.0))
        waltz = beats_at(96, 60)
        per_bar, share = grid.bars(waltz, waltz[::3])
        self.assertEqual(per_bar, 3)
        self.assertGreater(share, 0.9)

    def test_downbeats_heard_in_the_middle_of_the_bar_too_dont_halve_it(self):
        beats = beats_at(124, 120, start=0.5)
        bars, halves = beats[1::4], beats[3::4]
        downbeats = sorted(bars + [b for i, b in enumerate(halves) if i % 4])  # three bars in four are cut in two
        self.assertEqual(grid.bars(beats, downbeats)[0], 2)
        result, clean = grid.analyse(beats, downbeats, 120.0), grid.analyse(beats, bars, 120.0)
        for field in ("beats_per_bar", "first_downbeat_ms", "phrase_first_ms", "phrase_count", "phrase_bars"):
            self.assertEqual(result[field], clean[field], field)
        self.assertEqual(result["beats_per_bar"], 4)

    def test_a_waltz_keeps_its_three(self):
        beats = beats_at(96, 120)
        self.assertEqual(grid.analyse(beats, beats[::3], 120.0)["beats_per_bar"], 3)

    def test_too_few_downbeats(self):
        self.assertEqual(grid.bars(beats_at(120, 10), [0.5]), (None, 0.0))

    def test_analyse_reports_the_first_downbeat_and_counts(self):
        beats = beats_at(140, 60, start=1.0)
        result = grid.analyse(beats, beats[1::4], 60.0)
        self.assertEqual(result["beats_per_bar"], 4)
        self.assertAlmostEqual(result["first_downbeat_ms"], beats[1] * 1000, delta=12)  # the even grid, not the 20 ms one
        self.assertEqual(result["beat_count"], len(beats))


class RelationTest(unittest.TestCase):
    def test_controls_misreading_is_four_thirds(self):
        # Siansa's log: the plugin read Control at 187.1 BPM, a trance track at about 140.
        self.assertEqual(grid.relation(187.1, 140.3), "4/3")
        self.assertEqual(grid.relation(140.3, 187.1), "3/4")

    def test_octaves_and_thirds(self):
        self.assertEqual(grid.relation(140, 70), "double")
        self.assertEqual(grid.relation(87, 174), "half")
        self.assertEqual(grid.relation(180, 120), "3/2")
        self.assertEqual(grid.relation(80, 120), "2/3")
        self.assertEqual(grid.relation(140.5, 140.0), "same")
        self.assertEqual(grid.relation(150, 128), "different")
        self.assertIsNone(grid.relation(None, 120))
        self.assertIsNone(grid.relation(0, 120))


class VerdictTest(unittest.TestCase):
    def test_control_matches_its_tag(self):
        result = {"bpm": 140.2, "intro_bpm": 140.3, "outro_bpm": 140.1, "steady": 0.98}
        texts = [t for _, t in grid.verdict(result, tag_bpm=140)]
        self.assertEqual(texts, ["Matches the BPM tag"])

    def test_a_tag_at_double(self):
        notes = dict((t, level) for level, t in grid.verdict({"bpm": 93.0, "steady": 0.99}, tag_bpm=186))
        self.assertEqual(notes, {"BPM tag 186 is double of this": "warn"})

    def test_genres_dont_make_notes(self):
        # Tags are partly guessed: a song at 87 is just 87, whatever its genre says.
        self.assertEqual(grid.verdict({"bpm": 87.0, "steady": 0.99}), [])

    def test_a_half_time_intro_is_noted_not_flagged(self):
        result = {"bpm": 174.0, "intro_bpm": 87.0, "intro_steady": 0.95, "outro_bpm": 174.1, "steady": 0.9}
        self.assertEqual(grid.verdict(result), [("info", "Starts at half time (87.0)")])

    def test_an_end_at_another_tempo_is_noted(self):
        result = {"bpm": 174.0, "intro_bpm": 140.0, "intro_steady": 0.95, "outro_bpm": None, "outro_steady": 0.3,
                  "steady": 0.9}
        notes = grid.verdict(result)
        self.assertIn(("info", "Starts at 140.0, not the song's 174.0"), notes)
        self.assertIn(("info", "Ends without a steady beat"), notes)

    def test_no_beat(self):
        self.assertEqual(grid.verdict({"bpm": None}), [("warn", "No steady beat found")])

    def test_unsteady_is_noted(self):
        self.assertIn(("info", "Tempo varies"), grid.verdict({"bpm": 100.0, "steady": 0.4}))


class MainTempoTest(unittest.TestCase):
    def test_a_breakdown_doesnt_drag_the_tempo_off(self):
        # As Control: 140 most of the way, with a slower stretch in the middle; one line through it all read 149.
        beats = beats_at(140, 120) + [120 + b for b in beats_at(100, 40, start=0.0)] + [160 + b for b in beats_at(140, 120, start=0.0)]
        result = grid.analyse(beats, beats[::4], 280.0)
        self.assertAlmostEqual(result["bpm"], 140.0, delta=0.3)
        self.assertGreater(result["main_share"], 0.8)
        self.assertGreater(abs(result["bpm_fit"] - 140.0), 1.0)

    def test_a_half_time_intro_doesnt_drag_the_tempo_off(self):
        beats = beats_at(87, 60) + [60 + b for b in beats_at(174, 240, start=0.0)]
        result = grid.analyse(beats, beats[::4], 300.0)
        self.assertAlmostEqual(result["bpm"], 174.0, delta=0.4)
        self.assertAlmostEqual(result["intro_bpm"], 87.0, delta=0.4)

    def test_a_steady_song_keeps_the_fine_reading(self):
        beats = beats_at(128, 240)
        result = grid.analyse(beats, beats[::4], 240.0)
        self.assertEqual(result["bpm"], result["bpm_fit"])
        self.assertAlmostEqual(result["main_share"], 1.0, places=2)

    def test_too_few_beats(self):
        self.assertEqual(grid.main_tempo([0.5, 1.0, 1.5]), (None, 0.0))


class SteadyGridTest(unittest.TestCase):
    def test_extra_beats_in_a_breakdown_dont_move_the_grid(self):
        # As Control at 57 s: the model hears beats between the beats in a breakdown.
        beats = beats_at(140, 200)
        noisy = beats + [b + 0.21 for b in beats if 60 < b < 75]
        steady = grid.steady_grid(noisy, beats[::4], 140.0)
        self.assertAlmostEqual(steady["bpm"], 140.0, delta=0.05)
        self.assertGreater(steady["on_grid"], 0.8)
        on = [b for b in steady["beats"] if 60 < b < 75]
        self.assertTrue(all(abs(b - min(beats, key=lambda x: abs(x - b))) < 0.015 for b in on))

    def test_bars_follow_the_vote_not_the_wandering_downbeats(self):
        # As 1111: most downbeats on beat 1 of 4, but some on beat 3 and some on any beat in a breakdown.
        beats = beats_at(174, 240)
        downs = beats[::4]
        wandering = downs[:20] + beats[82:140:2] + downs[35:]
        steady = grid.steady_grid(beats, wandering, 174.0)
        gaps = {round((b - a) * 174 / 60) for a, b in zip(steady["downbeats"], steady["downbeats"][1:])}
        self.assertEqual(gaps, {4})
        self.assertAlmostEqual(steady["downbeats"][0], downs[0], delta=0.015)
        self.assertLess(steady["bar_share"], 1.0)

    def test_bars_are_known_when_the_downbeats_agree_or_the_sound_says(self):
        """0.79: the most voted beat was taken whatever its share."""
        self.assertTrue(grid.bar_sure(0.75, 3))
        self.assertFalse(grid.bar_sure(0.74, 40))
        self.assertFalse(grid.bar_sure(1.0, 2))  # too few downbeats to say
        self.assertTrue(grid.bar_sure(0.3, 0, "changes"))  # the sound's changes say where the bars start
        self.assertTrue(grid.bar_sure(0.5, 10, "both"))
        beats = beats_at(128, 120)
        self.assertTrue(grid.steady_grid(beats, beats[::4], 128.0)["bar_sure"])
        # Downbeats on every beat of the bar in turn: a vote of a quarter each.
        self.assertFalse(grid.steady_grid(beats, beats[::5], 128.0)["bar_sure"])

    def test_bars_that_arent_known_arent_sent_to_the_app(self):
        beats = beats_at(128, 120)
        known = grid.analyse(beats, beats[::4], 121.0)["ends"]
        self.assertTrue(known["bar_sure"])
        self.assertIsNotNone(known["intro_bar_ms"])
        self.assertIsNotNone(known["outro_phrase_ms"])
        guessed = grid.analyse(beats, beats[::5], 121.0)["ends"]
        self.assertFalse(guessed["bar_sure"])
        for key in ("intro_bar_ms", "outro_bar_ms", "intro_phrase_ms", "outro_phrase_ms", "intro_phrase_bars", "outro_phrase_bars"):
            self.assertIsNone(guessed[key], key)
        # Its beat and tempo are sent as before: it's still beat-matched.
        self.assertEqual((guessed["intro_bpm"], guessed["intro_beat_ms"]), (known["intro_bpm"], known["intro_beat_ms"]))

    def test_the_grid_carries_on_through_a_beatless_intro(self):
        beats = [12.0 + b for b in beats_at(128, 180, start=0.0)]
        steady = grid.steady_grid(beats, beats[::4], 128.0)
        self.assertAlmostEqual(steady["beats"][0], beats[0], delta=0.015)

    def test_a_tempo_reading_a_fraction_off_still_gets_the_grid(self):
        # As Quema Quema (174.44) and Control (140.35): the song's tempo reading a little off its real one, which
        # left a 5-minute song without a grid in 0.5.0.
        rng = random.Random(4)
        for true, reading in ((174.0, 174.44), (140.0, 140.35), (175.0, 175.6)):
            period = 60.0 / true
            beats = sorted(round((i * period + rng.uniform(-0.01, 0.01)) / 0.02) * 0.02
                           for i in range(int(300 / period)) if rng.random() > 0.03)
            beats = sorted(beats + [b + period / 2 for b in beats if 40 < b < 60])  # a breakdown's extra beats
            steady = grid.steady_grid(beats, beats[::4], reading)
            self.assertIsNotNone(steady, reading)
            self.assertAlmostEqual(steady["bpm"], true, delta=0.02)
            self.assertGreater(steady["on_grid"], 0.9)

    def test_no_grid_for_a_song_that_changes_tempo_halfway(self):
        beats = beats_at(120, 150) + [150 + b for b in beats_at(150, 150, start=0.0)]
        self.assertIsNone(grid.steady_grid(beats, beats[::4], 120.0))

    def test_no_grid_for_a_song_that_changes_tempo(self):
        beats = beats_at(120, 100) + [100 + b for b in beats_at(150, 120, start=0.0)]
        self.assertIsNone(grid.steady_grid(beats, beats[::4], 120.0))

    def test_a_song_that_changes_tempo_gets_each_ends_own_grid(self):
        """0.75: no grid for the song, but each end holds one tempo for its 30 seconds, and is blended there."""
        beats = beats_at(120, 100) + [100 + b for b in beats_at(150, 120, start=0.0)]
        result = grid.analyse(beats, beats[::4], 220.0)
        self.assertIsNone(result["grid_bpm"])
        ends = result["ends"]
        self.assertTrue(ends["end_grids"])
        self.assertAlmostEqual(ends["intro_bpm"], 120.0, delta=0.2)
        self.assertAlmostEqual(ends["outro_bpm"], 150.0, delta=0.2)
        self.assertAlmostEqual(ends["intro_beat_ms"], 500.0, delta=30)
        self.assertGreater(ends["intro_steady"], 0.9)
        self.assertGreater(ends["outro_rhythm"], 0.9)
        self.assertIsNotNone(ends["intro_bar_ms"])
        self.assertIsNone(ends["intro_phrase_ms"])

    def test_no_end_grids_without_a_beat_at_either_end(self):
        rng = random.Random(4)
        scattered = sorted(rng.uniform(0, 200) for _ in range(300))
        self.assertIsNone(grid.end_grids(scattered, scattered[::4], 200.0))

    def test_an_end_without_a_steady_beat_has_no_tempo(self):
        rng = random.Random(3)
        scattered = sorted(rng.uniform(0, 30) for _ in range(60))  # as 1111's outro, read at 365
        self.assertIsNone(grid.end_tempo(scattered, 0, 30)[0])
        self.assertAlmostEqual(grid.end_tempo(beats_at(174, 30), 0, 30)[0], 174.0, delta=0.5)

    def test_analyse_gives_the_grids_bars(self):
        beats = beats_at(140, 200)
        result = grid.analyse(beats + [b + 0.21 for b in beats if 60 < b < 75], beats[2::4], 200.0)
        self.assertEqual(result["beats_per_bar"], 4)
        self.assertAlmostEqual(result["first_downbeat_ms"], beats[2] * 1000, delta=15)
        self.assertAlmostEqual(result["grid_bpm"], 140.0, delta=0.05)


def drifting(start_bpm, end_bpm, seconds, quantum=0.02, jitter=0.004, seed=3, steps=None):
    """Beats of a track off a mixed CD: its tempo creeps from ``start_bpm`` to ``end_bpm`` (the DJ riding the
    pitch), or jumps between ``steps`` [(seconds, bpm)], heard on the model's 20 ms grid with a little jitter."""
    rng = random.Random(seed)
    t, out = 0.4, []
    while t < seconds:
        if steps:
            bpm = [b for at, b in steps if at <= t][-1]
        else:
            bpm = start_bpm + (end_bpm - start_bpm) * t / seconds
        out.append(round((t + rng.uniform(-jitter, jitter)) / quantum) * quantum)
        t += 60.0 / bpm
    return out


class FollowingGridTest(unittest.TestCase):
    """Tracks off mixed CDs: steady as a drum machine, but the DJ rode the pitch (a fifth of the electronic songs
    had no grid before 0.15.0, with Rojo, Symbols and Fiyaa from real bad blends among them)."""

    def test_a_creeping_tempo_gets_a_grid_that_follows_it(self):
        beats = drifting(123.4, 124.0, 300)
        self.assertIsNone(grid.steady_grid(beats, beats[::4], 123.7))
        result = grid.analyse(beats, beats[::4], 300.0)
        self.assertGreater(result["on_grid"], 0.95)
        self.assertAlmostEqual(result["grid_drift"], 0.005, delta=0.002)
        ends = result["ends"]
        self.assertIsNotNone(ends)
        # Each end at the tempo it plays there, so the next song is matched to the outro as it really goes.
        self.assertAlmostEqual(ends["intro_bpm"], 123.45, delta=0.1)
        self.assertAlmostEqual(ends["outro_bpm"], 123.95, delta=0.1)
        self.assertGreater(ends["outro_steady"], 0.95)
        self.assertGreater(ends["outro_rhythm"], 0.95)
        # Every grid beat within a model step (20 ms) of a heard beat: the grid really is on the beat.
        grid_beats = grid.following_grid(beats, beats[::4], 123.7)["beats"]
        for b in beats[20:-20]:
            self.assertLess(min(abs(b - g) for g in grid_beats), 0.025)

    def test_a_pitch_nudged_in_steps(self):
        beats = drifting(0, 0, 280, steps=[(0, 125.0), (90, 125.6), (190, 125.2)])
        result = grid.analyse(beats, beats[::4], 280.0)
        self.assertGreater(result["on_grid"], 0.9)
        self.assertAlmostEqual(result["ends"]["outro_bpm"], 125.2, delta=0.15)

    def test_a_real_tempo_change_gets_no_grid(self):
        beats = drifting(118, 134, 300)  # 13 %: a song that speeds up, not a DJ's drift
        self.assertIsNone(grid.following_grid(beats, beats[::4], 126))
        self.assertIsNone(grid.analyse(beats, beats[::4], 300.0)["on_grid"])

    def test_a_steady_song_keeps_its_even_grid(self):
        beats = beats_at(128, 240)
        result = grid.analyse(beats, beats[::4], 240.0)
        self.assertEqual(result["grid_drift"], 0.0)
        self.assertEqual(result["ends"]["intro_bpm"], result["ends"]["outro_bpm"])

    def test_loose_beats_get_no_grid(self):
        # A live band: every beat ±60 ms off.
        beats = drifting(120, 121, 240, jitter=0.06, seed=9)
        self.assertIsNone(grid.following_grid(beats, beats[::4], 120.5))


class BeatlessOutroTest(unittest.TestCase):
    def test_the_beat_stopping_is_sent_only_before_a_beatless_outro(self):
        beats = beats_at(128, 200)
        steady = grid.steady_grid(beats, beats[::4], 128.0)
        # The beat to the end, but for the last few seconds of a fade-out: not a beatless outro.
        self.assertIsNone(grid.app_ends(steady, beats, beats[-1] + 8.0)["beats_until_ms"])
        # 30 seconds of pads after the last beat: one.
        ends = grid.app_ends(steady, beats, beats[-1] + 30.0)
        self.assertAlmostEqual(ends["beats_until_ms"], beats[-1] * 1000, delta=1)


class CurveTest(unittest.TestCase):
    def test_the_curve_follows_a_tempo_change_and_stays_small(self):
        beats = beats_at(120, 300) + [b + 300.0 for b in beats_at(140, 300, start=0.0)]
        curve = grid.tempo_curve(beats, points=200)
        self.assertLessEqual(len(curve), 200)
        self.assertAlmostEqual(curve[5][1], 120.0, delta=1.5)
        self.assertAlmostEqual(curve[-5][1], 140.0, delta=1.5)
        self.assertEqual(grid.tempo_curve([1.0, 2.0]), [])


class BarsThroughout(unittest.TestCase):
    """The bars vocals are marked on for a song with no grid of its own (1.12)."""

    @staticmethod
    def song(*parts):
        """The beats and the bars of 4 of a song of ``parts``, each ``(bpm, bars)``, and where it ends."""
        beats, at = [], 0.0
        for bpm, bars in parts:
            beats += [at + i * 60 / bpm for i in range(bars * 4)]
            at += bars * 240 / bpm
        return beats, beats[::4], at

    def close(self, lines, expected):
        self.assertEqual(len(lines), len(expected), lines)
        for line, other in zip(lines, expected):
            self.assertAlmostEqual(line, other, places=6)

    def test_stretches_without_a_downbeat_are_split_into_bars(self):
        downs = [10.0, 12.0, 14.0, 16.0, 26.1, 28.1]
        beats = [10.0 + i * 0.5 for i in range(13)] + [26.1 + i * 0.5 for i in range(5)]
        lines = grid.bars_throughout(beats, downs, 33.0)
        self.assertEqual((lines[0], lines[-1]), (0.0, 33.0))
        self.assertTrue(set(downs) <= set(lines))
        self.assertTrue(all(1.0 <= b - a <= 3.0 for a, b in zip(lines, lines[1:])), lines)
        strays = sorted([*beats, 18.0, 21.0, 24.0])  # a few beats heard in the break say nothing of its tempo
        self.assertEqual(grid.bars_throughout(strays, downs, 33.0), lines)

    def test_the_songs_end_closes_the_last_bar_however_short(self):
        beats = [i * 0.5 for i in range(13)]
        self.assertEqual(grid.bars_throughout(beats, [0.0, 2.0, 4.0, 6.0], 6.5), [0.0, 2.0, 4.0, 6.0, 6.5])
        later = [b + 0.3 for b in beats]
        self.assertEqual(grid.bars_throughout(later, [0.3, 2.3, 4.3, 6.3], 6.3), [0.0, 2.3, 4.3, 6.3])

    def test_bars_heard_as_two_beats_are_counted_in_fours(self):
        beats = [i * 0.5 for i in range(48)]
        heard = [float(i) for i in range(17)] + [18.0, 20.0, 21.0, 22.0]  # 120 BPM: a line every 2 beats, or every 4
        self.assertEqual(grid.bars_throughout(beats, heard, 24.0, 2), [float(i) for i in range(0, 25, 2)])
        self.assertEqual(len(grid.bars_throughout(beats[:33], heard[:17], 16.0)), 17)

    def test_a_song_that_changes_tempo_keeps_the_bars_of_each_part(self):
        for parts in ([(90, 54), (171, 110)], [(90, 12), (200, 3), (90, 12), (200, 40), (140, 40)]):
            beats, downs, end = self.song(*parts)
            self.close(grid.bars_throughout(beats, downs, end), [*downs, end])

    def test_bars_whose_downbeats_were_missed_in_a_row_are_found(self):
        beats, downs, end = self.song((100, 20), (150, 40))
        heard = downs[:30:2] + downs[30:40:3] + downs[42:]  # one in two, then one in three, for a while
        for per_bar in (4, 2):
            self.close(grid.bars_throughout(beats, heard, end, per_bar), [*downs, end])

    def test_a_long_stretch_gets_the_right_number_of_bars_from_rounded_beats(self):
        beats, downs, end = self.song((110, 50), (130, 40), (174, 150))
        beats, downs = [[round(t / 0.02) * 0.02 for t in heard] for heard in (beats, downs)]  # as the model gives them
        self.assertEqual(len(grid.bars_throughout(beats, downs[:100] + downs[140:], end)), len(downs) + 1)

    def test_a_stretch_without_downbeats_across_a_change_of_tempo_has_the_right_number_of_bars(self):
        for parts, missed in (([(60, 20), (120, 20)], (19, 22)), ([(90, 30), (130, 32)], (29, 32)),
                              ([(160, 19), (100, 43), (156, 55)], (10, 26))):
            beats, downs, end = self.song(*parts)
            beats, downs = [[round(t / 0.02) * 0.02 for t in heard] for heard in (beats, downs)]
            lines = grid.bars_throughout(beats, downs[:missed[0]] + downs[missed[1]:], end)
            self.assertEqual(len(lines), len(downs) + 1, parts)
            for line, down in zip(lines, downs):  # each where the beats put it, not evenly apart
                self.assertAlmostEqual(line, down, delta=0.1, msg=parts)

    def test_beats_missed_or_heard_twice_change_nothing(self):
        beats, downs, end = self.song((100, 30), (140, 30))
        heard = [b for i, b in enumerate(beats) if i % 7 != 3] + [b + 0.2 for b in beats[41::9]]
        self.close(grid.bars_throughout(heard, downs[:10] + downs[18:], end), [*downs, end])

    def test_a_slow_beat_missed_in_a_gap_that_gets_faster_adds_no_bar(self):
        beats, downs, end = self.song((50, 20), (137, 40))
        for missed in (20, 21, 50):
            heard = beats[:missed] + beats[missed + 1:]
            self.assertEqual(len(grid.bars_throughout(heard, downs[:3] + downs[55:], end)), len(downs) + 1, missed)

    def test_a_beat_missed_where_the_tempo_changes_adds_or_takes_no_bar(self):
        for parts in (((140, 20), (40, 40)), ((40, 20), (140, 40)), ((70, 20), (160, 40)), ((160, 20), (70, 40))):
            beats, downs, end = self.song(*parts)
            for missed in range(77, 84):
                heard = beats[:missed] + beats[missed + 1:]
                for step in (None, 0.02):  # as they are, and as the model gives them
                    given = [[round(t / step) * step if step else t for t in some] for some in (heard, downs[:3] + downs[55:])]
                    self.assertEqual(len(grid.bars_throughout(*given, end)), len(downs) + 1, (parts, missed, step))

    def test_a_beat_too_many_at_a_change_of_tempo_splits_no_bar(self):
        beats, downs, end = self.song((40, 30), (140, 30), (50, 30))
        beats, downs = [[round(t / 0.02) * 0.02 for t in heard] for heard in (beats, downs)]
        for extra in (177.16, 180.2, 231.0, 231.9):
            self.close(grid.bars_throughout([*beats, extra], downs, end), [*downs, end])

    def test_a_stray_beat_at_the_very_start_or_end_is_no_tempo_of_its_own(self):
        beats, downs, end = self.song((100, 30))
        for strays in ((0.08, 0.16), (end - 0.5, end - 0.45, end - 0.4)):
            self.close(grid.bars_throughout(sorted([*beats, *strays]), downs, end), [*downs, end])

    def test_a_very_slow_song_has_bars(self):
        beats, downs, end = self.song((32, 30), (38, 30))
        self.close(grid.bars_throughout(beats, downs, end), [*downs, end])

    def test_only_the_part_heard_in_bars_of_two_is_put_together(self):
        beats, downs, end = self.song((120, 40), (100, 33))
        self.close(grid.bars_throughout(beats, beats[:160:2] + beats[160::4], end, 2), [*downs, end])

    def test_too_few_downbeats_give_none(self):
        self.assertEqual(grid.bars_throughout([1.0, 1.5, 2.0], [1.0, 3.0], 60.0), [])
        self.assertEqual(grid.bars_throughout([], [1.0, 3.0, 5.0], 60.0), [])


if __name__ == "__main__":
    unittest.main()
