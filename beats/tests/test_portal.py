"""The Portal (beats/portal.py): a stretch of a listener's listening as sides, where it's heading, then and now,
forgotten favourites, the times of the week, the charts and a map."""

import os
import sys
import time
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from beats import log  # noqa: E402
from beats import mixes as M  # noqa: E402
from beats import portal as P  # noqa: E402
from test_mixes import NOW, TZ, Library, at  # noqa: E402


class Words(unittest.TestCase):
    def test_a_part_of_the_week_as_people_say_it(self):
        self.assertEqual(P.slot_name("morning", "weekdays"), "Weekday mornings")
        self.assertEqual(P.slot_name("night", "weekend"), "Weekend nights")

    def test_what_a_move_is_called(self):
        self.assertEqual(P.heading_words((118, 128), (0.4, 0.6), (0.6, 0.4)), "Faster, more energy, darker")
        self.assertEqual(P.heading_words((128, 118), (0.6, 0.4), (0.4, 0.6)), "Slower, calmer, brighter")
        # Hardly moved, or unknown: not said.
        self.assertEqual(P.heading_words((120, 121), (0.5, 0.52), (None, 0.9)), "Steady")
        self.assertEqual(P.heading_words((None, 128), (0.2, 0.8), (0.5, 0.5)), "More energy")

    def test_songs_flat_on_a_page(self):
        rng = np.random.default_rng(3)
        vectors = rng.normal(0, 1, (40, 16)).astype(np.float32)
        points, place = P.flat(vectors)
        self.assertEqual(points.shape, (40, 2))
        self.assertTrue((points >= 0).all() and (points <= 1).all())
        self.assertAlmostEqual(place(vectors[5])[0], float(points[5][0]), places=3)
        again, _ = P.flat(vectors)
        self.assertTrue(np.array_equal(points, again))  # the same every time
        few, nowhere = P.flat(vectors[:2])
        self.assertEqual((few.tolist(), nowhere(vectors[0])), ([[0, 0], [0, 0]], (0.0, 0.0)))


