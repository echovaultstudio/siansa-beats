"""On this day (beats/on_this_day.py): a year ago today, this month last year, last month and last year as lists to play,
from the listening history alone."""

import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from beats import on_this_day as O  # noqa: E402
from test_mixes import NOW, TZ, Library, at  # noqa: E402


class LooksBack(unittest.TestCase):
    def looks(self, *day):
        return [(which, first.isoformat(), end.isoformat()) for which, first, end in O.looks_back(datetime.date(*day))]

    def test_what_a_day_looks_back_on(self):
        self.assertEqual(self.looks(2026, 12, 23), [
            ("day", "2025-12-23", "2025-12-24"), ("year_ago", "2025-12-01", "2026-01-01"),
            ("last_month", "2026-11-01", "2026-12-01"), ("last_year", "2025-01-01", "2026-01-01")])

    def test_in_january_last_month_is_last_years(self):
        self.assertEqual(self.looks(2026, 1, 1)[1:], [
            ("year_ago", "2025-01-01", "2025-02-01"), ("last_month", "2025-12-01", "2026-01-01"), ("last_year", "2025-01-01", "2026-01-01")])

    def test_a_leap_day_looks_back_on_the_day_before_march(self):
        self.assertEqual(self.looks(2028, 2, 29)[0], ("day", "2027-02-28", "2027-03-01"))
        self.assertEqual(self.looks(2029, 2, 28)[1], ("year_ago", "2028-02-01", "2028-03-01"))  # a February of 29 days, whole

    def test_what_each_is_called(self):
        named = {which: O.words(which, first)[:2] for which, first, _ in O.looks_back(datetime.date(2026, 12, 23))}
        self.assertEqual(named, {
            "day": ("A year ago today", "23 December 2025"), "year_ago": ("December, last year", "December 2025"),
            "last_month": ("Last month", "November 2026"), "last_year": ("Your 2025", "2025")})


