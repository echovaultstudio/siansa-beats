"""Today's mix (beats/mixes.py ``Mixes.today``, 1.8): one mix for the listener and the moment with no sound asked for,
across the kinds of music that suit the moment, with its own title and line."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import mixes as M  # noqa: E402
from tests.test_mixes import NOW, TZ, Library, at  # noqa: E402


class ItsTitle(unittest.TestCase):
    def test_it_says_the_moment(self):
        self.assertEqual(M.today_title("evening", 19, 6), "Sunday evening")
        self.assertEqual(M.today_title("evening", 19, 6, weather="rain"), "Rainy Sunday evening")
        self.assertEqual(M.today_title("afternoon", 15, 4, movement="running"), "Friday afternoon run")
        self.assertEqual(M.today_title("early", 6, 1, light="dark"), "Dark Tuesday early morning")
        self.assertEqual(M.today_title("early", 6, 1, light="dark", weather="snow", movement="walking"), "Snowy Tuesday early morning walk")
        # A dark evening is what evenings are; sitting still and an unknown word say nothing.
        self.assertEqual(M.today_title("evening", 19, 6, light="dark", weather="frogs", movement="still"), "Sunday evening")

    def test_another_pick_says_how_it_sounds(self):
        self.assertEqual(M.today_title("evening", 19, 6, weather="rain", movement="walking", sound="Smoky"), "Smoky Sunday evening walk")

    def test_after_midnight_its_still_the_night_before(self):
        self.assertEqual(M.today_title("night", 23, 5), "Saturday night")
        self.assertEqual(M.today_title("night", 1, 6), "Saturday night")
        self.assertEqual(M.today_title("night", 1, 0), "Sunday night")


class TodaysMix(Library):
    def today(self, size=12, **more):
        return self.mixes.today("max", TZ, size=size, **more)

    def ids(self, got):
        return [s["id"] for s in got["songs"]]

    def kinds(self, got):
        return {song.rstrip("0123456789") for song in self.ids(got)}

    def play_everything(self, when="2026-06-02 06:30"):
        for kind in ("piano", "rock", "techno"):
            self.play(kind, when)

    def test_its_one_mix_across_the_kinds_you_play_in_turns(self):
        self.play_everything()
        got = self.today()
        self.assertEqual((len(got["songs"]), len(set(self.ids(got)))), (12, 12))
        self.assertGreater(len(self.kinds(got)), 1, self.ids(got))
        first = [song.rstrip("0123456789") for song in self.ids(got)][:len(self.kinds(got))]
        self.assertEqual(len(set(first)), len(first), self.ids(got))  # one of each before a second of any
        self.assertEqual(set(got["songs"][0]), {"id", "title", "artist", "album", "own"})
        self.assertEqual((got["user"], got["part"], got["at"]), ("max", "early", NOW))
        self.assertEqual(got["title"], "Dark Tuesday early morning")
        self.assertTrue(got["about"], got)
        self.assertIn("early morning", got["why"])
        self.assertIn(f"{got['own']} of 12 are songs you know", got["why"])
        self.assertGreater(got["own"], 0)

    def test_with_no_listens_its_made_from_the_library(self):
        got = self.today()
        self.assertEqual((len(got["songs"]), got["own"]), (12, 0))
        self.assertIn("From your library", got["why"])

    def test_with_no_sound_known_theres_none(self):
        self.store.db.execute("DELETE FROM sound")
        self.store.db.commit()
        self.store._sound_changed(None)
        got = self.today()
        self.assertEqual((got["songs"], got["about"]), ([], ""))
        self.assertIn("Too few songs", got["why"])

    def test_the_size_is_the_listeners_own_without_one(self):
        self.play_everything()
        self.mixes.set_settings("max", {"size": 20})
        self.assertEqual(len(self.mixes.today("max", TZ)["songs"]), 20)
        self.assertEqual(len(self.today(size=7)["songs"]), 7)
        self.assertEqual(len(self.today(size=1)["songs"]), 1)

    def test_the_same_seed_is_the_same_mix_and_another_seed_another(self):
        self.play_everything()
        self.assertEqual(self.ids(self.today()), self.ids(self.today()))
        self.assertEqual(self.ids(self.today(seed=4)), self.ids(self.today(seed=4)))
        self.assertNotEqual(self.ids(self.today(seed=4)), self.ids(self.today(seed=5)))

    def test_another_pick_has_another_title_and_it_fits_its_sound(self):
        self.play_everything()
        self.assertEqual(self.today()["title"], "Dark Tuesday early morning")
        words = [w for row in M.MORE_NAMES for cell in row for w in cell]
        titles = [self.today(seed=seed)["title"] for seed in range(12)]
        for before, after in zip(titles, titles[1:]):
            self.assertNotEqual(before, after, titles)
        for title in titles:
            self.assertRegex(title, f"^({'|'.join(words)}) Tuesday early morning$")
        # The day's own keeps its title, whatever was asked for in between.
        self.assertEqual(self.today()["title"], "Dark Tuesday early morning")

    def test_a_pick_whose_energy_isnt_known_keeps_the_moments_title(self):
        self.assertIsNone(self.mixes._sound_word("max", {"energy": None, "mood": None}, None))
        self.assertIsNone(self.mixes._sound_word("max", None, None))

    def test_what_you_left_out_skipped_or_played_lately_stays_out(self):
        self.play_everything()
        self.play("rock", "2026-11-16 20:00", songs=range(8))  # yesterday
        self.listens.add_skips("max", [{"id": f"piano{n}", "at": NOW - 3600, "heard": 10} for n in range(30, 36)])
        self.mixes.set_settings("max", {"leave_genres": ["Techno"]})
        kept_out = {f"rock{n}" for n in range(8)} | {f"piano{n}" for n in range(30, 36)}
        for seed in range(6):
            got = self.today(seed=seed)
            self.assertEqual(set(self.ids(got)) & kept_out, set(), (seed, self.ids(got)))
            self.assertNotIn("techno", self.kinds(got))
        self.assertIn("none you played in the last 45 days", got["why"])

    def test_it_never_says_none_were_played_lately_when_some_were(self):
        for kind in ("piano", "rock", "techno"):
            self.play(kind, "2026-11-10 06:30", songs=range(60))
        got = self.today()
        self.assertEqual((len(got["songs"]), got["own"]), (12, 12))
        self.assertNotIn("none you played", got["why"])

    def test_at_most_so_many_by_one_artist_across_its_kinds(self):
        self.play_everything()
        for kind in ("piano", "rock", "techno"):
            for n in range(0, 60, 2):
                self.store.add_song({"id": f"{kind}{n}", "title": f"{kind} {n}", "artist": "One Artist", "album": "", "duration": 200,
                                     "suffix": "mp3", "tag_bpm": None, "genres": [kind.title()]})
        for seed in range(6):
            artists = [s["artist"] for s in self.today(seed=seed)["songs"]]
            self.assertLessEqual(artists.count("One Artist"), 2, artists)
            self.assertEqual(len(artists), 12)

    def test_songs_another_mix_has_are_left_out(self):
        self.play_everything()
        first = self.ids(self.today(seed=1))
        self.assertEqual(set(self.ids(self.today(seed=1, exclude=first + ["no such song"]))) & set(first), set())

    def test_the_moment_leans_it(self):
        self.play_everything("2026-06-02 14:00")
        noon = at("2026-11-17 14:00")

        def level(**moment):
            scores = {r["song_id"]: r["value"] for r in self.store._rows("SELECT song_id, value FROM arousal")}
            picks = [self.today(at=noon, seed=seed, **moment)["songs"] for seed in range(6)]
            return sum(scores[s["id"]] for songs in picks for s in songs) / sum(map(len, picks))
        self.assertGreater(level(movement="running"), level(room="dark", weather="rain"))
        got = self.today(at=noon, movement="running", weather="rain")
        self.assertEqual(got["title"], "Rainy Tuesday afternoon run")
        self.assertTrue(got["why"].endswith("It's livelier for a run and darker for the rain."), got["why"])
        # Words it doesn't know say nothing.
        self.assertEqual(self.ids(self.today(at=noon, movement="flying", weather="frogs")), self.ids(self.today(at=noon)))

    def test_only_the_asking_servers_songs(self):
        self.store.db.execute("DELETE FROM links")
        for kind, server in (("piano", "kids"), ("rock", "main"), ("techno", "main")):
            self.store.db.executemany("INSERT INTO links (server, item_id, song_id, folder) VALUES (?, ?, ?, ?)",
                                      [(server, f"{kind}{n}", f"{kind}{n}", None) for n in range(60)])
        self.store.db.commit()
        self.store.writes += 1
        self.assertEqual(self.kinds(self.today(server="kids")), {"piano"})
        self.assertNotIn("piano", self.kinds(self.today(server="main")))


if __name__ == "__main__":
    unittest.main()
