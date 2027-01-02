"""Mixes made from a listener's own listening (beats/mixes.py): the parts of the day, the sun, groups of songs that
sound alike, and the mixes for a slot of the week, with what they fall back on when little is known."""

import time
import datetime
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from beats import mix_settings
from beats import mixes as M  # noqa: E402
from beats.drive import Arousal  # noqa: E402
from beats.listens import Listens  # noqa: E402
from beats.sound import Sound  # noqa: E402
from beats.store import Store  # noqa: E402

TZ = "Europe/Helsinki"


def at(text):
    """Seconds since 1970 of ``text`` on Helsinki's clock."""
    return int(datetime.datetime.fromisoformat(text).replace(tzinfo=M.zone(TZ)).timestamp())


NOW = at("2026-11-17 06:40")  # a Tuesday, early morning, dark


class TheClockAndTheSun(unittest.TestCase):
    def test_the_parts_of_the_day(self):
        self.assertEqual([M.part_of(h) for h in (4, 5, 8, 9, 11, 12, 16, 17, 21, 22, 0)],
                         ["night", "early", "early", "morning", "morning", "afternoon", "afternoon", "evening", "evening", "night", "night"])
        self.assertEqual((M.days_of(0), M.days_of(4), M.days_of(5), M.days_of(6)), ("weekdays", "weekdays", "weekend", "weekend"))
        self.assertEqual((M.said("early"), M.hours("early"), M.hours("night")), ("early morning", "05:00–09:00", "22:00–05:00"))

    def test_a_time_zones_city(self):
        lat, lon = M.place(TZ)
        self.assertAlmostEqual(lat, 60.17, delta=0.1)
        self.assertAlmostEqual(lon, 24.97, delta=0.1)
        self.assertIsNone(M.place("Nowhere/At_All"))
        self.assertIsNone(M.place(None))
        self.assertEqual(M._coordinates("-3327-07040"), (-33.45, -70.67))

    def test_helsinki_in_november_is_dark_at_twenty_to_seven(self):
        """A winter morning (17 Nov): no sunny mixes at 6:40 when it's still dark outside."""
        sun = M.daylight(60.17, 24.97, NOW, TZ)
        self.assertEqual(sun["light"], "dark")
        self.assertTrue("08:10" <= sun["sunrise"] <= "08:30", sun)  # the almanac: 08:20
        self.assertTrue("15:35" <= sun["sunset"] <= "15:55", sun)  # 15:45
        self.assertEqual(sun["said"], f"Dark outside: the sun rises at {sun['sunrise']}")
        noon = M.daylight(60.17, 24.97, at("2026-11-17 12:00"), TZ)
        self.assertEqual((noon["light"], noon["said"]), ("light", f"Light outside until {noon['sunset']}"))
        evening = M.daylight(60.17, 24.97, at("2026-11-17 18:00"), TZ)
        self.assertEqual((evening["light"], evening["said"]), ("dark", f"Dark outside: the sun set at {evening['sunset']}"))

    def test_days_without_a_sunrise_or_a_sunset(self):
        polar = M.daylight(69.65, 18.96, int(datetime.datetime(2026, 12, 21, 11, tzinfo=datetime.timezone.utc).timestamp()), "Europe/Oslo")
        self.assertEqual((polar["sunrise"], polar["sunset"], polar["said"]), (None, None, "The sun doesn't rise today"))
        self.assertNotEqual(polar["light"], "light")
        midnight_sun = M.daylight(69.65, 18.96, int(datetime.datetime(2026, 6, 21, 23, tzinfo=datetime.timezone.utc).timestamp()), "Europe/Oslo")
        self.assertEqual((midnight_sun["light"], midnight_sun["said"]), ("light", "Light outside all day"))


class Groups(unittest.TestCase):
    def test_songs_that_sound_alike_are_one_group_the_heaviest_first(self):
        rng = np.random.default_rng(1)
        a, b = np.zeros(200, np.float32), np.zeros(200, np.float32)
        a[0], b[1] = 1, 1
        vectors = M.unit(np.vstack([a + rng.normal(0, 0.05, 200) for _ in range(10)] + [b + rng.normal(0, 0.05, 200) for _ in range(6)]))
        weights = np.array([1.0] * 10 + [5.0] * 6, np.float32)
        found = M.groups(vectors, weights, 2)
        self.assertEqual([sorted(map(int, g)) for g in found], [list(range(10, 16)), list(range(10))])
        # A group of one is no mix: its song joins the others.
        self.assertEqual(len(M.groups(vectors[:11], weights[:11], 2)), 1)
        self.assertEqual([sorted(map(int, g)) for g in M.groups(vectors, weights, 2)], [sorted(map(int, g)) for g in found])

    def test_asked_for_so_many_they_are_not_joined_to_fewer(self):
        # 0.60.6: six mixes asked for, only four made.
        rng = np.random.default_rng(2)
        a = np.zeros(200, np.float32)
        a[0] = 1
        vectors = M.unit(np.vstack([a + rng.normal(0, 0.05, 200) for _ in range(300)]))
        weights = np.ones(300, np.float32)
        self.assertLess(len(M.groups(vectors, weights, 6)), 6)  # one kind of music: joined to fewer
        self.assertEqual(len(M.groups(vectors, weights, 6, least=6)), 6)  # but six asked for: six

    def test_a_group_that_cant_be_told_apart_is_still_halved(self):
        """0.67.2: one song apart from many that are
        the same is too small to be a mix, so it joined the rest, and the one group asked for its own halves without
        end: RecursionError on every request. It's cut in two down its middle."""
        same = np.tile(M.unit(np.array([[1.0, 0.0, 0.0]])), (11, 1))
        vectors = np.vstack([same, M.unit(np.array([[0.0, 1.0, 0.0]]))])
        weights = np.ones(len(vectors))
        found = M.groups(vectors, weights, 2, least=2)
        self.assertEqual(sorted(len(g) for g in found), [6, 6])
        self.assertEqual(sorted(int(r) for g in found for r in g), list(range(12)))
        # The same song a hundred times, six mixes asked for: six, every song in one of them, and it ends.
        alike = np.tile(M.unit(np.array([[0.6, 0.8, 0.0]])), (100, 1))
        six = M.groups(alike, np.ones(100), 6, least=6)
        self.assertEqual(len(six), 6)
        self.assertEqual(sorted(int(r) for g in six for r in g), list(range(100)))
        # Too few songs for two mixes: left as one, as before.
        self.assertEqual(len(M.groups(alike[:7], np.ones(7), 2, least=2)), 1)
        halves = M.two_halves(vectors, weights)
        self.assertEqual([len(h) for h in halves], [6, 6])


class Library(unittest.TestCase):
    """Three kinds of music, 60 songs each: calm piano (low energy, dark), rock (middle), techno (high, bright)."""

    KINDS = (("piano", 0, 2.5, 3.0), ("rock", 1, 5.0, 5.0), ("techno", 2, 7.5, 7.0))

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(os.path.join(self.folder.name, "beats.db"))
        self.sound = Sound(self.store)
        Arousal(self.folder.name, self.store)  # its table: each song's energy and valence
        self.clock = [NOW]
        self.listens = Listens(self.store, now=lambda: self.clock[0])
        self.mixes = M.Mixes(self.store, self.sound, self.listens, now=lambda: self.clock[0])
        rng = np.random.default_rng(7)
        for kind, axis, energy, valence in self.KINDS:
            for n in range(60):
                song = f"{kind}{n}"
                self.store.add_song({"id": song, "title": f"{kind.title()} {n}", "artist": f"{kind.title()} Artist {n % 30}",
                                     "album": "", "duration": 200, "suffix": "mp3", "tag_bpm": None, "genres": [kind.title()]})
                vector = rng.normal(0, 0.04, 200).astype(np.float32)
                vector[axis] += 1
                self.store.save_sound([{"song_id": song, "musicnn": vector.tobytes()}])
                self.store.db.execute("INSERT OR REPLACE INTO arousal (song_id, value, valence) VALUES (?, ?, ?)",
                                      (song, energy + (n % 5) * 0.1, valence + (n % 5) * 0.1))
        self.store.db.commit()
        self.store.writes += 1

    def play(self, kind, when, songs=range(30), times=1):
        rows = [{"id": f"{kind}{n}", "at": at(when) + n * 240 + t * 86400 * 7, "artist": f"{kind.title()} Artist {n % 30}",
                 "title": f"{kind.title()} {n}", "duration": 200} for n in songs for t in range(times)]
        return self.listens.add("max", rows)

    def make(self, **more):
        return self.mixes.make("max", TZ, **more)

    def kinds(self, mix):
        return {s["id"].rstrip("0123456789") for s in mix["songs"]}