class TheLists(Library):
    """NOW is 17 November 2026, 06:40 in Helsinki."""

    def setUp(self):
        super().setUp()
        self.today = O.OnThisDay(self.mixes, now=lambda: self.clock[0])

    def lists(self, **more):
        made = self.today.make("max", TZ, server="main", **more)
        return {m["id"]: m for m in made["lists"]}

    def heard(self, song, when, times=1, artist=None):
        kind, n = song.rstrip("0123456789"), int(song.lstrip("abcdefghijklmnopqrstuvwxyz"))
        self.listens.add("max", [{"id": song, "at": at(when) + t * 240, "artist": artist or f"{kind.title()} Artist {n % 30}",
                                  "title": f"{kind.title()} {n}", "duration": 200} for t in range(times)])

    def test_nothing_listened_to_is_nothing_to_look_back_on(self):
        self.assertEqual(self.today.make("max", TZ, server="main"), {"user": "max", "tz": TZ, "day": "2026-11-17", "lists": []})
        self.assertEqual(self.today.make("", TZ, server="main")["lists"], [])

    def test_the_most_played_first_each_with_how_often(self):
        for n, times in ((1, 2), (2, 5), (3, 1)):
            self.heard(f"rock{n}", "2025-11-17 12:00", times)
        day = self.lists()["day"]
        self.assertEqual([(s["id"], s["plays"]) for s in day["songs"]], [("rock2", 5), ("rock1", 2), ("rock3", 1)])
        self.assertEqual((day["name"], day["about"], day["listens"], day["year"], day["month"]), ("A year ago today", "17 November 2025", 8, 2025, 11))
        self.assertEqual([(p["name"], p["plays"], p["song"]) for p in day["people"]],
                         [("Rock Artist 2", 5, "rock2"), ("Rock Artist 1", 2, "rock1"), ("Rock Artist 3", 1, "rock3")])

    def test_a_day_is_the_listeners_own(self):
        """Half past midnight in Helsinki is still the day before in Berlin."""
        for n in range(3):
            self.heard(f"rock{n}", "2025-11-17 00:30")
        self.assertIn("day", self.lists())
        self.assertNotIn("day", {m["id"] for m in self.today.make("max", "Europe/Berlin", server="main")["lists"]})
        # And the day turns on that clock: asked an hour before midnight there, it's still the day before.
        self.clock[0] = at("2026-11-17 23:30")
        self.assertEqual((self.today.make("max", TZ, server="main")["day"], self.today.make("max", "Asia/Tokyo", server="main")["day"]), ("2026-11-17", "2026-11-18"))

    def test_too_few_songs_make_no_list(self):
        self.heard("rock1", "2025-11-17 12:00", 9)
        self.heard("rock2", "2025-11-17 13:00")
        self.assertEqual(self.lists(), {})
        self.heard("rock3", "2025-11-17 14:00")
        self.assertEqual(list(self.lists()), ["day"])  # three are enough for a day, and not for a month
        self.heard("rock4", "2025-11-20 14:00")
        self.heard("rock5", "2025-11-20 14:00")
        self.assertEqual(list(self.lists()), ["day", "year_ago", "last_year"])

    def test_songs_no_longer_here_are_left_out(self):
        for n in range(4):
            self.heard(f"rock{n}", "2025-11-17 12:00")
        self.listens.add("max", [{"id": None, "at": at("2025-11-17 15:00"), "artist": "Someone", "title": "Not in the library", "duration": 200}])
        self.store.db.execute("DELETE FROM links WHERE song_id='rock0'")
        self.store.db.commit()
        self.assertEqual({s["id"] for s in self.lists()["day"]["songs"]}, {"rock1", "rock2", "rock3"})
        self.assertEqual({m["id"] for m in self.today.make("max", TZ, server="elsewhere")["lists"]}, set())  # a server that has none of them

    def test_a_song_under_two_titles_is_one(self):
        for n in range(3):
            self.heard(f"rock{n}", "2025-11-17 12:00")
        self.listens.add("max", [{"id": "rock1", "at": at("2025-11-17 16:00"), "artist": "Rock Artist 1", "title": "Rock 1 (Remastered)", "duration": 200}])
        self.assertEqual([(s["id"], s["plays"]) for s in self.lists()["day"]["songs"]][0], ("rock1", 2))
        self.assertEqual(len(self.lists()["day"]["songs"]), 3)

    def test_fifty_songs_at_most(self):
        self.play("rock", "2025-11-03 09:00", songs=range(60))
        made = self.lists()
        self.assertEqual((len(made["year_ago"]["songs"]), made["year_ago"]["listens"]), (O.SONGS, 60))

    def test_no_two_covers_lead_with_the_same_artist(self):
        """The same favourite all year: their picture is on the first list's cover, the next ones show who comes after."""
        self.heard("rock1", "2025-11-17 12:00", 9)
        for n in range(2, 7):
            self.heard(f"rock{n}", "2025-11-17 14:00", 8 - n)
        made = self.lists()
        leads = {which: self.mixes.kept("max", m["key"])[0]["cover"]["songs"][0] for which, m in made.items()}
        self.assertEqual(leads, {"day": "rock1", "year_ago": "rock2", "last_year": "rock3"})
        self.assertEqual({m["people"][0]["name"] for m in made.values()}, {"Rock Artist 1"})  # who was played most is said as it was

    def test_each_is_kept_with_a_cover_of_its_own(self):
        for n in range(6):
            self.heard(f"rock{n}", "2025-11-17 12:00")
        made = self.lists()
        day = made["day"]
        self.assertEqual(day["key"], "2026-11-17-memory-day")
        self.assertTrue(day["cover"].startswith("api/mixes/cover/2026-11-17-memory-day?user=max&v="), day["cover"])
        self.assertNotIn("design", day)
        kept = self.mixes.kept("max", day["key"])[0]
        self.assertEqual((kept["name"], kept["songs"], kept["cover"]["look"]), ("A year ago today", [s["id"] for s in day["songs"]], "portrait"))
        self.assertEqual(self.lists(apart="nd-2")["day"]["key"], "2026-11-17-memory-day@nd-2")  # with several servers, each its own

    def test_made_once_a_day_and_again_when_the_history_changes(self):
        for n in range(3):
            self.heard(f"rock{n}", "2025-11-17 12:00")
        self.lists()
        made = []
        whole = self.today._make
        self.today._make = lambda *a: made.append(1) or whole(*a)
        self.heard("techno1", "2026-11-17 06:00")  # a listen of today changes nothing that's over
        self.lists()
        self.assertEqual(made, [])
        self.heard("rock3", "2025-11-17 13:00")  # one brought in from back then does
        self.assertEqual(len(self.lists()["day"]["songs"]), 4)
        self.clock[0] = NOW + 86400
        self.assertNotIn("day", self.lists())
        self.assertEqual(len(made), 2)

    def test_a_guest_isnt_named_for_a_song_that_isnt_theirs(self):
        self.store.db.execute("UPDATE songs SET artists=? WHERE id='rock1'", ('["Rock Artist 1", "A Guest"]',))
        self.store.db.commit()
        self.store.library_changes += 1
        for n in range(1, 4):
            self.heard(f"rock{n}", "2025-11-17 12:00", 4 - n)
        self.assertEqual([p["name"] for p in self.lists()["day"]["people"]], ["Rock Artist 1", "Rock Artist 2", "Rock Artist 3"])


if __name__ == "__main__":
    unittest.main()
