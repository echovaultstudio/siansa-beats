"""Where a song's vocals are, bar by bar (beats/vocals.py, 0.60): what counts as sung, the bars and ends the app
blends by, which songs are separated, and the fields the app gets."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import vocals as V  # noqa: E402
from beats.store import Store  # noqa: E402

F = V.FRAME_SECONDS


def flags(*spans, seconds):
    """Sung frames from (from, to) seconds spans, over ``seconds``."""
    out = np.zeros(int(round(seconds / F)), dtype=bool)
    for a, b in spans:
        out[int(round(a / F)):int(round(b / F))] = True
    return out


class WhatCountsAsSung(unittest.TestCase):
    def test_loud_vocals_count_quiet_bleed_and_reverb_do_not(self):
        mix = np.full(100, 0.3)
        vocal = np.full(100, 0.0005)  # -66 dB: bleed
        vocal[20:60] = 0.15  # -16 dB: singing
        vocal[60:64] = 0.004  # a reverb tail, 31 dB under the singing
        sung = V.activity(vocal, mix)
        self.assertTrue(sung[20:60].all())
        self.assertFalse(sung[:20].any() or sung[64:].any())
        self.assertFalse(sung[61:64].any())

    def test_a_song_without_vocals_has_none(self):
        self.assertFalse(V.activity(np.full(50, 0.003), np.full(50, 0.3)).any())  # -50 dB at its loudest
        self.assertEqual(V.activity([], []).size, 0)

    def test_vocals_drowned_by_the_music_do_not_count(self):
        vocal = np.full(40, 0.05)
        mix = np.full(40, 0.05)
        mix[10:20] = 1.0  # the vocals a fortieth of the energy there
        sung = V.activity(vocal, mix)
        self.assertFalse(sung[10:20].any())
        self.assertTrue(sung[:10].all())

    def test_breaths_are_filled_and_blips_dropped(self):
        mix, vocal = np.full(100, 0.3), np.full(100, 1e-5)
        vocal[10:30] = vocal[34:50] = 0.2  # a 0.4 s breath between two lines
        vocal[80:82] = 0.2  # a 0.2 s blip
        sung = V.activity(vocal, mix)
        self.assertTrue(sung[10:50].all())
        self.assertFalse(sung[80:82].any())


class Bars(unittest.TestCase):
    """A 120 BPM song (2 s bars) of 200 s, its ends heard 0–96 s and 104–200 s."""

    DOWNS = [i * 2.0 for i in range(101)]

    def parts(self, intro_spans, outro_spans):
        return [(0.0, flags(*intro_spans, seconds=96)), (104.0, flags(*[(a - 104, b - 104) for a, b in outro_spans], seconds=96))]

    def test_the_ends_vocal_free_bars_and_sections(self):
        # Locks at 4 s and 196 s; vocals from 20 s (bar 10) to 50 s, and in the outro until 180 s.
        s = V.summary(self.parts([(20.3, 50)], [(120, 180.2)]), self.DOWNS, 4.0, 196.0)
        self.assertEqual(s["intro_vocal_ms"], 20000)
        self.assertEqual(s["intro_vocal_free_bars"], 8)  # 4 s to 20 s
        self.assertEqual(s["outro_vocal_ms"], 180000)  # 180.2 s: a tenth of a bar isn't a quarter of it
        self.assertEqual(s["outro_vocal_free_bars"], 8)  # 180 s to 196 s
        self.assertEqual(s["vocal_sections_ms"], [[20000, 50000], [120000, 180000]])
        self.assertEqual(s["vocal_heard_ms"], [[0, 96000], [104000, 200000]])

    def test_an_instrumental_end_has_at_least_the_bars_heard(self):
        s = V.summary(self.parts([], [(110, 150)]), self.DOWNS, 4.0, 196.0)
        self.assertIsNone(s["intro_vocal_ms"])
        self.assertEqual(s["intro_vocal_free_bars"], 46)  # 4 s to 96 s, all heard without a singer
        self.assertEqual(s["outro_vocal_free_bars"], 23)  # 150 s to 196 s

    def test_vocals_before_the_lock_or_past_it(self):
        # Singing over the lock: no free bars at that end.
        s = V.summary(self.parts([(0, 30)], [(150, 200)]), self.DOWNS, 4.0, 196.0)
        self.assertEqual((s["intro_vocal_free_bars"], s["intro_vocal_ms"]), (0, 4000))
        self.assertEqual((s["outro_vocal_free_bars"], s["outro_vocal_ms"]), (0, 196000))

    def test_a_short_song_heard_whole(self):
        downs = [i * 2.0 for i in range(61)]
        s = V.summary([(0.0, flags((40, 60), seconds=120))], downs, None, None)
        self.assertEqual((s["intro_vocal_ms"], s["outro_vocal_ms"]), (40000, 60000))
        self.assertEqual((s["intro_vocal_free_bars"], s["outro_vocal_free_bars"]), (20, 30))
        self.assertIsNone(V.summary([(0.0, flags(seconds=10))], [0.0], None, None))

    def test_bars_of_different_lengths_are_counted_as_they_are(self):
        """1.12: 50 bars at 120 BPM, then faster ones: 40 bars before the first vocals, not 57."""
        fast = 240.0 / 171.0
        downs = [i * 2.0 for i in range(51)] + [100.0 + i * fast for i in range(1, 51)]
        flags = np.zeros(int(downs[-1] / F) + 1, dtype=bool)
        flags[int(80 / F):int(100 / F)] = True
        found = V.summary([(0.0, flags)], downs, None, None)
        self.assertEqual((found["intro_vocal_free_bars"], found["outro_vocal_free_bars"]), (40, 50))

    def test_singing_up_to_the_end_of_a_song_that_ends_within_a_frame(self):
        flags = np.zeros(1800, dtype=bool)  # 180.07 s: the last 0.07 s isn't a whole frame
        flags[1700:] = True
        found = V.summary([(0.0, flags)], [i * 2.0 for i in range(90)] + [180.07], None, None)
        self.assertEqual(found["outro_vocal_ms"], 180070)

    def test_the_ends_separated(self):
        self.assertEqual(V.windows(180.0), [(0.0, 180.0)])
        self.assertEqual(V.windows(300.0), [(0.0, V.END_SECONDS), (300.0 - V.END_SECONDS, V.END_SECONDS)])


class FakeSeparator:
    available, model = True, None

    def __init__(self, vocal_rms):
        self.vocal_rms, self.calls = vocal_rms, []

    def vocals(self, stereo):
        self.calls.append(stereo.shape)
        n = stereo.shape[1] // int(V.RATE * F)
        return self.vocal_rms[:n], np.full(n, 0.3)


class Finder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(os.path.join(self.tmp, "beats.db"))
        self.addCleanup(self.store.close)
        self.store.db.execute("CREATE TABLE IF NOT EXISTS traits (song_id TEXT PRIMARY KEY, voice REAL)")
        for i, voice in (("sung", 0.9), ("instr", 0.01), ("unscored", None)):
            self.store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', 1)", (i,))
            if voice is not None:
                self.store.db.execute("INSERT INTO traits VALUES (?, ?)", (i, voice))
        self.store.db.commit()
        vocal = np.full(300, 1e-5)
        vocal[100:200] = 0.2  # sung from 10 s to 20 s
        self.separator = FakeSeparator(vocal)
        self.downloaded = []
        self.finder = V.Vocals(self.store, self.separator, self.download, self.grid,
                               lambda ids: {r["song_id"]: r["voice"] for r in self.store._rows("SELECT * FROM traits")},
                               lambda: False, self.tmp)
        self.store.set_setting(V.ON_SETTING, "1")  # switched on (0.61: off until someone does)
        self.finder_decode = V.decode
        V.decode = lambda path, start, seconds: np.zeros((2, int(seconds * V.RATE)), np.float32)
        self.addCleanup(setattr, V, "decode", self.finder_decode)

    def download(self, song_id, path):
        self.downloaded.append(song_id)
        return 1

    def grid(self, song_id):
        return [i * 2.0 for i in range(16)], 0.0, 30.0, 30.0

    def test_only_songs_with_vocals_are_separated_when_ticked(self):
        self.assertTrue(self.finder.only_sung())  # ticked by default
        self.assertEqual(sorted(self.store.without_vocals(V.VERSION, need_voice=True)), ["instr", "sung"])
        self.assertEqual(self.finder.one("instr"), "none")
        self.assertEqual(self.downloaded, [])  # not read at all
        self.assertEqual(self.finder.one("unscored"), "waiting")
        self.assertEqual(self.finder.one("sung"), "separated")
        self.assertEqual(self.downloaded, ["sung"])
        fields = V.fields(self.store.vocals(["sung"])["sung"])
        self.assertEqual(fields["vocals"], "separated")
        self.assertEqual((fields["intro_vocal_ms"], fields["outro_vocal_ms"]), (10000, 20000))
        self.assertEqual(fields["intro_vocal_free_bars"], 5)
        self.assertEqual(V.fields(self.store.vocals(["instr"])["instr"]), {"vocals": "none"})
        self.assertEqual(self.store.vocal_counts(V.VERSION), {"separated": 1, "none": 1, "failed": 0, "waiting": 1})

    def test_a_song_kept_as_instrumental_that_counts_as_sung_now_is_waiting(self):
        self.store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES ('edge', 'done', 1)")
        self.store.db.execute("INSERT INTO traits VALUES ('edge', 0.2)")
        self.store.save_vocals("edge", "none", None, V.VERSION)
        before = self.store.vocal_counts(V.VERSION)
        counts = self.store.vocal_counts(V.VERSION, sung=V.SUNG)
        self.assertEqual((counts["none"], counts["waiting"]), (before["none"] - 1, before["waiting"] + 1))

    def test_unticked_every_song_is_separated_also_those_kept_as_instrumental(self):
        self.finder.one("instr")
        self.finder.set_only_sung(False)
        self.assertFalse(self.finder.only_sung())
        self.assertIn("instr", self.store.without_vocals(V.VERSION, again_none=True))
        self.assertEqual(self.finder.one("instr"), "separated")
        self.assertEqual(self.finder.one("unscored"), "separated")
        self.assertEqual(self.store.vocal_counts(V.VERSION)["waiting"], 1)  # "sung" not done yet

    def test_a_song_with_a_little_singing_is_separated_also_one_kept_as_instrumental_before(self):
        """1.10: left out under 0.3 before, now only when the model is all but sure there's no voice."""
        for i, share in (("little", 0.2), ("edge", V.SUNG)):
            self.store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', 1)", (i,))
            self.store.db.execute("INSERT INTO traits VALUES (?, ?)", (i, share))
            self.store.save_vocals(i, "none", None, V.VERSION)  # as 1.9 kept it
        self.finder.one("instr")
        self.finder.one("sung")
        self.downloaded.clear()
        while self.finder.turn() not in (60, V.STUCK_REST):
            pass
        self.assertEqual(sorted(self.downloaded), ["edge", "little"], "each once, and not the instrumental one")
        self.assertEqual(self.store.vocals(["little"])["little"]["how"], "separated")
        self.assertEqual(self.store.vocals(["instr"])["instr"]["how"], "none")

    def test_a_song_kept_before_is_asked_for_by_the_score_it_is_judged_by(self):
        """The score is judged to three places: 0.0499 counts as 0.05, for a song kept as instrumental before too."""
        for i, share in (("under", 0.0494), ("rounded", 0.0499), ("at", 0.05)):
            self.store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', 1)", (i,))
            self.store.db.execute("INSERT INTO traits VALUES (?, ?)", (i, share))
            self.store.save_vocals(i, "none", None, V.VERSION)
        self.finder.voice = lambda ids: {r["song_id"]: round(r["voice"], 3) for r in self.store._rows("SELECT * FROM traits")}
        asked = self.store.without_vocals(V.VERSION, need_voice=True, sung=V.SUNG)
        for i, how in (("under", "none"), ("rounded", "separated"), ("at", "separated")):
            self.assertEqual(i in asked, how == "separated", i)
            self.assertEqual(self.finder.one(i), how, i)

    def test_without_the_voice_model_every_song_is_separated(self):
        self.finder.voice_known = lambda: False
        self.assertEqual(self.finder.one("instr"), "separated")

    def test_a_song_that_cant_be_read_is_kept_as_failed(self):
        def broken(song_id, path):
            raise RuntimeError("the server is away")
        self.finder.download = broken
        self.assertEqual(self.finder.one("sung"), "failed")
        self.assertIsNone(V.fields(self.store.vocals(["sung"])["sung"]))
        self.assertNotIn("sung", self.store.without_vocals(V.VERSION))  # not tried again and again
        self.assertEqual(self.finder.status()["failed"], 1)

    def test_a_library_left_out_of_vocals_is_not_separated(self):
        """0.60: a library's Vocals pill: its songs aren't separated, nor counted."""
        self.store.db.execute("INSERT INTO links VALUES ('main', 'i-sung', 'sung', 'podcasts')")
        self.store.db.commit()
        self.store.set_skips("main", "podcasts", ["vocals"])
        self.assertNotIn("sung", self.store.without_vocals(V.VERSION, need_voice=True))
        self.assertEqual(sum(self.store.vocal_counts(V.VERSION).values()), 2)
        self.assertEqual(self.finder.status(fresh=True)["waiting"], 2)
        self.store.set_skips("main", "podcasts", [])
        self.assertIn("sung", self.store.without_vocals(V.VERSION, need_voice=True))

    def test_vocals_again_keeps_what_is_known_until_each_song_is_done(self):
        """0.60.2: Start over › Vocals again."""
        self.finder.one("sung")
        self.finder.one("instr")
        self.finder.download = lambda song_id, path: (_ for _ in ()).throw(RuntimeError("away"))
        self.finder.set_only_sung(False)
        self.assertEqual(self.finder.one("unscored"), "failed")
        self.assertEqual(self.store.vocals_again(), 3)
        self.assertEqual(self.store.vocal_counts(V.VERSION), {"separated": 0, "none": 0, "failed": 0, "waiting": 3})
        self.assertEqual(V.fields(self.store.vocals(["sung"])["sung"])["intro_vocal_ms"], 10000)  # still in use
        self.assertIsNone(self.store.vocals(["unscored"])["unscored"]["error"])
        self.assertEqual(sorted(self.store.without_vocals(V.VERSION)), ["instr", "sung", "unscored"])  # the failed one too

    def test_only_vocals_runs_while_the_rest_waits_and_hands_back_when_done(self):
        """0.60.2: the vocals can be started by themselves."""
        rest_busy = [True]
        handed_back = []
        self.finder.busy = lambda: rest_busy[0] and not self.finder.alone
        self.finder.done_alone = lambda: handed_back.append(True)
        self.assertEqual(self.finder.turn(), 5.0)
        self.assertEqual(self.downloaded, [])  # waits for the rest
        self.finder.run_alone()
        self.assertTrue(self.finder.status()["alone"])
        self.finder.turn()
        self.assertEqual(self.downloaded, ["sung"])  # the instrumental one isn't read; the unscored one waits
        self.assertEqual(handed_back, [])
        self.assertEqual(self.finder.turn(), 60)  # nothing left that can be done
        self.assertEqual(handed_back, [True])
        self.assertFalse(self.finder.alone)

    def test_a_song_asked_for_isnt_missed_by_the_songs_stepped_past(self):
        self.finder._past = 20
        with mock.patch.object(self.store, "without_vocals", return_value=[]) as listed:
            self.finder.look_from_the_top()
            self.finder.turn()
            self.finder._past = 20
            self.finder.turn()
        self.assertEqual([call.kwargs["offset"] for call in listed.call_args_list], [0, 20])

    def test_a_song_asked_for_while_another_is_done_is_next(self):
        done = []

        def one(song_id):
            done.append(song_id)
            if song_id == "a":
                self.finder.look_from_the_top()
            return "separated"

        with mock.patch.object(self.store, "without_vocals", side_effect=[["a", "b"], ["c", "b"]]), \
                mock.patch.object(self.finder, "one", one):
            self.finder.turn()
            self.finder.turn()
        self.assertEqual(done, ["a", "c", "b"])

    def test_songs_that_cant_be_done_yet_are_stepped_past(self):
        """0.60.3: nothing was separated. Songs at the head of the list that can't be done yet (their
        beats not known here) no longer hold up the ones after them; the list starts from the top again at its end."""
        for i in range(25):
            self.store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', 9)", (f"new{i}",))
            self.store.db.execute("INSERT INTO traits VALUES (?, 0.9)", (f"new{i}",))
        self.store.db.commit()
        self.finder.grid = lambda song_id: None if song_id.startswith("new") else self.grid(song_id)
        self.finder.turn()  # the 20 newest: none can be done
        self.assertEqual((self.finder.state, self.finder.status()["stepped_past"]), ("working", 20))
        self.finder.turn()  # the 5 newest left, then the songs that can
        self.finder.turn()
        self.assertIn("sung", self.downloaded)
        while self.finder.turn() != 60:
            pass
        self.assertEqual(self.finder.status()["stepped_past"], 0)  # from the top again next time

    def test_it_is_off_until_switched_on(self):
        """0.61: optional, with a warning that it's slow; off until switched on, also where vocals
        were found before (those stay in use)."""
        self.store.db.execute("DELETE FROM settings WHERE key = ?", (V.ON_SETTING,))
        self.store.db.commit()
        self.assertEqual((self.finder.on(), self.finder.chosen()), (False, False))
        self.assertEqual(self.finder.turn(), 60)
        self.assertEqual((self.finder.state, self.downloaded), ("switched off", []))
        self.assertEqual(self.finder.status(fresh=True)["on"], False)
        self.finder.set_on(True)
        self.assertEqual((self.finder.on(), self.finder.chosen()), (True, True))
        self.finder.turn()
        self.assertEqual(self.downloaded, ["sung"])
        self.finder.set_on(False)
        self.assertEqual((self.finder.on(), self.finder.chosen()), (False, True))  # chosen: the start step is done
        self.assertEqual(V.fields(self.store.vocals(["sung"])["sung"])["vocals"], "separated")  # still in use

    def test_switching_off_ends_only_vocals_and_hands_back(self):
        handed_back = []
        self.finder.done_alone = lambda: handed_back.append(True)
        self.finder.run_alone()
        self.finder.set_on(False)
        self.assertEqual((self.finder.alone, handed_back), (False, [True]))

    def test_how_long_a_song_takes_against_the_rest_of_the_analysis(self):
        """0.61: the warning beside the switch, in this machine's own numbers (the medians of the latest songs)."""
        self.assertEqual(self.store.median_seconds(), {"vocal_seconds": None, "analysis_seconds": None})
        for i, (secs, took) in enumerate(((30.0, 4.0), (50.0, 6.0), (40.0, 100.0))):
            self.store.db.execute("INSERT INTO jobs (song_id, state, started_at, finished_at) VALUES (?, 'done', ?, ?)",
                                  (f"t{i}", 1000.0 + i, 1000.0 + i + took))
            self.store.save_vocals(f"t{i}", "separated", {}, V.VERSION, seconds=secs)
        self.store.save_vocals("t9", "none", None, V.VERSION)  # instrumental: no time to count
        self.store.db.commit()
        self.assertEqual(self.store.median_seconds(), {"vocal_seconds": 40.0, "analysis_seconds": 6.0})
        status = self.finder.status(fresh=True)
        self.assertEqual((status["vocal_seconds"], status["analysis_seconds"]), (40.0, 6.0))

    def test_when_only_songs_it_cant_do_are_left_it_is_done(self):
        """0.61.1: songs that were done were still reported as being looked for (46 to go that never
        go). A whole round over the list with none done: all done, those counted apart, and a longer rest."""
        while self.finder.turn() not in (60, V.STUCK_REST):
            pass
        for i in range(3):
            self.store.db.execute("INSERT INTO jobs (song_id, state, finished_at) VALUES (?, 'done', 9)", (f"new{i}",))
            self.store.db.execute("INSERT INTO traits VALUES (?, 0.9)", (f"new{i}",))
        self.store.db.commit()
        self.finder.grid = lambda song_id: None if song_id.startswith("new") else self.grid(song_id)
        self.finder._moved = 0
        rests = [self.finder.turn(), self.finder.turn()]
        self.assertEqual(rests[-1], V.STUCK_REST)
        status = self.finder.status(fresh=True)
        # All done: every song still waiting by the counts (these, and one with no voice score) can't be yet, and the
        # page takes them off what's to go.
        self.assertEqual(status["state"], "all done")
        self.assertEqual(status["stuck"], status["waiting"])
        self.finder.turn()  # looking again later: still counted apart, so the page doesn't say it's looking
        self.assertEqual(self.finder.status()["stuck"], 3)

    def test_it_says_when_it_waits_for_the_rest(self):
        self.finder.busy = lambda: True
        self.finder.turn()
        self.assertEqual(self.finder.status()["state"], "waits for the rest of the analysis")

    def test_the_song_being_worked_on_says_for_how_long(self):
        self.finder.working = {"id": "sung", "title": "S", "artist": "A", "since": V.time.time() - 12}
        self.assertGreaterEqual(self.finder.status()["working"]["for_seconds"], 12)
        self.finder.working = None
        self.assertIsNone(self.finder.status()["working"])

    def test_bars_counted_anew_while_its_voice_is_pulled_out_are_waited_for(self):
        """1.12.4: an update puts bars of two beats right in the background. A song being done just then was kept with the
        old bars, as if it was finished."""
        apart = {"old": [i * 1.0 for i in range(31)], "new": [i * 2.0 for i in range(16)]}
        bars = ["old"]
        self.finder.grid = lambda song_id: (apart[bars[0]], 0.0, 30.0, 30.0)
        heard = self.separator.vocals

        def meanwhile(stereo):
            bars[0] = "new"
            return heard(stereo)
        self.separator.vocals = meanwhile
        self.assertEqual(self.finder.one("sung"), "again")
        self.assertIn("sung", self.store.without_vocals(V.VERSION, need_voice=True))
        self.assertIsNone(self.finder.working)
        self.assertEqual(self.finder.one("sung"), "separated")
        self.assertEqual(V.fields(self.store.vocals(["sung"])["sung"])["intro_vocal_free_bars"], 5)

    def test_a_song_without_its_beats_waits(self):
        self.finder.grid = lambda song_id: None
        self.assertEqual(self.finder.one("sung"), "waiting")

    def test_a_song_with_its_beats_but_no_steady_bars_is_not_asked_for_again_and_again(self):
        """0.60.3: 9 of 46,770 and nothing separated: songs without steady bars, newest first, were
        asked for every round ahead of all the others."""
        self.finder.grid = lambda song_id: False if song_id == "sung" else self.grid(song_id)
        self.assertEqual(self.finder.one("sung"), "failed")
        self.assertEqual(self.downloaded, [])
        self.assertNotIn("sung", self.store.without_vocals(V.VERSION, need_voice=True))
        self.assertEqual(self.store.vocals(["sung"])["sung"]["error"], V.NO_BARS)
        self.finder.turn()  # the next round gets on with the rest
        self.assertEqual(self.store.vocal_counts(V.VERSION)["none"], 1)

    def test_songs_that_failed_for_want_of_steady_bars_are_looked_at_again_once(self):
        """1.12: songs whose tempo drifts can be done now. Those that still can't, and other failures, are left alone."""
        for song_id, error in (("sung", V.NO_BARS_BEFORE), ("instr", "ffmpeg couldn't read the song")):
            self.store.save_vocals(song_id, "failed", None, V.VERSION, error=error)
        self.finder.stop()  # started, its loop ends at once
        self.finder.start()
        self.assertEqual(self.store.without_vocals(V.VERSION, need_voice=True), ["sung"])
        self.finder.grid = lambda song_id: False
        self.finder.one("sung")
        self.assertEqual(self.store.vocals_retry(V.NO_BARS_BEFORE), 0)
        self.assertEqual(self.store.vocal_counts(V.VERSION)["failed"], 2)

    def test_songs_it_was_stopped_before_are_not_stepped_past(self):
        """1.12: with the analysis starting again in the middle of a round, the songs not looked at counted as ones that
        can't be done yet, and waited for the next time through the list."""
        self.finder.grid = lambda song_id: None
        asked = iter([False, False])  # as the round starts, then before its first song; busy from then on
        self.finder.busy = lambda: next(asked, True)
        self.finder.turn()
        self.assertEqual(self.finder.status()["stepped_past"], 1)


if __name__ == "__main__":
    unittest.main()