class TheMixes(Library):
    def test_all_in_one_row_when_the_listener_wants_them_together(self):
        """0.62: how many cards go to the app, and More of you and Made for you needn't always be apart."""
        shelves = [{"key": "now", "title": "Your evening", "note": "n", "mixes": [{"id": "now-1"}, {"id": "now-2"}]},
                   {"key": "daily", "title": "Made for you", "note": "", "mixes": [{"id": "daily-1"}, {"id": "daily-2"}]},
                   {"key": "more", "title": "More of you", "note": "", "mixes": [{"id": "repeat"}, {"id": "new"}]}]
        chosen = mix_settings.defaults()
        self.assertEqual(M.one_row(shelves, chosen), shelves)  # apart, as before, until chosen
        one = M.one_row(shelves, chosen | {"together": True, "together_count": 5})
        self.assertEqual([(s["key"], s["title"]) for s in one], [("now", "Your mixes")])
        self.assertEqual([m["id"] for m in one[0]["mixes"]], ["now-1", "now-2", "daily-1", "daily-2", "repeat"])
        # With For now switched off, the row is still in For now's place.
        self.assertEqual(M.one_row(shelves[1:], chosen | {"together": True})[0]["key"], "now")
        self.assertEqual(M.one_row([], chosen | {"together": True}), [])

    def test_a_mix_of_genres_isnt_named_for_one(self):
        """0.61.5: a mix may hold several genres, but then it isn't named after one ("Clear-sky Drum n Bass" with hip hop and house)."""
        def hears(song, genre):
            self.store.db.execute("INSERT OR REPLACE INTO genres VALUES (?, 'sound', ?, 0.9)", (song, genre))
        self.make()  # reads the sound into memory
        rows = {i: n for n, i in enumerate(self.sound.ids)}
        mixed = [rows[f"piano{n}"] for n in range(10)]
        for n in range(10):  # four in ten drum and bass, the rest three other genres
            hears(f"piano{n}", "Electronic---Drum n Bass" if n < 4 else ("Hip Hop---Pop Rap", "Electronic---House", "Electronic---Dubstep")[n % 3])
        self.store.db.commit()
        like = self.mixes._like(mixed)
        self.assertEqual((like["genres"][0], like["sure"]), ("Drum n Bass", 0.4))
        name = M.Mixes._name(like, set(), set(), ["Clear-sky"], 0)
        self.assertEqual(name, "Clear-sky mix")
        self.assertNotIn("drum n bass", M._about(like))
        for n in range(4, 7):  # seven in ten: it's named for it
            hears(f"piano{n}", "Electronic---Drum n Bass")
        self.store.db.commit()
        self.assertEqual(M.Mixes._name(self.mixes._like(mixed), set(), set(), ["Clear-sky"], 0), "Clear-sky Drum n Bass")

    def test_asks_with_and_without_the_weather_get_the_same_mixes(self):
        """0.61.3: Siansa Beats and the app showed different mixes (the app said the weather,
        the page didn't, and each got its own set). The weather the app said last names the set whoever asks."""
        rainy = self.make(weather="rain")
        page = self.make()
        self.assertEqual([m["name"] for sh in page["shelves"] for m in sh["mixes"]],
                         [m["name"] for sh in rainy["shelves"] for m in sh["mixes"]])
        self.assertEqual([[x["id"] for x in m["songs"]] for m in page["shelves"][0]["mixes"]],
                         [[x["id"] for x in m["songs"]] for m in rainy["shelves"][0]["mixes"]])
        self.assertTrue(page["shelves"][0]["mixes"][0]["name"].startswith("Rainy"))

    def test_a_run_brings_the_liveliest_first_for_whoever_asks_until_its_old(self):
        """1.7: the app says what the listener is doing and the light they're in; the mixes of now lean by it."""
        calm = self.make()
        self.assertEqual(self.kinds(calm["shelves"][0]["mixes"][0]), {"piano"})  # 6:40 in the dark: the calm first
        running = self.make(movement="running")
        first = running["shelves"][0]["mixes"][0]
        self.assertEqual(self.kinds(first), {"rock"})  # livelier leads; in the dark the brightest still waits
        self.assertTrue(first["name"].startswith("Running"), first["name"])
        # The page asks without saying: the same set, as with the weather's word.
        page = self.make()
        self.assertEqual([[x["id"] for x in m["songs"]] for m in page["shelves"][0]["mixes"]],
                         [[x["id"] for x in m["songs"]] for m in running["shelves"][0]["mixes"]])
        # So does an ask that names the time it is now (6:40 on a Tuesday).
        named = self.make(part="early", days="weekdays")
        self.assertEqual([[x["id"] for x in m["songs"]] for m in named["shelves"][0]["mixes"]],
                         [[x["id"] for x in m["songs"]] for m in running["shelves"][0]["mixes"]])
        # A look at another time of day is of that time, not of the run.
        self.assertFalse(any(m["name"].startswith("Running") for m in self.make(part="night")["shelves"][0]["mixes"]))
        # Sitting still again: as it was. And a run nobody has said anything of for half an hour is over.
        self.assertEqual(self.kinds(self.make(movement="still")["shelves"][0]["mixes"][0]), {"piano"})
        self.make(movement="running")
        self.clock[0] += M.MOMENT_LASTS + 1
        self.assertEqual(self.kinds(self.make()["shelves"][0]["mixes"][0]), {"piano"})

    def test_the_songs_of_a_mix_fit_the_moment(self):
        """1.7: of a kind of music played now, a mix takes the songs that fit the moment: the brighter ones under a clear
        sky on a light morning, the livelier ones on a run. In this library a kind's songs differ a little in energy
        and mood (``n % 5``), the two together."""
        when = at("2026-06-16 10:00")  # a Tuesday morning, light outside
        self.clock[0] = when
        self.play("rock", "2026-06-09 10:30", songs=range(10))
        scored = {r["song_id"]: (r["value"], r["valence"]) for r in self.store._rows("SELECT song_id, value, valence FROM arousal")}

        def first(**said):
            got = self.make(at=when, size=20, **said)  # short mixes: this library has 60 songs of a kind to choose from
            self.clock[0] += M.MOMENT_LASTS + 1  # what was said of the listener is over before the next ask
            mix = got["shelves"][0]["mixes"][0]
            self.assertEqual(self.kinds(mix), {"rock"})
            ids = [song["id"] for song in mix["songs"]]
            return ids, sum(scored[i][0] for i in ids) / len(ids), sum(scored[i][1] for i in ids) / len(ids)

        rainy, _, rainy_mood = first(weather="rain")
        clear, _, clear_mood = first(weather="clear")
        self.assertGreater(clear_mood, rainy_mood)
        darkest = lambda ids: sum(1 for i in ids if int(i[4:]) % 5 == 0)  # noqa: E731
        self.assertEqual(darkest(clear), 0)  # rock's darkest fifth stays out
        self.assertEqual((len(rainy), len(clear)), (20, 20))
        # The sky that wants another mood is another set for whoever asks, the page too, as with the run.
        self.assertEqual(first()[0], clear)
        _, still, _ = first(weather="rain", movement="still")
        _, run, _ = first(weather="rain", movement="running")
        self.assertGreater(run, still)

    def test_a_kind_far_from_the_moment_still_fills_its_mix_and_unscored_songs_are_neutral(self):
        """1.7: piano, the library's darkest and calmest, under a clear sky on a light morning: every song is far from
        the moment, and the mix is as long as ever, of the ones nearest to it. A song nothing has scored is never far."""
        when = at("2026-06-16 10:00")
        self.clock[0] = when
        self.play("piano", "2026-06-09 10:30")
        mix = self.make(at=when, weather="clear")["shelves"][0]["mixes"][0]
        self.assertEqual(self.kinds(mix), {"piano"})
        self.assertEqual(len(mix["songs"]), 40)
        far, miss = self.mixes._moment_fit(0.9, 0.9)
        row = self.sound.ids.index("piano0")
        self.assertTrue(far(row))
        self.assertGreater(miss(row), miss(self.sound.ids.index("techno4")))
        self.store.db.execute("DELETE FROM arousal WHERE song_id = 'piano0'")
        self.store.db.commit()
        self.store.energy_changes += 1
        far, miss = self.mixes._moment_fit(0.9, 0.9)
        self.assertFalse(far(row))
        self.assertEqual(miss(row), 0.0)
        self.assertEqual(self.mixes._moment_fit(None, None), (None, None))  # a moment that says nothing changes nothing

    def test_a_dark_room_is_calmer_and_a_bright_one_livelier(self):
        """1.7: the light the listener is in moves what suits now a little, a run much more; unknown words do nothing."""
        self.assertLess(M.ROOM["dark"], 0)
        self.assertGreater(M.ROOM["bright"], 0)
        self.assertGreater(M.MOVING["running"], M.MOVING["walking"])
        self.assertEqual(M.MOVING["still"], 0)
        self.make(at=at("2026-11-17 13:00"), room="dark")
        self.assertEqual(self.mixes._moment_of("max"), (None, "dark"))
        self.mixes.say_moment("max", "flying", "purple")  # neither is a word it knows: what was said stands
        self.assertEqual(self.mixes._moment_of("max"), (None, "dark"))
        self.assertEqual(M.moment_words("afternoon", 1, 6, movement="walking")[0], "Walking")
        self.assertNotIn("Still", M.moment_words("afternoon", 1, 6, movement="still"))

    def test_with_no_listening_they_come_from_the_library_the_calm_ones_first_in_the_dark(self):
        got = self.make()
        self.assertEqual((got["part"], got["days"], got["basis"], got["listens"], got["songs"]), ("early", "weekdays", "library", 0, 180))
        self.assertEqual(got["daylight"]["light"], "dark")
        self.assertEqual([s["key"] for s in got["shelves"]], ["now"])
        now = got["shelves"][0]
        self.assertEqual(now["title"], "Your early morning")
        self.assertIn("Weekdays, 05:00–09:00 · Dark outside: the sun rises at", now["note"])
        self.assertEqual(len(now["mixes"]), 3)
        self.assertEqual(self.kinds(now["mixes"][0]), {"piano"})  # calm and dark at 6:40 in November…
        self.assertEqual(self.kinds(now["mixes"][-1]), {"techno"})  # …and nothing bright and busy first
        # Named for the moment first (0.61): it's dark this early morning.
        self.assertEqual(now["mixes"][0]["name"], "Dark-morning Piano")
        self.assertTrue(all("sun" not in m["name"].lower() for m in now["mixes"]))
        self.assertIn("From your library", got["based"])
        # In the afternoon light the busier ones lead.
        day = self.make(at=at("2026-11-17 13:00"))
        self.assertEqual((day["part"], day["daylight"]["light"]), ("afternoon", "light"))
        self.assertNotEqual(self.kinds(day["shelves"][0]["mixes"][0]), {"piano"})

    def test_a_slots_own_listening_makes_its_mixes(self):
        """Rock on weekday early mornings, techno on weekend evenings: each slot gets what's played in it."""
        self.play("rock", "2026-11-10 06:30")
        self.play("techno", "2026-11-14 19:00")
        got = self.make()
        self.assertEqual((got["basis"], got["listens"]), ("slot", 60))
        self.assertEqual(got["based"], "From what you play in the early morning on weekdays.")
        now = got["shelves"][0]["mixes"]
        self.assertEqual(self.kinds(now[0]), {"rock"})
        self.assertEqual(now[0]["name"], "Dark-morning Rock")
        self.assertTrue(now[0]["why"].startswith("Like Rock Artist "))
        self.assertEqual(len(now[0]["songs"]), M.SIZE)
        self.assertEqual(now[0]["own"], sum(1 for s in now[0]["songs"] if s["own"]))
        self.assertTrue(0 < now[0]["own"] <= round(M.SIZE * M.FAMILIAR))
        # No artist more than twice, no song twice.
        artists = [s["artist"] for s in now[0]["songs"]]
        self.assertLessEqual(max(artists.count(a) for a in artists), M.PER_ARTIST)
        self.assertEqual(len({s["id"] for s in now[0]["songs"]}), len(now[0]["songs"]))
        # The songs around the listener's own weren't played lately.
        self.assertTrue(all(int(s["id"][4:]) >= 30 for s in now[0]["songs"] if not s["own"]))
        weekend = self.make(at=at("2026-11-15 19:30"))  # the Sunday after
        self.assertEqual((weekend["part"], weekend["days"], weekend["basis"]), ("evening", "weekend", "slot"))
        self.assertEqual(self.kinds(weekend["shelves"][0]["mixes"][0]), {"techno"})

    def test_too_little_in_a_slot_borrows_from_the_part_of_the_day_then_from_everything(self):
        self.play("rock", "2026-11-14 06:30")  # a Saturday
        got = self.make()
        self.assertEqual(got["basis"], "part")
        self.assertEqual(got["based"], "From what you play in the early morning on any day: not enough on weekdays alone yet.")
        self.assertEqual(self.kinds(got["shelves"][0]["mixes"][0]), {"rock"})
        evening = self.make(at=at("2026-11-17 19:00"))
        self.assertEqual((evening["basis"], evening["based"]), ("all", "From all your listening: not enough in the evening yet."))

    def test_the_same_all_day_and_new_the_next(self):
        self.play("rock", "2026-11-10 06:30")
        first = self.make()
        again = self.make(at=NOW + 900)  # still dark: once it gets light the moment is another, and so are its songs (1.7)
        ids = lambda got: [s["id"] for s in got["shelves"][0]["mixes"][0]["songs"]]  # noqa: E731
        self.assertEqual(ids(first), ids(again))
        self.clock[0] = NOW + 86400
        self.assertNotEqual(ids(first), ids(self.make()))

    def test_made_again_by_hand_is_a_new_pick_and_a_new_day_starts_afresh(self):
        """0.60.4: a button to make the mixes again after changing how they're made."""
        self.play("rock", "2026-11-10 06:30")
        songs = lambda got: [[s["id"] for s in m["songs"]] for sh in got["shelves"] for m in sh["mixes"]]  # noqa: E731
        first = self.make()
        self.assertEqual(self.mixes.again("max", tz=TZ), 1)
        again = self.make()
        self.assertNotEqual(songs(first), songs(again))
        self.assertEqual(songs(again), songs(self.make()))  # kept until asked again
        self.assertEqual(self.mixes.again("max", tz=TZ), 2)
        self.assertNotEqual(songs(again), songs(self.make()))
        self.clock[0] = NOW + 86400  # the next day: picked as any day is, not as the day before's again
        next_day = self.make()
        self.assertEqual(self.mixes.again("max", tz=TZ), 1)
        self.assertNotEqual(songs(next_day), songs(self.make()))

    def faces(self, **more):
        """Who is in front on each Made for you cover: ``[(artist, whether it's one the listener plays)]``."""
        got = self.make(**more)
        out = []
        for m in next(s for s in got["shelves"] if s["key"] == "daily")["mixes"]:
            songs = self.mixes.kept("max", m["key"])[0]["cover"]["songs"]
            self.assertEqual(len(songs), len(set(songs)))
            out.append(next((s["artist"], s["own"]) for s in m["songs"] if s["id"] == songs[0]))
        return out

    def test_a_made_for_you_cover_shows_another_artist_from_day_to_day(self):
        """The favourite of a kind, two songs in nearly every mix of it, was on its cover every day."""
        for kind in ("rock", "piano"):
            self.play(kind, "2026-09-10 12:00", songs=range(30))
            self.play(kind, "2026-09-12 12:00", songs=(0, 1, 2), times=5)
        with self.store._write():  # the three played most are by one artist
            self.store.db.execute("UPDATE songs SET artist='Rock Favourite' WHERE id IN ('rock0', 'rock1', 'rock2')")
        self.store.writes += 1
        days = []
        for day in range(10):
            self.clock[0] = NOW + day * 86400
            days.append(self.faces())
            self.assertTrue(all(own for _, own in days[-1]))  # one the listener plays
        for n in range(len(days[0])):
            shown = [faces[n][0] for faces in days]
            for day in range(1, len(shown)):
                self.assertNotIn(shown[day], shown[max(0, day - 3):day], shown)

    def test_a_cover_keeps_its_artist_all_day_and_over_a_restart(self):
        self.play("rock", "2026-09-10 12:00")
        self.play("piano", "2026-09-10 12:00")
        self.faces()
        self.clock[0] = NOW + 86400
        first = self.faces()
        self.assertEqual(first, self.faces(part="evening", days="weekend"))  # made again for another time of day
        self.mixes = M.Mixes(self.store, self.sound, self.listens, now=lambda: self.clock[0])
        self.assertEqual(first, self.faces())

    def test_made_again_by_hand_the_covers_change_too(self):
        self.play("rock", "2026-09-10 12:00")
        self.play("piano", "2026-09-10 12:00")
        seen = {tuple(self.faces())}
        for _ in range(3):
            self.mixes.again("max", tz=TZ)
            seen.add(tuple(self.faces()))
        self.assertGreater(len(seen), 2)

    def test_made_again_another_is_in_front_though_one_was_shown_the_longest_ago(self):
        songs = [{"id": i, "artist": i, "own": True} for i in "ABC"]
        with mock.patch.object(self.mixes, "_faces_shown", return_value={"a": 738997, "b": 738998, "c": 738999}):
            front = []
            for again in (0, 1, 1, 2, 3):  # made twice for one time, as for another time of day: the same
                mixes = [{"songs": songs}]
                self.mixes._faces("max", None, 739000, mixes, again)
                front.append(mixes[0]["design"]["songs"][0])
        self.assertEqual(front, ["A", "B", "B", "C", "A"])

    def test_tomorrows_mixes_made_ahead_leave_todays_turns_alone(self):
        songs = [{"id": i, "artist": i, "own": True} for i in "ABC"]
        front = []
        for day, again in ((739000, 0), (739001, 0), (739000, 1), (739001, 0), (739000, 2)):
            mixes = [{"songs": songs}]
            self.mixes._faces("max", None, day, mixes, again)
            front += [mixes[0]["design"]["songs"][0]] if day == 739000 else []
        self.assertEqual(sorted(front), ["A", "B", "C"])

    def test_a_day_made_ahead_counts_to_the_last_minute_it_is_looked_back_on(self):
        self.play("rock", "2026-09-10 12:00")
        self.mixes.set_keep_days(2)
        self.clock[0] = at("2026-11-17 23:55")
        self.make(at=at("2026-11-18 00:05"))  # made ahead, as the service does
        today = datetime.date(2026, 11, 19).toordinal()
        self.clock[0] = at("2026-11-19 12:00")
        noon = self.mixes._faces_shown("max", None, today)
        self.assertTrue(noon)
        self.clock[0] = at("2026-11-19 23:58")
        self.mixes._tidy()
        self.assertEqual(self.mixes._faces_shown("max", None, today), noon)

    def test_the_day_the_clocks_go_back_is_looked_back_on_to_its_end(self):
        self.play("rock", "2026-09-10 12:00")
        self.mixes.set_keep_days(2)
        self.clock[0] = at("2026-10-23 23:55")
        self.make(at=at("2026-10-24 00:05"))
        self.clock[0] = at("2026-10-25 23:58")  # 25 hours long in Helsinki
        self.mixes._tidy()
        self.assertTrue(self.mixes._faces_shown("max", None, datetime.date(2026, 10, 25).toordinal()))

    def test_made_for_you_switched_off_and_on_forgets_no_turn(self):
        songs = [{"id": i, "artist": i, "own": True} for i in "ABC"]
        front = []
        for again, given in ((0, songs), (0, None), (1, songs), (2, songs)):
            mixes = [{"songs": given}] if given else []
            self.mixes._faces("max", None, 739000, mixes, again)
            front += [m["design"]["songs"][0] for m in mixes]
        self.assertEqual(sorted(front), ["A", "B", "C"])

    def test_made_again_by_hand_tomorrows_made_ahead_are_made_anew(self):
        self.play("rock", "2026-09-10 12:00")
        self.clock[0] = at("2026-11-17 23:55")
        self.make()
        self.make(at=at("2026-11-18 00:05"))
        days = lambda: {k[3] - datetime.date(2026, 11, 17).toordinal() for k in self.mixes._kept}  # noqa: E731
        self.assertEqual(days(), {0, 1})
        self.mixes.again("max", tz=TZ)
        self.assertEqual(days(), {0})

    def test_two_covers_of_a_day_show_two_artists(self):
        song = lambda i, artist, own=True: {"id": i, "artist": artist, "own": own}  # noqa: E731
        for turn in range(20):
            mixes = [{"songs": [song("1", "A"), song("2", "B")]}, {"songs": [song("3", "a"), song("4", "b"), song("5", "C", False)]}]
            self.mixes._faces("max", None, 739000 + turn, mixes)
            front, other = (m["design"]["songs"] for m in mixes)
            self.assertNotEqual({"1": "a", "2": "b"}[front[0]], {"3": "a", "4": "b"}[other[0]])
            self.assertEqual(other[-1], "5")  # an artist the listener doesn't play comes last

    def test_another_slot_can_be_looked_at(self):
        self.play("techno", "2026-11-14 19:00")
        got = self.make(part="evening", days="weekend")
        self.assertEqual((got["part"], got["days"], got["basis"], got["said"], got["hours"]), ("evening", "weekend", "slot", "evening", "17:00–22:00"))
        self.assertEqual(got["daylight"]["light"], "dark")  # this evening's sun, not this morning's
        self.assertIn("the sun set at", got["daylight"]["said"])
        self.assertEqual(got["shelves"][0]["note"].split(" · ")[0], "The weekend, 17:00–22:00")

    def test_made_for_you_on_repeat_rediscover_and_new(self):
        self.play("rock", "2026-11-10 06:30", times=1)
        self.play("rock", "2026-11-03 06:30", songs=range(12))  # twice in thirty days: on repeat
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)  # played a lot, long ago
        got = self.make()
        shelves = {s["key"]: s for s in got["shelves"]}
        self.assertEqual(list(shelves), ["now", "daily", "more"])
        self.assertEqual(shelves["daily"]["title"], "Made for you")
        self.assertEqual({frozenset(self.kinds(m)) for m in shelves["daily"]["mixes"]}, {frozenset({"rock"}), frozenset({"piano"})})
        more = {m["id"]: m for m in shelves["more"]["mixes"]}
        # Your sound's others (0.65) may follow, where there are songs enough: Your wind down, of the piano played.
        self.assertEqual([m["name"] for m in shelves["more"]["mixes"]][:3], ["On repeat", "Rediscover", "New for you"])
        self.assertEqual({s["id"] for s in more["repeat"]["songs"]}, {f"rock{n}" for n in range(12)})
        self.assertEqual(self.kinds(more["rediscover"]), {"piano"})
        self.assertTrue(all(s["own"] for s in more["rediscover"]["songs"]))
        played = {f"rock{n}" for n in range(30)} | {f"piano{n}" for n in range(20)}
        self.assertFalse({s["id"] for s in more["new"]["songs"]} & played)
        self.assertEqual(self.kinds(more["new"]), {"rock", "piano"})
        for shelf in got["shelves"]:  # no two of a shelf by the same name
            self.assertEqual(len(shelf["mixes"]), len({m["name"] for m in shelf["mixes"]}))

    def test_skipped_songs_stay_out_of_the_new_ones_and_count_for_less(self):
        """0.64: skips are kept by Siansa Beats; a song left early came back in New for you."""
        self.play("rock", "2026-11-10 06:30", times=1)
        new = lambda: {s["id"] for s in {m["id"]: m for m in self.make()["shelves"][-1]["mixes"]}["new"]["songs"]}  # noqa: E731
        before = new()
        left = sorted(before)[:6]
        kept = self.listens.add_skips("max", [{"id": song, "at": at("2026-11-16 20:00"), "heard": 12} for song in left] +
                                      [{"id": "nothing-here", "at": at("2026-11-16 20:00")}, {"id": left[0]}])
        self.assertEqual(kept, {"kept": 6, "known": 0, "skipped": 2})
        self.assertEqual(self.listens.add_skips("max", [{"id": left[0], "at": at("2026-11-16 20:00")}])["known"], 1)
        self.assertEqual(self.listens.skip_count("max"), 6)
        self.mixes._kept.clear()
        after = new()
        self.assertFalse(after & set(left))  # not brought as new finds again
        self.assertTrue(after)
        # A song's listens weigh half for each fresh skip of it; another listener's skips don't touch mine.
        local, ordinal = self.listens._local(TZ), datetime.datetime.fromtimestamp(NOW).date().toordinal()
        rows = {i: n for n, i in enumerate(self.sound.ids)}
        weigh = lambda: self.mixes._played("max", NOW, None, local, ordinal)["all"][rows["rock3"]]  # noqa: E731
        whole = weigh()
        self.listens.add_skips("someone else", [{"id": "rock3", "at": NOW - 60}])
        self.assertAlmostEqual(weigh(), whole)
        self.listens.add_skips("max", [{"id": "rock3", "at": NOW - 60}])
        self.assertAlmostEqual(weigh(), whole / 2, places=4)
        # Switched off in the listener's settings, skips change nothing.
        off = mix_settings.defaults() | {"skips": False}
        self.assertAlmostEqual(self.mixes._played("max", NOW, None, local, ordinal, off)["all"][rows["rock3"]], whole)
        # A whole history removed takes its skips with it.
        self.listens.remove("max")
        self.assertEqual(self.listens.skip_count("max"), 0)
        self.assertEqual(self.listens.skip_count(), 1)

    def test_songs_played_in_the_leave_out_days_are_in_no_mix_but_on_repeat(self):
        """0.64.1: a song played the day before was in a mix."""
        self.play("rock", "2026-09-01 06:30", songs=range(26))
        self.play("rock", "2026-11-15 06:30", songs=range(6))  # six of them again, two days ago
        lately = {f"rock{n}" for n in range(6)}
        made = self.make()["shelves"]
        for shelf in made:
            for mix in shelf["mixes"]:
                if mix["id"] not in ("repeat", "rediscover"):
                    self.assertFalse(lately & {s["id"] for s in mix["songs"]}, mix["id"])
        # The older ones are still the listener's own in them.
        self.assertTrue(any(s["own"] for s in made[0]["mixes"][0]["songs"]))
        # Set to no days, they come back.
        self.mixes.set_settings("max", {"fresh_days": 0})
        again = self.make()["shelves"]
        self.assertTrue(lately & {s["id"] for shelf in again[:2] for m in shelf["mixes"] for s in m["songs"]})

    def test_this_time_of_year_counts_from_earlier_years(self):
        """Piano every early morning last November, rock all spring: in November the piano is back on top."""
        self.play("piano", "2025-11-18 06:30", songs=range(26))
        self.play("rock", "2026-03-10 06:30", songs=range(26))
        self.assertEqual(self.kinds(self.make()["shelves"][0]["mixes"][0]), {"piano"})
        self.clock[0] = at("2026-07-14 06:40")
        self.assertEqual(self.kinds(self.make()["shelves"][0]["mixes"][0]), {"rock"})

    def test_nobody_and_an_empty_library(self):
        got = self.mixes.make("", TZ)
        self.assertEqual((got["user"], got["basis"]), ("", "library"))
        empty = M.Mixes(Store(os.path.join(self.folder.name, "empty.db")), None, None)
        empty.sound, empty.listens = Sound(empty.store), Listens(empty.store)
        got = empty.make("max", TZ, at=NOW)
        self.assertEqual((got["songs"], got["shelves"][0]["mixes"]), (0, []))
        self.assertEqual(self.mixes.listeners(), [])
        self.play("rock", "2026-11-10 06:30")
        self.assertEqual(self.mixes.listeners(), ["max"])

    def test_no_two_mixes_shown_together_share_a_name(self):
        # 0.60.5: mixes were often named the same.
        class Namer:
            ready, asked = True, []

            def name_mixes(self, described, taken=()):
                self.asked.append(list(taken))
                return {d["id"]: {"name": "Velvet Undertow"} for d in described}

        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        namer = Namer()
        self.mixes.ai, self.mixes.background = namer, False
        got = self.make()
        names = [m["name"].casefold() for s in got["shelves"] for m in s["mixes"]]
        self.assertEqual(len(names), len(set(names)), names)
        # One keeps the AI's name; the others their own.
        self.assertEqual(sum(m["named"] == "ai" for s in got["shelves"] for m in s["mixes"]), 1)
        # The AI was told the fixed names.
        self.assertIn("Rediscover", namer.asked[0])

    def slow_ai(self):
        """Two kinds of music played, and an AI that names them in the background once the event it returns is set."""
        import threading

        go = threading.Event()

        class Slow:
            ready = True

            def name_mixes(self, described, taken=()):
                go.wait(20)
                return {d["id"]: {"name": f"Name {d['id']}"} for d in described}

        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        self.mixes.ai, self.mixes.background = Slow(), True
        return go

    def test_a_naming_that_ends_while_answering_is_still_said_to_be_on_its_way(self):
        """A naming that ends while an answer is put together: the answer had the names from before it ended, so it
        must say they're still coming, not that it's done (which left the page with the mixes' own names)."""
        go = self.slow_ai()
        self.make(part="evening", days="weekdays")
        named = self.mixes._named

        def ends_meanwhile(user, kept):
            out = named(user, kept)  # the names as they are: none from the AI yet
            go.set()
            for _ in range(200):  # the naming ends before the answer is done
                with self.mixes._lock:
                    if not self.mixes._naming:
                        break
                time.sleep(0.01)
            return out

        self.mixes._named = ends_meanwhile
        got = self.make(part="evening", days="weekdays")
        self.assertEqual({m["named"] for s in got["shelves"] for m in s["mixes"]}, {"sound"})
        self.assertTrue(got["naming"], "said done without the AI's names")
        self.mixes._named = named
        got = self.make(part="evening", days="weekdays")
        self.assertFalse(got["naming"])
        self.assertIn("ai", {m["named"] for s in got["shelves"] for m in s["mixes"]})

    def test_a_look_at_another_time_does_not_wait_for_the_ai(self):
        """0.89.1: the page's look at another part of the day waited up to twelve seconds for the AI's names, each
        time. It gets the mixes' own names at once, is told the AI's are coming, and has them the next time it asks."""
        go = self.slow_ai()
        started = time.monotonic()
        got = self.make(part="evening", days="weekdays")
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(got["naming"])
        self.assertEqual({m["named"] for s in got["shelves"] for m in s["mixes"]}, {"sound"})
        go.set()
        for _ in range(100):
            got = self.make(part="evening", days="weekdays")
            if not got["naming"]:
                break
            time.sleep(0.05)
        self.assertFalse(got["naming"])
        self.assertIn("ai", {m["named"] for s in got["shelves"] for m in s["mixes"]})

    def test_the_ai_names_the_mixes_of_a_kind_and_they_are_kept_for_the_day(self):
        class Namer:
            ready, asked = True, []

            def name_mixes(self, described, taken=()):
                self.asked.append(described)
                return {d["id"]: {"name": f"Name {d['id']}", **({"about": "Wiry guitars, restless drums"} if d["id"] == "now-1" else {})}
                        for d in described if d["id"] != "daily-2"}

        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        namer = Namer()
        self.mixes.ai, self.mixes.background = namer, False
        got = self.make()
        mixes = {m["id"]: m for s in got["shelves"] for m in s["mixes"]}
        self.assertEqual((mixes["now-1"]["name"], mixes["now-1"]["named"], mixes["now-1"]["about"]), ("Name now-1", "ai", "Wiry guitars, restless drums"))
        self.assertEqual(mixes["daily-1"]["about"], "Steady rock")  # named, but no line given: its sound's
        self.assertEqual((mixes["daily-2"]["named"], mixes["daily-2"]["name"]), ("sound", "Hushed Piano"))  # not named: its own
        self.assertEqual((mixes["rediscover"]["name"], mixes["rediscover"]["named"]), ("Rediscover", "sound"))
        self.assertNotIn("rediscover", [d["id"] for d in namer.asked[0]])
        self.assertTrue(all("signature" not in m for m in mixes.values()))
        described = {d["id"]: d for d in namer.asked[0]}["now-1"]
        self.assertEqual((described["genres"], described["energy"]), (["Rock"], "steady"))
        # Asked again the same day: the names are kept, and the one without waits before it's asked for again (#308).
        self.make()
        self.assertEqual(namer.asked[1:], [])
        self.clock[0] += M.NAME_AGAIN
        self.make()
        self.assertEqual([[d["id"] for d in a] for a in namer.asked[1:]], [["daily-2"]])

    def _unnameable(self, answer=None):
        """An AI that is asked and counted, and gives ``answer`` (nothing that can be used, without one)."""
        class Namer:
            ready, asked = True, []

            def name_mixes(self, described, taken=()):
                self.asked.append([d["id"] for d in described])
                if isinstance(answer, Exception):
                    raise answer
                return dict(answer or {})

        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        namer = Namer()
        self.mixes.ai, self.mixes.background = namer, False
        return namer

    def test_mixes_the_ai_gave_no_name_wait_before_they_are_asked_for_again(self):
        """#308: nothing kept that a mix had been asked for and got no name, so every look at the mixes and every
        minute's round asked the AI again: twice a minute all day with nobody looking, and a model run at home never
        rested."""
        namer = self._unnameable()
        got = self.make()
        self.assertEqual(len(namer.asked), 1)
        self.assertFalse(got["naming"])  # nothing on its way: the page doesn't ask again for names
        self.assertTrue(all(m["named"] == "sound" for s in got["shelves"] for m in s["mixes"]))  # their own names meanwhile
        # Looked at again and again, and the minute's rounds: not asked.
        for _ in range(5):
            self.clock[0] += 60
            self.make()
            self.mixes.ahead(default_tz=TZ)
        self.assertEqual(len(namer.asked), 1)
        # Its wait over: asked once more, for the same mixes, then twice as long before the next.
        self.clock[0] = NOW + M.NAME_AGAIN
        self.make()
        self.assertEqual((len(namer.asked), namer.asked[1]), (2, namer.asked[0]))
        self.clock[0] += M.NAME_AGAIN
        self.make()
        self.assertEqual(len(namer.asked), 2)
        self.clock[0] += M.NAME_AGAIN
        self.make()
        self.assertEqual(len(namer.asked), 3)

    def test_the_wait_for_a_name_grows_to_a_most_and_ends_with_a_name(self):
        namer = self._unnameable()
        self.make()
        key = next(iter(self.mixes._unnamed))
        waits = []
        for _ in range(8):  # each try as soon as its wait is over, the day's set kept as it is
            due, tries, _ = self.mixes._unnamed[key]
            waits.append(due - self.clock[0])
            self.clock[0] = due
            self.mixes._name_soon("max", key[1], self.mixes._made("max", TZ, NOW, None, None, None, None, None, M.SIZE)[0])
            self.assertEqual(self.mixes._unnamed[key][1], tries + 1)
        self.assertEqual(waits[:4], [M.NAME_AGAIN, 2 * M.NAME_AGAIN, 4 * M.NAME_AGAIN, 8 * M.NAME_AGAIN])
        self.assertEqual(max(waits), M.NAME_AGAIN_MOST)
        # Named at last: asked once for it, it waits for nothing more, and nothing more is asked.
        calls = []

        def named(described, taken=()):
            calls.append([d["id"] for d in described])
            return {d["id"]: {"name": f"Name {d['id']}"} for d in described}

        namer.name_mixes = named
        self.clock[0] = max(due for due, _, _ in self.mixes._unnamed.values())
        got = self.mixes.make("max", TZ, at=NOW)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.mixes._unnamed, {})
        self.assertTrue(any(m["named"] == "ai" for s in got["shelves"] for m in s["mixes"]))
        self.clock[0] += M.NAME_AGAIN_MOST
        self.mixes.make("max", TZ, at=NOW)
        self.assertEqual(len(calls), 1)

    def test_the_log_says_the_soonest_of_the_waits(self):
        """One mix asked for the fourth time and the others for the second: the log names the others' twenty minutes."""
        namer = self._unnameable()
        self.make()
        keys = sorted(self.mixes._unnamed)
        self.assertGreater(len(keys), 1)
        with self.mixes._lock:  # one of them has been asked three times already; the others once
            due, _, asks = self.mixes._unnamed[keys[0]]
            self.mixes._unnamed[keys[0]] = (due, 3, asks)
        self.clock[0] = NOW + M.NAME_AGAIN
        with self.assertLogs("siansa_beats.mixes", "INFO") as logged:
            self.make()
        self.assertEqual(len(namer.asked), 2)
        self.assertIn(f"asked for again in {2 * M.NAME_AGAIN // 60} minutes at the earliest", "\n".join(logged.output))
        self.assertEqual(self.mixes._unnamed[keys[0]][0] - self.clock[0], 8 * M.NAME_AGAIN)

    def test_an_ai_that_fails_is_left_alone_as_long(self):
        namer = self._unnameable(RuntimeError("the model fell over"))
        with self.assertLogs("siansa_beats.mixes", "ERROR"):
            got = self.make()  # the mixes come all the same, under their own names
        self.assertTrue(got["shelves"])
        self.clock[0] += 60
        self.make()
        self.assertEqual(len(namer.asked), 1)

    def test_made_again_by_hand_or_another_ai_is_asked_at_once(self):
        namer = self._unnameable()
        self.make()
        self.clock[0] += 60
        self.make()
        self.assertEqual(len(namer.asked), 1)
        # Made again by hand: asked now, whatever was left unnamed.
        self.mixes.again("max", tz=TZ)
        self.assertEqual([k for k in self.mixes._unnamed if k[0] == "max"], [])
        self.make()
        self.assertEqual(len(namer.asked), 2)
        # Another model chosen: its answer isn't the last one's, so it's asked at once too.
        chosen = {"provider": "OLLAMA", "address": "http://ai.example", "model": "one"}
        namer.settings = lambda: dict(chosen)
        self.clock[0] += 60
        self.make()
        self.assertEqual(len(namer.asked), 3)
        self.clock[0] += 60
        self.make()
        self.assertEqual(len(namer.asked), 3)  # the same model: waits
        chosen["model"] = "another"
        self.make()
        self.assertEqual(len(namer.asked), 4)

    def test_each_mix_has_a_line_on_whats_in_it_and_a_key_of_its_own(self):
        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        got = self.make()
        mixes = {m["id"]: m for s in got["shelves"] for m in s["mixes"]}
        self.assertEqual(mixes["now-1"]["about"], "Steady rock")
        self.assertEqual(mixes["daily-2"]["about"], "Calm piano")
        self.assertEqual((mixes["rediscover"]["about"], mixes["new"]["about"]), ("Old favourites, back again", "Fresh finds near your taste"))
        self.assertTrue(mixes["now-1"]["why"].startswith("Like Rock Artist"))  # the artists stay, for the mix's own page
        self.assertEqual(mixes["now-1"]["key"], "2026-11-17-early-weekdays-now-1")
        self.assertEqual(mixes["daily-1"]["key"], "2026-11-17-daily-1")
        evening = {m["id"]: m for s in self.make(at=at("2026-11-17 19:00"))["shelves"] for m in s["mixes"]}
        self.assertEqual(evening["now-1"]["key"], "2026-11-17-evening-weekdays-now-1")  # another part of the day: another mix

    def test_mixes_given_out_are_kept_for_days(self):
        self.play("rock", "2026-11-10 06:30")
        got = self.make()
        self.assertEqual(got["keep_days"], 7)
        kept = self.mixes.kept("max")
        first = got["shelves"][0]["mixes"][0]
        self.assertIn(first["key"], [m["key"] for m in kept])
        one = self.mixes.kept("max", first["key"])[0]
        self.assertEqual((one["name"], one["about"], one["songs"]), (first["name"], first["about"], [s["id"] for s in first["songs"]]))
        writes = self.store.writes
        self.make(at=NOW + 60)
        self.assertEqual(self.store.writes, writes)  # the same mixes again: nothing written
        # Six days on it's still there; past seven it's gone.
        self.clock[0] = NOW + 6 * 86400
        self.assertTrue(self.mixes.kept("max", first["key"]))
        self.clock[0] = NOW + 8 * 86400
        self.assertEqual(self.mixes.kept("max", first["key"]), [])
        # Kept longer when the page says so.
        self.assertEqual(self.mixes.set_keep_days(30), 30)
        self.assertTrue(self.mixes.kept("max", first["key"]))
        self.assertEqual((self.mixes.set_keep_days(500), self.mixes.set_keep_days(0)), (90, 1))

    def test_the_listener_chooses_what_goes_in(self):
        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)
        before = self.make()
        self.assertEqual(self.mixes.settings("max"), mix_settings.defaults())  # nothing chosen: as they came
        # Fewer shelves and mixes, shorter, one song an artist, no piano (New for you has some without it).
        self.mixes.set_settings("max", {"daily": False, "repeat": False, "rediscover": False, "now_count": 1,
                                        "size": 12, "per_artist": 1, "leave_genres": ["Piano"]})
        got = self.make()
        self.assertEqual([s["key"] for s in got["shelves"]], ["now", "more"])
        self.assertEqual([m["id"] for m in got["shelves"][1]["mixes"]], ["new", "sound"])
        now = got["shelves"][0]["mixes"]
        self.assertEqual(len(now), 1)
        for m in now + got["shelves"][1]["mixes"]:
            self.assertLessEqual(len(m["songs"]), 12)
            self.assertNotIn("piano", self.kinds(m))
            artists = [x["artist"] for x in m["songs"]]
            self.assertEqual(len(artists), len(set(artists)))
        self.assertNotEqual(before["shelves"], got["shelves"])
        # An artist left out, and only what's new to you.
        self.mixes.set_settings("max", {"leave_genres": [], "leave_artists": ["Piano Artist 1", "piano artist 2"], "familiar": 0, "now_count": 4})
        for shelf in self.make()["shelves"]:
            for m in shelf["mixes"]:
                self.assertFalse({"Piano Artist 1", "Piano Artist 2"} & {x["artist"] for x in m["songs"]})
                if m["id"].startswith("now-"):
                    self.assertEqual(m["own"], 0)
        # The time of day not to count: made from all the listening.
        self.mixes.set_settings("max", {"time_of_day": False})
        self.assertEqual(self.make()["basis"], "all")
        # Only what differs is kept; the defaults back with "As they come".
        self.assertEqual(self.store.setting("mix_settings:max")["time_of_day"], False)
        self.mixes.set_settings("max", mix_settings.defaults())
        self.assertEqual(self.store.setting("mix_settings:max"), {})

    def test_settings_are_checked(self):
        with self.assertRaises(ValueError):
            mix_settings.clean({"size": "lots"})
        with self.assertRaises(ValueError):
            mix_settings.clean({"daily": "yes"})
        got = mix_settings.clean({"size": 500, "per_artist": 0, "leave_genres": " Rock ,  rock, Jazz,,", "nonsense": 1})
        self.assertEqual((got["size"], got["per_artist"], got["leave_genres"]), (100, 1, ["Rock", "Jazz"]))
        self.assertNotIn("nonsense", got)

    def test_made_ahead_for_how_the_app_asked(self):
        """Ten minutes before nine the morning's mixes are made, so the app finds them ready."""
        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-11-10 09:30")
        self.mixes.remember("max", TZ)
        self.clock[0] = at("2026-11-17 08:52")
        self.assertEqual(self.mixes.ahead(), 2)  # now's (early morning) and nine's (morning)
        self.assertEqual(self.mixes.ahead(), 0)  # already made
        kept = len(self.mixes._kept)
        self.clock[0] = at("2026-11-17 09:01")
        got = self.make()
        self.assertEqual((got["part"], len(self.mixes._kept)), ("morning", kept))  # nothing made: it was ready
        # With nobody asked for, the listener with most listens.
        self.mixes.asked.clear()
        self.clock[0] = at("2026-11-17 12:00")
        self.assertEqual(self.mixes.ahead(default_tz=TZ), 1)  # now and ten minutes on are both the afternoon

    def test_each_servers_mixes_are_kept_apart_with_their_own_songs(self):
        """0.91.3: covers for one listener were made from another login's library. Max's mixes made ahead from
        another server's library had the same keys as his own, so his cover was drawn from the other library's songs."""
        self.store.db.execute("DELETE FROM links")
        for kind, server in (("piano", "kids"), ("rock", "main"), ("techno", "main")):
            self.store.db.executemany("INSERT INTO links (server, item_id, song_id, folder) VALUES (?, ?, ?, ?)",
                                      [(server, f"{kind}{n}", f"{kind}{n}", None) for n in range(60)])
        self.store.db.commit()
        self.store.writes += 1
        self.play("rock", "2026-11-10 12:30")
        self.play("piano", "2026-11-11 12:30")
        theirs = self.make(server="kids")["shelves"][0]["mixes"][0]
        own = self.make(server="main")["shelves"][0]["mixes"][0]
        self.assertNotEqual(own["key"], theirs["key"])
        self.assertTrue(own["key"].endswith("@main"))
        kept = self.mixes.kept("max", own["key"])[0]["songs"]
        self.assertEqual(kept, [s["id"] for s in own["songs"]])
        self.assertFalse([s for s in kept if s.startswith("piano")])  # none of the other library's songs
        self.assertEqual({s.rstrip("0123456789") for s in self.mixes.kept("max", theirs["key"])[0]["songs"]}, {"piano"})
        # The list of kept mixes for one server has only that server's.
        self.assertTrue(self.mixes.kept("max", server="main"))
        self.assertTrue(all(m["key"].endswith("@main") for m in self.mixes.kept("max", server="main")))
        self.assertTrue(all(m["key"].endswith("@kids") for m in self.mixes.kept("max", server="kids")))
        self.assertEqual(self.mixes.kept("max"), [])  # none made from every server's songs at once

    def test_a_mix_made_again_keeps_its_new_songs(self):
        """Its cover is drawn from the songs kept: a mix made again later the same day keeps the ones it has now."""
        mix = {"key": "2026-11-17-daily-1", "name": "Rock", "about": "", "why": "", "design": None,
               "songs": [{"id": "rock1"}, {"id": "rock2"}]}
        self.mixes._keep("max", {"shelves": [{"mixes": [mix]}]})
        self.mixes._keep("max", {"shelves": [{"mixes": [dict(mix, songs=[{"id": "rock3"}])]}]})
        self.assertEqual(self.mixes.kept("max", "2026-11-17-daily-1")[0]["songs"], ["rock3"])

    def test_a_mix_given_out_is_always_kept(self):
        """Every mix of an answer has its cover: one let go of while it's still given out, or whose write failed, is kept
        again at the next ask. It was remembered as kept without being there, and its cover was "not found" from then on."""
        self.play("rock", "2026-11-10 20:30")
        self.mixes.set_keep_days(1)
        self.clock[0] = at("2026-11-17 00:05")
        ahead = self.mixes.make("max", TZ, part="evening", days="weekdays")["shelves"][0]["mixes"][0]  # as made ahead, for the page
        self.clock[0] = at("2026-11-17 21:00")
        self.mixes.set_settings("max", {"renew_hours": 12})
        mix = self.make()["shelves"][0]["mixes"][0]
        self.assertEqual(mix["key"], ahead["key"])
        self.clock[0] = at("2026-11-18 00:31")  # the same set still, more than a day after it was first made
        again = self.make()["shelves"][0]["mixes"][0]
        self.assertEqual(again["key"], mix["key"])
        self.assertTrue(self.mixes.kept("max", again["key"]))
        # Its songs changed too, on the row that's due to go.
        self.clock[0] = at("2026-11-19 00:40")
        self.mixes._keep("max", {"shelves": [{"mixes": [dict(again, songs=again["songs"][:5])]}]})
        self.assertEqual(len(self.mixes.kept("max", again["key"])[0]["songs"]), 5)

    def test_a_mix_whose_write_failed_is_kept_at_the_next_ask(self):
        self.play("rock", "2026-11-10 12:30")
        with mock.patch.object(self.store, "_write", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                self.make()
        mixes = [m for shelf in self.make()["shelves"] for m in shelf["mixes"]]
        self.assertTrue(mixes)
        self.assertEqual([m["key"] for m in mixes if not self.mixes.kept("max", m["key"])], [])

    def test_an_unchanged_mix_is_not_written_again(self):
        self.play("rock", "2026-11-10 12:30")
        self.make()
        writes = self.store.writes
        self.make()
        self.assertEqual(self.store.writes, writes)

    def test_made_ahead_for_every_server_when_nobody_asked(self):
        """0.86.2: with several music servers, only the last one's mixes were made ahead."""
        self.play("rock", "2026-11-10 12:30")
        made = []
        self.mixes._made = lambda user, tz, at, server, *rest, **more: made.append((user, server))
        self.mixes.ahead(default_tz=TZ, servers=["one", "two"])
        self.assertEqual(sorted(set(made)), [("max", "one"), ("max", "two")])

    def test_the_other_times_of_day_are_made_before_the_page_looks(self):
        """0.101: the Mixes page was slow. Each time of day the
        page looked at was made on the spot; now every one is there before it looks."""
        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-11-10 20:30")
        self.clock[0] = at("2026-11-17 10:00")  # a Tuesday morning
        asked = []
        making = self.mixes._make
        self.mixes._make = lambda user, tz, at, server, part, days, *rest, **more: asked.append((part, days)) or making(user, tz, at, server, part, days, *rest, **more)
        every = len(M.PARTS) * len(M.DAYS)
        self.assertEqual(self.mixes.looks_ahead(default_tz=TZ, rest=0, listener="max"), every)
        # Today's kind of day first, from this time of day on.
        self.assertEqual(asked[:3], [("morning", "weekdays"), ("afternoon", "weekdays"), ("evening", "weekdays")])
        self.assertEqual(len(set(asked)), every)
        # All there: nothing made again, and no set is even asked for (Gitar's review of #249: each ask read the
        # settings and counted the listens before finding its set kept, every minute for every time of day).
        asks = []
        made = self.mixes._made
        self.mixes._made = lambda *a, **k: asks.append(a) or made(*a, **k)
        self.assertEqual(self.mixes.looks_ahead(default_tz=TZ, rest=0, listener="max"), 0)
        self.assertEqual(asks, [])
        # Until something they're made from changes: a setting, here.
        self.mixes.set_settings("max", {"size": 30})
        self.assertEqual(self.mixes.looks_ahead(default_tz=TZ, rest=0, listener="max"), every)
        self.assertEqual(len(asks), every)
        self.mixes.set_settings("max", {"size": M.mix_settings.SETTINGS["size"][0]})
        self.assertEqual(self.mixes.looks_ahead(default_tz=TZ, rest=0, listener="max"), 0)  # the first sets are still kept
        self.mixes._made = made
        # The kept sets dropped while a round ran (too many of them): that round isn't taken for whole, and the next
        # one makes what went (Gitar's review of #249).
        self.mixes.set_settings("max", {"size": 35})
        kept, M.KEPT = M.KEPT, len(self.mixes._kept) + 4
        try:
            self.assertEqual(self.mixes.looks_ahead(default_tz=TZ, rest=0, listener="max"), every - 1)  # one "made" emptied them
            self.assertEqual(self.mixes._looks_made, {})
        finally:
            M.KEPT = kept
        self.assertGreater(self.mixes.looks_ahead(default_tz=TZ, rest=0, listener="max"), 0)
        self.assertEqual(self.mixes.looks_ahead(default_tz=TZ, rest=0, listener="max"), 0)
        self.mixes.set_settings("max", {"size": M.mix_settings.SETTINGS["size"][0]})
        self.mixes.looks_ahead(default_tz=TZ, rest=0, listener="max")
        # The page's looks, as it asks them (no place, its own size): none is made on the spot.
        del asked[:]
        for part, _, _, _ in M.PARTS:
            for days in M.DAYS:
                got = self.make(part=part, days=days)
                self.assertEqual((got["part"], got["days"]), (part, days))
        self.assertEqual(asked, [])
        # A look the page made its own way (a place, here) is what's made ahead from then on, for that listener.
        self.make(part="evening", days="weekend", lat=-33.92, lon=18.42)
        self.assertEqual(self.mixes.looked["max"][:3], (TZ, -33.92, 18.42))
        del asked[:]
        self.assertEqual(self.mixes.looks_ahead(default_tz=TZ, rest=0), every - 1)  # the one just looked at is there
        # A new day: made anew ahead, not when someone looks.
        self.clock[0] = at("2026-11-18 10:00")
        self.assertEqual(self.mixes.looks_ahead(default_tz=TZ, rest=0), every)
        # Nobody has listened to anything: nothing to make them from, and nothing breaks.
        bare = Store(os.path.join(self.folder.name, "none.db"))
        self.addCleanup(bare.close)
        self.assertEqual(M.Mixes(bare, self.sound, Listens(bare)).looks_ahead(default_tz=TZ, rest=0), 0)

    def test_where_the_listener_is_can_be_said(self):
        """A latitude and longitude from the app: Cape Town's November morning is light."""
        got = self.mixes.make("max", TZ, lat=-33.92, lon=18.42)
        self.assertEqual(got["daylight"]["light"], "light")
        self.assertIsNone(self.mixes.make("max", "Nowhere/At_All")["daylight"])



class TheNames(unittest.TestCase):
    """0.61: names were too much alike; a mix of everything that suits, with the weather, the place and the season."""

    def like(self, energy=0.3, mood=0.2, genre="Alternative Rock", artists=("Loathe", "Spiritbox")):
        return {"energy": energy, "mood": mood, "genres": [genre], "tags": [], "artists": list(artists)}

    def test_a_page_says_each_first_word_once(self):
        taken, used = set(), set()
        names = [M.Mixes._name(self.like(genre=g), taken, used, turn=0) for g in ("Alternative Rock", "Metalcore", "Folk", "Piano")]
        self.assertEqual(names, ["Hushed Alternative Rock", "Shadowed Metalcore", "Smoky Folk", "Brooding Piano"])

    def test_a_row_takes_turns_moment_and_sound_never_artists(self):
        taken, used = set(), set()
        moment = M.moment_words("evening", 4, 12, "dark", "rain")
        self.assertEqual(moment[:3], ["Rainy", "After-dark", "Friday-night"])
        names = [M.Mixes._name(self.like(genre=g, artists=a), taken, used, moment, n)
                 for n, (g, a) in enumerate([("Folk", ("Vaya Con Dios",)), ("Metalcore", ("Loathe", "Spiritbox")), ("Drum n Bass", ("Pendulum", "Sub Focus"))])]
        # Never who's in it (0.61.2).
        self.assertEqual(names, ["Rainy Folk", "Hushed Metalcore", "After-dark Drum n Bass"])
        self.assertFalse(any("Pendulum" in n or "Loathe" in n for n in names))

    def test_the_season_turns_round_in_the_south(self):
        self.assertEqual(M.moment_words("afternoon", 1, 1)[-1], "Winter")
        self.assertEqual(M.moment_words("afternoon", 1, 1, south=True)[-1], "Summer")
        self.assertEqual(M.moment_words("afternoon", 1, 7)[-1], "Summer")

    def test_no_weather_word_without_the_app_saying(self):
        self.assertNotIn("Rainy", M.moment_words("evening", 2, 11, "light", None))
        self.assertNotIn("Rainy", M.moment_words("evening", 2, 11, "light", "nonsense"))



class YourSound(unittest.TestCase):
    """Your sound's other mixes (0.65): Deep cuts, Forgotten artists, Your energy and Smooth run.
    Six albums of ten rock songs by six artists, each song with a tempo, a key, an energy and traits."""

    def setUp(self):
        from beats.traits import TRAITS, Traits
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(os.path.join(self.folder.name, "beats.db"))
        self.sound = Sound(self.store)
        Arousal(self.folder.name, self.store)
        self.traits = Traits(self.folder.name, self.store)
        self.clock = [NOW]
        self.listens = Listens(self.store, now=lambda: self.clock[0])
        self.mixes = M.Mixes(self.store, self.sound, self.listens, self.traits, now=lambda: self.clock[0])
        rng = np.random.default_rng(3)
        keys = [("A", "minor"), ("E", "minor"), ("D", "minor"), ("C", "major"), ("F#", "major"), ("A#", "minor")]
        for album in range(6):
            for n in range(10):
                song = f"a{album}s{n}"
                self.store.add_song({"id": song, "title": f"Song {album}.{n}", "artist": f"Artist {album}", "album": f"Album {album}",
                                     "duration": 200, "suffix": "mp3", "tag_bpm": None, "genres": ["Rock"]})
                vector = rng.normal(0, 0.04, 200).astype(np.float32)
                vector[0] += 1
                self.store.save_sound([{"song_id": song, "musicnn": vector.tobytes(), "key": keys[n % 6][0], "scale": keys[n % 6][1]}])
                energy = n / 10  # songs 0–2 calm, 7–9 lively
                self.store.db.execute("INSERT OR REPLACE INTO arousal (song_id, value, valence) VALUES (?, ?, ?)", (song, energy, 0.5))
                self.store.db.execute(f"INSERT OR REPLACE INTO traits (song_id, {', '.join(TRAITS)}) VALUES (?, {', '.join('?' for _ in TRAITS)})",
                                      (song, *[0.5 for _ in TRAITS]))
                self.store.db.execute("INSERT INTO results (song_id, model, bpm, analysed_at) VALUES (?, 'final0', ?, 1)", (song, 120 + n))
        self.store.db.commit()
        self.store.writes += 1

    def play(self, album, songs, when, times=1):
        rows = [{"id": f"a{album}s{n}", "at": at(when) + n * 240 + t * 3600, "artist": f"Artist {album}", "title": f"Song {album}.{n}",
                 "duration": 200} for n in songs for t in range(times)]
        return self.listens.add("max", rows)

    def more(self):
        self.mixes._kept.clear()
        got = self.mixes.make("max", TZ)
        return {m["id"]: m for s in got["shelves"] if s["key"] == "more" for m in s["mixes"]}

    def test_deep_cuts_are_the_unplayed_songs_of_albums_loved(self):
        for album in (0, 2, 3):
            self.play(album, range(4), "2026-11-10 20:00", times=2)  # loved: four songs, eight listens
        self.play(1, range(1), "2026-11-10 21:00", times=8)  # one song often: not an album loved
        deep = self.more()["deep"]
        self.assertEqual(deep["name"], "Deep cuts")
        songs = [s["id"] for s in deep["songs"]]
        self.assertGreaterEqual(len(songs), M.A_FEW)
        self.assertEqual({s[:2] for s in songs}, {"a0", "a2", "a3"})  # only the albums loved
        self.assertFalse({f"a{a}s{n}" for a in (0, 2, 3) for n in range(4)} & set(songs))  # none of their played songs
        for album in ("a0", "a2", "a3"):
            self.assertLessEqual(sum(s.startswith(album) for s in songs), M.DEEP_PER_ALBUM)
        self.assertFalse(any(s["own"] for s in deep["songs"]))

    def test_deep_cuts_need_albums_loved_enough(self):
        self.play(0, range(2), "2026-11-10 20:00", times=5)  # two songs only
        self.assertNotIn("deep", self.more())

    def test_forgotten_artists_played_a_lot_once_and_not_lately(self):
        for album in (2, 4, 5):
            self.play(album, range(8), "2025-09-01 20:00", times=2)  # sixteen listens over a year ago
        self.play(3, range(8), "2026-11-15 20:00", times=2)  # as many, this week
        self.play(1, range(2), "2025-09-01 20:00")  # too few
        # New for you takes the songs never played first, and Forgotten artists leaves out what it took: off here.
        self.mixes.set_settings("max", {"new": False})
        mix = self.more()["forgotten"]
        self.assertEqual(mix["name"], "Forgotten artists")
        self.assertEqual({s["artist"] for s in mix["songs"]}, {"Artist 2", "Artist 4", "Artist 5"})
        # Their most played, and one they never played.
        self.assertTrue(any(s["own"] for s in mix["songs"]) and any(not s["own"] for s in mix["songs"]))
        # The artists themselves, for the app to show, each with a song of theirs in the mix.
        people = mix["people"]
        self.assertEqual({p["name"] for p in people}, {"Artist 2", "Artist 4", "Artist 5"})
        self.assertTrue(all(p["plays"] >= M.ARTIST_PLAYS and p["last"] > 0 for p in people))
        songs = {s["id"]: s["artist"] for s in mix["songs"]}
        self.assertTrue(all(songs[p["song"]] == p["name"] for p in people))
        self.assertEqual([p["plays"] for p in people], sorted((p["plays"] for p in people), reverse=True))

    def test_your_sound_is_a_mix_of_what_is_played_most_and_what_sounds_nearest(self):
        """0.68."""
        for album in (0, 1, 2):
            self.play(album, range(6), "2026-09-01 20:00", times=3)
        mix = self.more()["sound"]
        self.assertEqual((mix["name"], mix["about"]), ("Your sound", M.ABOUT["sound"]))
        self.assertGreaterEqual(len(mix["songs"]), M.A_FEW)
        self.assertEqual(len({s["id"] for s in mix["songs"]}), len(mix["songs"]))
        # Some the listener plays, and some around them never played.
        played = {f"a{a}s{n}" for a in (0, 1, 2) for n in range(6)}
        self.assertTrue(all(s["id"] in played for s in mix["songs"] if s["own"]))
        self.assertTrue(any(s["own"] for s in mix["songs"]) and any(not s["own"] for s in mix["songs"]))

    def test_your_sound_needs_listening(self):
        self.assertNotIn("sound", self.more())

    def test_each_can_be_switched_off(self):
        for album in range(6):
            self.play(album, range(10), "2026-10-01 20:00", times=2)
        self.mixes.set_settings("max", {"deep": False, "forgotten": False, "sound": False})
        self.assertFalse({"deep", "forgotten", "sound"} & set(self.more()))

    def test_your_energy_and_smooth_runs_are_gone(self):
        """Taken out: no Your energy, no Smooth run, no shape; their old settings are let be."""
        for album in range(6):
            self.play(album, range(10), "2026-10-01 20:00", times=2)
        self.mixes.set_settings("max", {"energy": True, "smooth": True, "smooth_count": 4})
        more = self.more()
        self.assertFalse({"energy-high", "energy-low"} & set(more))
        self.assertFalse([m for m in more if m.startswith("smooth-")])
        self.assertFalse([m for m in more.values() if "shape" in m or "ordered" in m])
        self.assertNotIn("energy", self.mixes.settings("max"))




class HowOften(Library):
    """0.86: how often the mixes are made, set by a slider, so they're not made more often than they're listened to;
    at best, around the times there's listening."""

    HOUR = 3600

    def setUp(self):
        super().setUp()
        self.play("rock", "2026-11-10 06:30")
        self.play("piano", "2026-02-02 21:00", songs=range(20), times=3)

    def made_for(self, hours_on):
        self.clock[0] = NOW + int(hours_on * self.HOUR)
        return self.make()["made_for"] - NOW

    def listen_at(self, hours_on):
        self.listens.add("max", [{"id": "rock1", "at": NOW + int(hours_on * self.HOUR), "artist": "Rock Artist 1", "title": "Rock 1", "duration": 200}])

    def test_as_before_unless_the_listener_chooses(self):
        self.assertEqual([self.made_for(h) for h in (0, 5, 30)], [0, 5 * self.HOUR, 30 * self.HOUR])
        self.assertIsNone(self.store.setting(M.PIN + "max"))

    def test_a_set_stays_for_the_hours_chosen(self):
        self.mixes.set_settings("max", {"renew_hours": 24})
        first = self.make()
        self.assertEqual([self.made_for(h) for h in (0, 5, 23.9, 24, 30, 47.9, 48)], [0, 0, 0, 24 * self.HOUR, 24 * self.HOUR, 24 * self.HOUR, 48 * self.HOUR])
        self.clock[0] = NOW + 5 * self.HOUR
        self.mixes.store.set_setting(M.PIN + "max", {"at": NOW})
        keys = lambda got: [m["key"] for s in got["shelves"] for m in s["mixes"]]  # noqa: E731
        self.assertEqual(keys(self.make()), keys(first))  # the same mixes five hours on, whatever the part of the day

    def test_only_when_back_after_a_break_and_never_in_the_middle_of_listening(self):
        self.mixes.set_settings("max", {"renew_listening": True})
        self.assertEqual(self.made_for(0), 0)
        self.assertEqual(self.made_for(9), 0)  # nothing listened to since: the set wasn't used, so it stays
        self.listen_at(9.5)
        self.assertEqual(self.made_for(10), 0)  # listening now: not in the middle of it
        self.assertEqual(self.made_for(11.4), 0)  # under two hours since the last song
        self.assertEqual(self.made_for(12), 12 * self.HOUR)  # back after a break: new ones
        self.assertEqual(self.made_for(13), 12 * self.HOUR)  # asked again and again while away: no new set each time

    def test_both_at_most_that_often_and_only_after_a_break(self):
        self.mixes.set_settings("max", {"renew_hours": 24, "renew_listening": True})
        self.assertEqual(self.made_for(0), 0)
        self.listen_at(1)
        self.assertEqual(self.made_for(12), 0)  # a break, but not a day yet
        self.assertEqual(self.made_for(25), 25 * self.HOUR)

    def test_made_again_by_hand_starts_a_new_set_and_none_is_made_ahead(self):
        self.mixes.set_settings("max", {"renew_hours": 168})
        self.assertEqual(self.made_for(0), 0)
        self.clock[0] = NOW + 3 * self.HOUR
        made = []
        real = self.mixes._made
        self.mixes._made = lambda user, tz, at, *rest, **more: made.append(at - NOW) or real(user, tz, at, *rest, **more)
        self.mixes.asked = {"max": (TZ, None, None, None, M.SIZE, None)}
        self.mixes.ahead()
        self.assertEqual(made, [0])  # the set they have is kept ready; the next part of the day's isn't made
        self.mixes.again("max")
        self.assertEqual(self.made_for(3), 3 * self.HOUR)
        # Without a set yet, the making ahead starts none.
        self.store.set_setting(M.PIN + "max", None)
        del made[:]
        self.mixes.ahead()
        self.assertEqual(made, [])


if __name__ == "__main__":
    unittest.main()