class ThePortal(Library):
    def setUp(self):
        super().setUp()
        self.portal = P.Portal(self.mixes, now=lambda: self.clock[0])

    def listened(self):
        """A year of piano in the mornings, then rock at weekday evenings these last weeks, and techno a year ago."""
        self.play("techno", "2025-11-10 21:00", times=4)
        self.play("piano", "2026-03-02 07:00", times=6)
        self.play("rock", "2026-10-26 19:00", times=3)

    def kinds_of(self, mix):
        return {s["id"].rstrip("0123456789") for s in mix["songs"]}

    def test_nothing_listened_to_is_an_empty_portal(self):
        made = self.portal.make("max", TZ)
        self.assertEqual((made["sides"], made["heading"], made["then_now"], made["forgotten"], made["times"], made["charts"]),
                         ([], None, [], None, [], []))
        self.assertEqual(made["map"], {"points": [], "all": None, "now": None})

    def test_listens_come_before_any_songs_sound_is_known(self):
        """A new installation: what's played is known from the first song on, how it sounds once songs are analysed."""
        with self.store._write():
            self.store.db.execute("DELETE FROM sound")
        self.store._sound_changed()
        self.listened()
        for server in (None, "main"):
            made = self.portal.make("max", TZ, server=server, stretch="all")
            self.assertEqual((made["songs"], made["listens"], made["sides"]), (0, 0, []))

    def test_a_range_it_doesnt_know_is_refused(self):
        with self.assertRaises(ValueError):
            self.portal.make("max", TZ, stretch="week")

    def test_the_sides_of_all_the_listening(self):
        self.listened()
        made = self.portal.make("max", TZ, stretch="all")
        sides = made["sides"]
        self.assertEqual(len(sides), 3)
        self.assertEqual(sorted(next(iter(self.kinds_of(s))) for s in sides), ["piano", "rock", "techno"])
        for side in sides:
            self.assertEqual(len(self.kinds_of(side)), 1)  # a side is one kind of music
            self.assertTrue(0 <= side["x"] <= 1 and 0 <= side["y"] <= 1)
            self.assertTrue(side["key"].endswith("-portal-all-" + side["id"]))
            self.assertIn("api/mixes/cover/", side["cover"])
            self.assertTrue(side["cover_named"])
        self.assertAlmostEqual(sum(s["share"] for s in sides), 1.0, places=2)
        self.assertEqual(sides[0]["share"], max(s["share"] for s in sides))  # the most played first
        piano = next(s for s in sides if self.kinds_of(s) == {"piano"})
        self.assertEqual(piano["when"], {"part": "early", "days": "weekdays", "said": "Weekday early mornings"})

    def test_a_stretch_holds_only_its_own_days(self):
        self.listened()
        made = self.portal.make("max", TZ, stretch="90")
        self.assertEqual({k for s in made["sides"] for k in self.kinds_of(s)}, {"rock"})
        self.assertEqual({p["id"].rstrip("0123456789") for p in made["map"]["points"]}, {"rock"})

    def test_where_the_listening_is_heading(self):
        self.listened()
        heading = self.portal.make("max", TZ, stretch="all")["heading"]
        # Piano before, rock lately: more energy, and brighter.
        self.assertEqual(heading["said"], "More energy, brighter")
        self.assertLess(heading["energy"][0], heading["energy"][1])
        self.assertEqual(heading["mix"]["name"], "Next steps")
        # Mostly songs played little: none of the piano played six times.
        self.assertNotIn("piano", self.kinds_of(heading["mix"]))
        self.assertLessEqual(heading["mix"]["own"], round(len(heading["mix"]["songs"]) * 0.2) + 1)

    def test_then_and_now(self):
        self.listened()
        then, now = self.portal.make("max", TZ, stretch="all")["then_now"]
        self.assertEqual((then["label"], now["label"]), ("November 2025", "November 2026"))
        self.assertEqual((self.kinds_of(then["mix"]), self.kinds_of(now["mix"])), ({"techno"}, {"rock"}))
        self.assertEqual(then["mix"]["name"], "November 2025")

    def test_forgotten_favourites(self):
        self.listened()
        forgotten = self.portal.make("max", TZ, stretch="all")["forgotten"]
        self.assertEqual(forgotten["name"], "Forgotten favourites")
        self.assertLessEqual(self.kinds_of(forgotten), {"techno", "piano"})
        self.assertIn("techno", self.kinds_of(forgotten))
        self.assertTrue(all(s["own"] for s in forgotten["songs"]))

    def test_the_times_of_the_week(self):
        self.listened()
        times = self.portal.make("max", TZ, stretch="all")["times"]
        self.assertEqual([t["share"] for t in times], sorted((t["share"] for t in times), reverse=True))  # the busiest first
        early = next(t for t in times if t["said"] == "Weekday early mornings")
        self.assertEqual((self.kinds_of(early["mix"]), early["hours"], early["mix"]["name"]), ({"piano"}, "05:00–09:00", "Weekday early mornings"))
        self.assertIn("Weekday evenings", {t["said"] for t in times})
        self.assertLessEqual(len(times), P.TIMES)

    def test_the_charts_play_a_genre_alone(self):
        self.listened()
        for kind in ("piano", "rock", "techno"):
            for n in range(60):
                self.store.db.execute("INSERT OR REPLACE INTO genres VALUES (?, 'sound', ?, 0.9)", (f"{kind}{n}", f"Family---{kind.title()}"))
        self.store.db.commit()
        charts = self.portal.make("max", TZ, stretch="all")["charts"]
        self.assertEqual([c["genre"] for c in charts], ["Piano", "Techno", "Rock"])
        self.assertAlmostEqual(sum(c["share"] for c in charts), 1.0, places=2)
        for chart in charts:
            self.assertEqual(self.kinds_of(chart["mix"]), {chart["genre"].lower()})
            self.assertEqual(chart["mix"]["name"], f"{chart['genre']}, your way")

    def test_the_map_marks_each_song_with_its_side(self):
        self.listened()
        made = self.portal.make("max", TZ, stretch="all")
        points = made["map"]["points"]
        self.assertEqual(len(points), 90)
        by_side = {}
        for p in points:
            by_side.setdefault(p["side"], set()).add(p["id"].rstrip("0123456789"))
        self.assertEqual(sorted(map(sorted, by_side.values())), [["piano"], ["rock"], ["techno"]])
        self.assertEqual(len(made["map"]["all"]), 2)
        self.assertNotEqual(made["map"]["all"], made["map"]["now"])  # the last weeks sit elsewhere than the year

    def test_its_mixes_are_kept_and_made_once_a_day(self):
        self.listened()
        made = self.portal.make("max", TZ, stretch="all")
        side = made["sides"][0]
        kept = self.mixes.kept("max", side["key"])
        self.assertEqual((kept[0]["name"], kept[0]["songs"]), (side["name"], [s["id"] for s in side["songs"]]))
        self.assertEqual(self.portal.make("max", TZ, stretch="all")["sides"], made["sides"])
        self.clock[0] = NOW + 86400  # another day: other songs around the same ones
        self.assertNotEqual(self.portal.make("max", TZ, stretch="all")["sides"][0]["key"], side["key"])

    def test_a_song_skipped_weighs_less(self):
        self.listened()
        before = self.portal.make("max", TZ, stretch="all")["sides"]
        self.listens.add_skips("max", [{"id": "rock0", "at": at("2026-11-16 19:00")}] * 4)
        self.clock[0] = NOW + 60  # the same day: the skips alone make it again
        after = self.portal.make("max", TZ, stretch="all")["sides"]
        share = lambda sides: next(s["share"] for s in sides if self.kinds_of(s) == {"rock"})  # noqa: E731
        self.assertLess(share(after), share(before))

    def test_the_one_there_is_is_given_while_its_made_again_behind(self):
        """1.4.5: a look after a skipped song or 500 more listens waited for it, seconds on a big library."""
        self.portal.behind = True
        self.listened()
        look = lambda: self.portal.make("max", TZ, stretch="all")["sides"]  # noqa: E731
        before = look()
        self.listens.add_skips("max", [{"id": "rock0", "at": at("2026-11-16 19:00")}] * 4)
        with self.portal._one:  # nothing can be made while this holds: neither look waits for it
            self.assertEqual([look(), look()], [before, before])
        end = time.monotonic() + 10
        while self.portal._again and time.monotonic() < end:
            time.sleep(0.01)
        share = lambda sides: next(s["share"] for s in sides if self.kinds_of(s) == {"rock"})  # noqa: E731
        self.assertLess(share(look()), share(before))
        self.assertEqual(self.portal._again, set())  # and it's not made a third time

    def test_every_stretch_is_made_before_anyone_looks(self):
        self.listened()
        making, made, drawn = self.portal._make, [], []

        def counted(user, tz, at, server, stretch, size, *rest):
            made.append((user, tz, server, stretch, size))
            return making(user, tz, at, server, stretch, size, *rest)
        self.portal._make = counted
        self.mixes.covers_ahead = lambda user, answer, sizes: drawn.append((user, {m["key"] for shelf in answer["shelves"] for m in shelf["mixes"]}, sizes))
        self.assertEqual(self.portal.ahead(default_tz=TZ, listener="max"), 3)
        self.assertEqual(made, [("max", TZ, None, stretch, M.SIZE) for stretch in ("90", "year", "all")])
        self.assertEqual(self.portal.ahead(default_tz=TZ, listener="max"), 0)  # all there
        for (user, keys, sizes), stretch in zip(drawn, P.RANGES):
            answer = self.portal.make("max", TZ, stretch=stretch)
            self.assertEqual((user, keys, sizes), ("max", {m["key"] for m in self.portal._mixes_of(answer)}, P.COVERS_LOOKED))
        # As the app asks for them too: it waited for each to be drawn (1.9.1).
        self.assertLessEqual({s for s in M.COVERS_AHEAD if s[2] == "none"}, set(P.COVERS_LOOKED))
        self.assertEqual(len(made), 3)  # no look had to make one
        # From then on for whoever looked, the way they did: once a day.
        self.portal.make("johanna", "UTC", stretch="year", size=30)
        del made[:]
        self.assertEqual(self.portal.ahead(default_tz=TZ), 2)
        self.assertEqual(made, [("johanna", "UTC", None, stretch, 30) for stretch in ("90", "all")])
        self.clock[0] += 86400
        self.assertEqual(self.portal.ahead(default_tz=TZ), 6)

    def test_one_that_goes_wrong_doesnt_keep_the_others_from_being_made(self):
        self.listened()
        making = self.portal._make
        self.portal._make = lambda *asked: making(*asked) if asked[4] != "90" else 1 / 0
        with self.assertLogs(log.logger, "ERROR"):
            self.assertEqual(self.portal.ahead(default_tz=TZ, listener="max"), 2)
        self.assertEqual(P.Portal(self.mixes).ahead(default_tz=TZ, listener="nobody"), 3)  # nothing of theirs: the one with most listens

    def test_only_the_last_who_looked_are_made_ahead(self):
        for n in range(P.LOOKED + 2):
            self.portal.make(f"listener{n}", TZ, stretch="90")
        self.portal.make("listener2", TZ, stretch="year")
        self.assertEqual(list(self.portal.looked), [*(f"listener{n}" for n in range(3, P.LOOKED + 2)), "listener2"])
        self.assertLessEqual(len(self.portal._kept), P.KEPT)

    def test_a_song_analysed_meanwhile_doesnt_move_what_its_made_from(self):
        self.listened()
        flat, came = P.flat, []

        def analysed(vectors):  # one song more, in the middle of it
            if not came:
                came.append(self.store.add_song({"id": "a-new-one", "title": "New", "artist": "New", "album": "", "duration": 200, "suffix": "mp3",
                                                 "tag_bpm": None, "genres": []}))
                self.store.save_sound([{"song_id": "a-new-one", "musicnn": np.ones(200, np.float32).tobytes()}])
            return flat(vectors)
        with mock.patch.object(P, "flat", analysed):
            made = self.portal.make("max", TZ, stretch="all")
        self.assertEqual((came, sorted(next(iter(self.kinds_of(s))) for s in made["sides"])), (["a-new-one"], ["piano", "rock", "techno"]))
        self.assertEqual(self.sound.count(), 181)

    def test_songs_past_the_map_count_to_the_side_they_sound_like(self):
        self.listened()
        with mock.patch.object(P, "MAP_SONGS", 45):  # half of the 90 songs played
            made = self.portal.make("max", TZ, stretch="all")
        self.assertEqual(len(made["map"]["points"]), 45)
        self.assertAlmostEqual(sum(s["share"] for s in made["sides"]), 1.0, places=2)
        self.assertEqual([s["share"] for s in made["sides"]], sorted((s["share"] for s in made["sides"]), reverse=True))

    def test_a_skipped_song_isnt_a_find_of_then_and_now(self):
        self.listened()
        self.play("rock", "2025-11-12 19:00", times=2)  # a month a year ago to compare with
        first = self.portal.make("max", TZ, stretch="all")["then_now"]
        finds = [s["id"] for x in first for s in x["mix"]["songs"] if not s["own"]]
        self.assertTrue(first)
        for song in finds[:3]:
            self.listens.add_skips("max", [{"id": song, "at": at("2026-11-16 19:00")}] * 4)
        again = self.portal.make("max", TZ, stretch="all")["then_now"]
        left = {s["id"] for x in again for s in x["mix"]["songs"] if not s["own"]}
        self.assertFalse(left & set(finds[:3]))

    def test_a_stretch_with_nothing_earlier_tells_no_move(self):
        self.play("techno", "2025-11-10 21:00", times=4)  # long before the 90 days
        self.play("rock", "2026-10-26 19:00", times=3)
        self.assertIsNone(self.portal.make("max", TZ, stretch="90")["heading"])


if __name__ == "__main__":
    unittest.main()
