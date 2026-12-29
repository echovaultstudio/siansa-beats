"""A mix for a sound in words, picked for a listener and the moment (beats/mixes.py ``Mixes.pick``, 1.8): the songs
nearest the words, and among them the pick a mix makes by the listener's own settings, plays and skips."""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import sound  # noqa: E402
from tests.test_mixes import NOW, TZ, Library, at  # noqa: E402

AXIS = {"piano": 0, "rock": 1, "techno": 2}


def words(kind):
    """What the text model makes of a description of ``kind``."""
    v = np.zeros(sound.WORD_DIMENSIONS, np.float32)
    v[AXIS[kind]] = 1.0
    return v


class APickForWords(Library):
    """The library's three kinds, each song with the vector the search by words goes by: its kind's direction, song 0
    the nearest to it and song 59 the furthest."""

    def setUp(self):
        super().setUp()
        kept = {r[0]: r[1] for r in self.store.db.execute("SELECT song_id, musicnn FROM sound")}
        rows = []
        for kind, axis in AXIS.items():
            for n in range(60):
                v = words(kind)
                v[10 + axis] = n * 0.01
                rows.append({"song_id": f"{kind}{n}", "musicnn": kept[f"{kind}{n}"], "clap": v.tobytes()})
        self.store.save_sound(rows)

    def pick(self, kind="piano", size=10, **more):
        return self.mixes.pick("max", words(kind), TZ, size=size, **more)

    def ids(self, got):
        return [s["id"] for s in got["songs"]]

    def number(self, song):
        return int(song.lstrip("abcdefghijklmnopqrstuvwxyz"))

    def test_with_no_listens_its_the_songs_nearest_the_words(self):
        got = self.pick()
        self.assertEqual(len(got["songs"]), 10)
        self.assertTrue(all(song.startswith("piano") for song in self.ids(got)), self.ids(got))
        # From the nearest three times the size, not from anywhere in the kind.
        self.assertTrue(all(self.number(song) < 30 for song in self.ids(got)), self.ids(got))
        self.assertEqual((got["own"], [s["own"] for s in got["songs"]]), (0, [False] * 10))
        self.assertEqual(got["why"], "The nearest to the words, 0 of 10 that you know.")
        self.assertEqual(set(got["songs"][0]), {"id", "title", "artist", "album", "own"})
        self.assertEqual((got["user"], got["size"], got["at"]), ("max", 10, NOW))
        # Other words, other songs.
        self.assertTrue(all(song.startswith("techno") for song in self.ids(self.pick("techno"))))

    def test_the_size_is_the_listeners_own_without_one(self):
        self.mixes.set_settings("max", {"size": 12})
        self.assertEqual(len(self.mixes.pick("max", words("rock"), TZ)["songs"]), 12)
        self.assertEqual(len(self.pick("rock", size=7)["songs"]), 7)

    def test_songs_you_know_is_the_share_it_says(self):
        self.play("piano", "2026-06-01 20:00")  # songs 0–29, long before the days that are left out
        got = self.pick()
        played = {f"piano{n}" for n in range(30)}
        self.assertEqual(got["own"], 4)  # 40 % of ten
        self.assertEqual({s["id"] for s in got["songs"] if s["own"]} - played, set())
        self.assertEqual({s["id"] for s in got["songs"] if not s["own"]} & played, set())  # the rest are new to them
        self.assertEqual(got["why"], "The nearest to the words, 4 of 10 that you know.")
        self.mixes.set_settings("max", {"familiar": 0})
        self.assertEqual(self.pick()["own"], 0)
        self.mixes.set_settings("max", {"familiar": 100})
        self.assertEqual(self.pick()["own"], 10)

    def test_a_song_that_joins_others_isnt_the_same_recording_as_one_of_them(self):
        sound = self.mixes.sound
        sound._load()
        first, second, other = (sound.index[s] for s in ("piano1", "piano2", "rock1"))
        kept = sound.matrix[second].copy()
        sound.matrix[second] = sound.matrix[first]  # one recording under another title and artist
        try:
            picked = sound._pick([(second, 0.0), (other, 0.1)], 2, taken={first}, with_them=[first])
        finally:
            sound.matrix[second] = kept
        self.assertEqual([row for row, _ in picked], [other])

    def test_too_few_new_ones_gives_more_of_the_known(self):
        """A library where the listener has played everything near the words: the mix isn't short for it."""
        self.play("piano", "2026-06-01 20:00", songs=range(60))
        self.play("rock", "2026-06-01 20:00", songs=range(60))
        self.play("techno", "2026-06-01 20:00", songs=range(60))
        got = self.pick()
        self.assertEqual((len(got["songs"]), got["own"]), (10, 10))
        self.assertTrue(all(song.startswith("piano") for song in self.ids(got)), self.ids(got))

    def test_what_was_played_lately_or_skipped_or_left_out_stays_out(self):
        self.play("piano", "2026-11-16 20:00", songs=range(8))  # yesterday
        self.listens.add_skips("max", [{"id": f"piano{n}", "at": NOW - 3600, "heard": 10} for n in range(8, 12)])
        self.mixes.set_settings("max", {"leave_artists": ["Piano Artist 12"]})  # songs 12 and 42
        for seed in range(6):
            got = self.pick(seed=seed)
            self.assertEqual(len(got["songs"]), 10)
            self.assertEqual({self.number(song) for song in self.ids(got)} & (set(range(13)) | {42}), set(), (seed, self.ids(got)))
        self.assertIn("none you played in the last 45 days", got["why"])
        # A genre left out: its songs make way for the next nearest the words.
        self.mixes.set_settings("max", {"leave_artists": [], "leave_genres": ["Piano"]})
        self.assertFalse(any(song.startswith("piano") for song in self.ids(self.pick())))

    def test_a_pick_that_would_come_out_short_takes_songs_played_lately(self):
        """Everything was played in the days that are left out: the pick isn't short for it, and it's still of the
        songs near the words, not the longest unplayed of the whole library."""
        for kind in AXIS:
            self.play(kind, "2026-11-10 20:00", songs=range(60))
        got = self.pick()
        self.assertEqual((len(got["songs"]), got["own"]), (10, 10))
        self.assertTrue(all(song.startswith("piano") and self.number(song) < 30 for song in self.ids(got)), self.ids(got))
        # And it doesn't say none of them were played lately, when they all were.
        self.assertEqual(got["why"], "The nearest to the words, 10 of 10 that you know.")

    def test_songs_another_mix_has_are_left_out(self):
        taken = [f"piano{n}" for n in range(15)]
        for seed in range(4):
            self.assertEqual(set(self.ids(self.pick(seed=seed, exclude=taken))) & set(taken), set())
        self.assertEqual(len(self.pick(exclude=taken + ["no such song"])["songs"]), 10)

    def test_at_most_so_many_by_one_artist(self):
        for n in range(10):  # the ten nearest the words are one artist's
            self.store.add_song({"id": f"piano{n}", "title": f"Piano {n}", "artist": "One Artist", "album": "", "duration": 200,
                                 "suffix": "mp3", "tag_bpm": None, "genres": ["Piano"]})
        for seed in range(6):
            artists = [s["artist"] for s in self.pick(seed=seed)["songs"]]
            self.assertLessEqual(artists.count("One Artist"), 2, artists)
            self.assertEqual(len(artists), 10)
        self.mixes.set_settings("max", {"per_artist": 1})
        self.assertLessEqual([s["artist"] for s in self.pick()["songs"]].count("One Artist"), 1)

    def test_the_same_seed_is_the_same_pick_and_another_seed_another(self):
        self.play("piano", "2026-06-01 20:00")
        self.assertEqual(self.ids(self.pick(seed=3)), self.ids(self.pick(seed=3)))
        self.assertNotEqual(self.ids(self.pick(seed=3)), self.ids(self.pick(seed=4)))
        # Without one it's the day's: the same all day, another the next.
        today = self.ids(self.pick())
        self.clock[0] = NOW + 3600
        self.assertEqual(self.ids(self.pick()), today)
        self.assertEqual(self.pick()["seed"], self.pick(at=NOW)["seed"])
        self.assertNotEqual(self.pick(at=NOW + 86400)["seed"], self.pick(at=NOW)["seed"])

    def test_the_moment_leans_the_pick(self):
        """Each kind's songs differ in energy and mood by their number (0, 5, 10… the calmest and darkest, 4, 9, 14…
        the liveliest and brightest): a run takes the livelier of the songs near the words, a dark room the calmer."""
        def level(got):
            return sum(self.number(song) % 5 for song in self.ids(got)) / len(got["songs"])
        plain = [level(self.pick("rock", seed=seed)) for seed in range(8)]
        running = [level(self.pick("rock", seed=seed, movement="running")) for seed in range(8)]
        dark = [level(self.pick("rock", seed=seed, room="dark", weather="rain")) for seed in range(8)]
        self.assertGreater(sum(running) / 8, sum(plain) / 8 + 0.3, (plain, running))
        self.assertLess(sum(dark) / 8, sum(plain) / 8 - 0.3, (plain, dark))
        # Still the songs near the words: the moment picks among them, it doesn't change the kind.
        got = self.pick("rock", movement="running")
        self.assertTrue(all(song.startswith("rock") for song in self.ids(got)), self.ids(got))
        self.assertEqual(got["why"], "The nearest to the words, 0 of 10 that you know, leaning livelier for a run.")
        self.assertTrue(self.pick("rock", room="dark", weather="rain")["why"].endswith("leaning calmer for a dark room and darker for the rain."))
        # Sitting still in a dim room says nothing, and neither does a word it doesn't know.
        self.assertEqual(self.ids(self.pick("rock", seed=1, movement="still", room="dim")), self.ids(self.pick("rock", seed=1)))
        self.assertEqual(self.ids(self.pick("rock", seed=1, movement="flying", weather="frogs")), self.ids(self.pick("rock", seed=1)))

    def test_the_hour_alone_doesnt_lean_it(self):
        """The words already say what the hour wants: a lively sound asked for at night stays lively."""
        night = self.ids(self.pick("techno", seed=2, at=at("2026-11-17 23:30")))
        noon = self.ids(self.pick("techno", seed=2, at=at("2026-11-17 12:00")))
        self.assertTrue(all(song.startswith("techno") for song in night), night)
        self.assertEqual(sorted(night), sorted(noon))

    def test_only_the_asking_servers_songs(self):
        self.store.db.execute("DELETE FROM links")
        for kind, server in (("piano", "kids"), ("rock", "main"), ("techno", "main")):
            self.store.db.executemany("INSERT INTO links (server, item_id, song_id, folder) VALUES (?, ?, ?, ?)",
                                      [(server, f"{kind}{n}", f"{kind}{n}", None) for n in range(60)])
        self.store.db.commit()
        self.store.writes += 1
        self.assertTrue(all(song.startswith("piano") for song in self.ids(self.pick(server="kids"))))
        # The other server has no piano: the nearest it has, not another library's songs.
        other = self.ids(self.pick(server="main"))
        self.assertEqual(len(other), 10)
        self.assertFalse(any(song.startswith("piano") for song in other), other)

    def test_no_song_with_the_words_vector_is_no_song(self):
        self.store.db.execute("UPDATE sound SET clap = NULL")
        self.store.db.commit()
        self.store._sound_changed(None)
        got = self.pick()
        self.assertEqual((got["songs"], got["own"], got["why"]), ([], 0, "No song near these words is here yet."))

    def test_the_songs_nearest_the_words_by_their_rows_of_the_sound(self):
        self.mixes.make("max", TZ)  # reads the sound into memory
        found = self.sound.worded(words("rock"), 5)
        self.assertEqual([self.sound.ids[row] for row, _ in found], [f"rock{n}" for n in range(5)])
        self.assertTrue(all(a[1] <= b[1] for a, b in zip(found, found[1:])))
        self.assertAlmostEqual(found[0][1], 0.0, places=5)
        self.assertEqual(self.sound.worded(words("rock"), 0), [])
        self.assertEqual(len(self.sound.worded(words("rock"), 1000)), 180)  # more than there are: all of them
        # A song with the words' vector whose sound isn't known is passed over, and the next takes its place.
        self.store.db.execute("UPDATE sound SET musicnn = NULL WHERE song_id IN ('rock0', 'rock2')")
        self.store.db.commit()
        self.store._sound_changed(None)
        self.mixes.make("max", TZ)
        self.assertEqual([self.sound.ids[row] for row, _ in self.sound.worded(words("rock"), 5)], ["rock1", "rock3", "rock4", "rock5", "rock6"])


if __name__ == "__main__":
    unittest.main()
