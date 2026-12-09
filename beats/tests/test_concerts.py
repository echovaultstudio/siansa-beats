"""Concerts by each listener's artists near a town (beats/concerts.py, 0.93): Google's listings read, the month's
searches shared out over the nights, and what's given to the app."""
import datetime
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from beats import concerts as C  # noqa: E402
from beats import listens as L  # noqa: E402
from beats.store import Store  # noqa: E402
from beats.vault import Vault  # noqa: E402


def at(text):
    return int(datetime.datetime.fromisoformat(text).replace(tzinfo=datetime.timezone.utc).timestamp())


def listing(title, start, said, venue="Tavastia", place="Helsinki, Finland", link="https://tickets.example/1"):
    return {"title": title, "date": {"start_date": start, "when": said}, "venue": {"name": venue},
            "address": [venue + ", Urho Kekkosen katu 4", place], "ticket_info": [{"source": "x", "link": link}]}


class Reading(unittest.TestCase):
    today = datetime.date(2026, 12, 9)

    def test_a_day_without_a_year_is_the_next_one(self):
        self.assertEqual(C.when("Mar 14", "Sat, Mar 14, 8 – 11 PM", self.today), ("2027-03-14", "20:00"))
        self.assertEqual(C.when("Dec 20", "Sun, Dec 20, 7:30 PM", self.today), ("2026-12-20", "19:30"))
        self.assertEqual(C.when("Dec 8", "Tue, Dec 8", self.today), ("2026-12-08", ""))  # yesterday: still this year's
        self.assertEqual(C.when("", "Fri, Jan 2, 12 AM", self.today), ("2027-01-02", "00:00"))
        self.assertIsNone(C.when("Tomorrow", "", self.today))
        self.assertIsNone(C.when("Feb 30", "", self.today))

    def test_only_the_artists_own_evenings_are_kept(self):
        found = C.concerts_of("Sleep Token", [
            listing("Sleep Token – Even In Arcadia Tour", "Mar 14", "Sat, Mar 14, 8 PM"),
            listing("Tokens of Sleep: a night of ambient", "Mar 15", "Sun, Mar 15, 8 PM"),  # not theirs
            listing("Jazz at Tavastia", "Mar 16", "Mon, Mar 16, 8 PM"),
        ], self.today)
        self.assertEqual(len(found), 1)
        c = found[0]
        self.assertEqual((c["artist"], c["date"], c["time"], c["venue"], c["city"], c["country"], c["link"]),
                         ("Sleep Token", "2027-03-14", "20:00", "Tavastia", "Helsinki", "Finland", "https://tickets.example/1"))
        self.assertEqual(c["name"], "Sleep Token – Even In Arcadia Tour")
        # A title that's only the name says nothing more.
        self.assertEqual(C.concerts_of("Air", [listing("AIR", "Jan 3", "Sat, Jan 3")], self.today)[0]["name"], "")
        self.assertFalse(C.theirs("Air", "Fair Play live"))


class Areas(unittest.TestCase):
    today = datetime.date(2026, 12, 9)

    def test_the_town_first_then_the_continent(self):
        results = [listing("Band live", "Mar 14", "Sat, Mar 14, 8 PM", "Tavastia", "Helsinki, Finland"),
                   listing("Band live", "Feb 2", "Mon, Feb 2, 8 PM", "Columbiahalle", "Berlin, Germany"),
                   listing("Band live", "Feb 3", "Tue, Feb 3, 8 PM", "Stubb's", "Austin, TX")]
        town_only = C.concerts_of("Band", results, self.today, town="Helsinki")
        self.assertEqual([c["city"] for c in town_only], ["Helsinki"])
        europe = C.concerts_of("Band", results, self.today, town="Helsinki", area="Europe")
        self.assertEqual([(c["city"], c["near"]) for c in europe], [("Helsinki", True), ("Berlin", False)])
        self.assertEqual(C.continent_of("TX"), "North America")
        self.assertEqual(C.continent_of("United Kingdom"), "Europe")
        self.assertEqual(C.continent_of("UK"), "Europe")  # a country, not a US state (Gitar)
        self.assertIsNone(C.continent_of("Atlantis"))

    def test_four_kinds_taken_in_turn(self):
        self.assertEqual(C.interleave([1, 2, 3, 4, 5], ["a", "b", "c"], 2), [1, 2, "a", 3, 4, "b", 5, "c"])


class Nights(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(os.path.join(self.tmp, "beats.db"))
        self.addCleanup(self.store.close)
        self.now = at("2026-12-09T04:00:00")
        vault = Vault(self.tmp)
        self.listens = L.Listens(self.store, vault, now=lambda: self.now)
        self.asked = []
        self.answers = {}
        self.ended = set()  # bands MusicBrainz says have ended
        self.mb = []
        self.concerts = C.Concerts(self.store, self.listens, vault, opener=self.opener, now=lambda: self.now, pause=0)
        artists = [f"Band {n}" for n in range(30)]
        self.listens.add("max", [{"at": self.now - 3600 * (i + 1) - 60 * k, "artist": a, "title": "Song"} for i, a in enumerate(artists) for k in range(30 - i)])
        self.store.set_setting("discover_asked", {"max": self.now})

    def opener(self, request, timeout=None):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(request.full_url).query)
        if "musicbrainz" in request.full_url:
            name = q["query"][0].removeprefix('artist:"').removesuffix('"')
            self.mb.append(name)
            return io.BytesIO(json.dumps({"artists": [{"name": name, "score": 100, "life-span": {"ended": name in self.ended}}]}).encode())
        self.asked.append(q["q"][0])
        assert q["api_key"] == ["secret"] and q["engine"] == ["google_events"]
        artist = q["q"][0].removesuffix(" concerts in Helsinki")
        return io.BytesIO(json.dumps({"events_results": self.answers.get(artist, [])}).encode())

    def test_off_until_a_key_and_a_town_are_set(self):
        self.assertFalse(self.concerts.status()["on"])
        self.assertEqual(self.concerts.night(), 0)
        self.concerts.set("secret", "Helsinki")
        status = self.concerts.status()
        self.assertEqual((status["on"], status["town"], status["key"]), (True, "Helsinki", True))
        self.assertNotIn("secret", json.dumps(self.store.setting(C.SETTING)))  # the key is kept sealed

    def test_each_night_looks_up_the_next_few_artists(self):
        self.concerts.set("secret", "Helsinki")
        self.answers["Band 0"] = [listing("Band 0 live", "Mar 14", "Sat, Mar 14, 8 PM")]
        tonight = self.concerts.shares(["max"], datetime.date(2026, 12, 9))["max"]
        self.assertEqual(tonight, C.BUDGET // 23)  # what's left over the 23 nights left in December
        self.assertEqual(self.concerts.night(), tonight)
        self.assertEqual(self.asked, [f"Band {n} concerts in Helsinki" for n in range(tonight)])  # the most played first
        self.assertEqual(self.concerts.status()["used"], tonight)
        self.concerts.night()  # the next night: the next ones in turn
        self.assertEqual(self.asked[tonight], f"Band {tonight} concerts in Helsinki")
        answer = self.concerts.answer("max")
        self.assertEqual([(c["artist"], c["date"]) for c in answer["concerts"]], [("Band 0", "2027-03-14")])
        self.assertEqual(answer["checked"], len(self.asked))

    def test_the_months_searches_last_to_its_end_however_many_listen(self):
        """Gitar's finding: a share of 240 // 30 ran out on a month's 31st, and more listeners than searches ran it out early."""
        for users in (["max"], [f"u{n}" for n in range(12)]):
            self.store.set_setting(C.SETTING, {"month": "2026-12", "used": 0})
            used = 0
            for day in range(1, 32):
                tonight = sum(self.concerts.shares(users, datetime.date(2026, 12, day)).values())
                used += tonight
                self.store.set_setting(C.SETTING, {"month": "2026-12", "used": used})
            self.assertLessEqual(used, C.BUDGET)
            self.assertGreaterEqual(used, C.BUDGET - 31)  # and nearly all of them are used
        # With more listeners than tonight's searches, they take turns.
        twelve = [f"u{n}" for n in range(12)]
        self.store.set_setting(C.SETTING, {"month": "2026-12", "used": 0})
        a = self.concerts.shares(twelve, datetime.date(2026, 12, 9))
        b = self.concerts.shares(twelve, datetime.date(2026, 12, 10))
        self.assertNotEqual([u for u in twelve if a[u]], [u for u in twelve if b[u]])

    def test_an_artist_that_fails_never_holds_the_turn_up(self):
        """Gitar's finding: a failed search stopped the turn, so the same artists were looked up every night."""
        self.concerts.set("secret", "Helsinki")
        good = self.opener

        def flaky(request, timeout=None):
            if "Band 1 concerts" in request.full_url.replace("+", " "):
                raise OSError("timed out")
            return good(request, timeout)
        self.concerts.open = flaky
        tonight = self.concerts.night()
        self.assertIn("Band 1", self.concerts.status()["error"])
        self.assertEqual(int(self.store.setting(C.NEXT + "max")), tonight + 1)  # past Band 1 too
        self.concerts.night()
        self.assertNotIn("Band 0 concerts in Helsinki", self.asked[tonight:])

    def test_looked_up_now_the_most_played_first_any_time(self):
        """The owner: "trigger the search right away … fetch only top artists first"; "should be able to trigger it any
        time… I need to test it first and can't wait a day"."""
        self.assertFalse(self.concerts.look_now("max", background=False))  # off: nothing to do
        self.concerts.set("secret", "Helsinki")
        self.answers["Band 0"] = [listing("Band 0", "Mar 14", "Sat, Mar 14, 8 PM")]
        self.assertTrue(self.concerts.look_now("max", background=False))
        self.assertEqual(self.asked, [f"Band {n} concerts in Helsinki" for n in range(C.LOOK_NOW)])  # the top 3 only
        self.assertFalse(self.concerts.status()["looking"])
        self.assertEqual(len(self.concerts.answer("max")["concerts"]), 1)
        self.assertTrue(self.concerts.look_now("max", background=False))  # pressed again at once: the next 3
        self.assertEqual(self.asked[C.LOOK_NOW:], [f"Band {n} concerts in Helsinki" for n in range(C.LOOK_NOW, 2 * C.LOOK_NOW)])
        self.assertGreater(self.concerts.nightly(), 0)  # and the night still takes its turn, from there on
        self.assertEqual(self.concerts.status()["used"], len(self.asked))  # all from the month's searches

    def test_the_night_waits_while_look_now_is_looking(self):
        """Gitar, #233: a night that came while Look now looked wasn't marked done unrun."""
        self.concerts.set("secret", "Helsinki")
        with self.concerts._lock:
            self.assertEqual(self.concerts.nightly(), 0)
        self.assertGreater(self.concerts.nightly(), 0)  # the next tick takes it

    def test_why_nothing_was_looked_up_is_said(self):
        with self.assertLogs("siansa_beats.concerts", level="INFO") as said:
            self.concerts.night()
        self.assertIn("no town or SerpApi key", said.output[0])
        self.concerts.set("secret", "Helsinki")
        self.store.set_setting("discover_asked", {})
        with self.assertLogs("siansa_beats.concerts", level="INFO") as said:
            self.concerts.night()
        self.assertIn("nobody to look up for", said.output[0])

    def test_artists_who_stopped_are_left_out(self):
        """0.93.1, the owner: "some of my most played artists aren't even active anymore"."""
        self.concerts.set("secret", "Helsinki")
        self.ended = {"Band 0", "Band 2"}
        self.concerts.look_now("max", background=False)
        self.assertEqual(self.asked[:2], ["Band 1 concerts in Helsinki", "Band 3 concerts in Helsinki"])  # no search spent on them
        self.assertNotIn("Band 0 concerts in Helsinki", self.asked)
        asked = len(self.mb)
        self.concerts.look_now("max", background=False)
        self.assertFalse({"Band 0", "Band 1", "Band 2", "Band 3"} & set(self.mb[asked:]))  # not asked again about those it answered

    def test_an_artist_found_nowhere_rests_a_while(self):
        self.concerts.set("secret", "Helsinki")
        for _ in range(C.EMPTY_LOOKS):
            self.concerts._looked("Band 0", [])
        self.assertTrue(self.concerts.skipped("Band 0", [0, False]))
        self.now += (C.QUIET_DAYS + 1) * 86400
        self.assertFalse(self.concerts.skipped("Band 0", [0, False]))  # looked up again after the rest
        self.concerts._looked("Band 0", [{"id": "x"}])
        self.assertEqual(self.concerts._artist("Band 0")["empty"], 0)

    def test_favourites_genres_and_artists_like_yours_are_looked_up_too(self):
        """The owner, 9 Dec: favourites from the music server, the genres played most lately, artists like theirs."""
        class Servers:
            def all(self):
                return [{"id": "main", "user": "Max", "name": "Navidrome"}, {"id": "kids", "user": "Kids", "name": "Kids"}]

            def client(self, server_id):
                class Client:
                    def favourite_artists(self):
                        return {"main": ["Starred Band", "Band 0"], "kids": ["Baby Shark Band"]}[server_id]
                return Client()

        class Discover:
            def kept(self, user):
                return 1, {"artists": [{"name": "Like Band", "because": ["Band 0"]}]}
        self.concerts.servers, self.concerts.discover = Servers(), Discover()
        names = self.concerts.artists("max")
        self.assertIn(("Starred Band", ""), names)  # max's favourites, not Kids'
        self.assertNotIn("Baby Shark Band", [n for n, _ in names])
        self.assertIn(("Like Band", "Band 0"), names)
        self.assertEqual(names[:2], [("Band 0", ""), ("Band 1", "")])  # the most played still first
        self.assertEqual([n for n, _ in names].count("Band 0"), 1)  # a favourite already played is there once
        self.concerts.servers = None  # read once a day: kept

    def test_artists_of_the_genres_played_lately(self):
        song = {"duration": 200.0, "suffix": "flac", "path": None, "tag_bpm": None}
        self.store.add_songs([{**song, "id": "p1", "title": "Played", "artist": "Band 0", "album": "A"},
                              {**song, "id": "q1", "title": "One", "artist": "Quiet Metal Band", "album": "B"},
                              {**song, "id": "q2", "title": "Two", "artist": "Quiet Metal Band", "album": "B"},
                              {**song, "id": "j1", "title": "Jazz", "artist": "Jazz Trio", "album": "C"}])
        with self.store._write():
            self.store.db.executemany("INSERT INTO genres (song_id, source, label, weight) VALUES (?, 'sound', ?, 0.9)",
                                      [("p1", "Rock---Metal"), ("q1", "Rock---Metal"), ("q2", "Rock---Metal"), ("j1", "Jazz---Bebop")])
        self.store.library_changes += 1
        self.listens.add("max", [{"at": self.now - 600 * k, "artist": "Band 0", "title": "Played"} for k in range(5)])
        genre = self.concerts.genre_artists("max")
        self.assertIn("Quiet Metal Band", [n for n, _ in genre])  # in the genre played lately, played less
        self.assertNotIn("Jazz Trio", [n for n, _ in genre])  # not a genre played lately
        self.assertIn(("Quiet Metal Band", ""), self.concerts.artists("max"))

    def test_an_artist_found_playing_gets_their_picture(self):
        """0.93.3, the owner: "No picture"."""
        asked = []

        class Deezer:
            def find(self, name):
                asked.append(name)
                return {"photo": f"https://pictures.example/{name}.jpg"}

        class Discover:
            deezer = Deezer()

            def kept(self, user):
                return 0, {}
        self.concerts.discover = Discover()
        self.concerts.set("secret", "Helsinki")
        self.answers["Band 0"] = [listing("Band 0", "Mar 14", "Sat, Mar 14, 8 PM")]
        self.concerts.look_now("max", background=False)
        self.assertEqual(asked, ["Band 0"])  # only those found playing
        self.assertEqual(self.concerts.answer("max")["concerts"][0]["photo"], "https://pictures.example/Band 0.jpg")
        self.concerts._looked("Band 0", [{"id": "x"}])  # their row changes: the picture stays, not asked again
        self.assertEqual(asked, ["Band 0"])
        self.assertEqual(self.concerts.photo("Band 0"), "https://pictures.example/Band 0.jpg")

    def test_off_marks_nothing_done(self):
        self.assertEqual(self.concerts.nightly(), 0)  # no key yet
        self.concerts.set("secret", "Helsinki")
        self.assertGreater(self.concerts.nightly(), 0)  # set: looked up at the next turn, not tomorrow

    def test_once_a_night_and_never_past_the_months_searches(self):
        self.concerts.set("secret", "Helsinki")
        self.assertGreater(self.concerts.nightly(), 0)
        self.assertEqual(self.concerts.nightly(), 0)  # done for tonight
        saved = dict(self.store.setting(C.SETTING))
        saved.update(month="2026-12", used=C.BUDGET)
        self.store.set_setting(C.SETTING, saved)
        self.now += 86400
        self.asked.clear()
        self.assertEqual(self.concerts.nightly(), 0)
        self.assertEqual(self.asked, [])
        self.assertIn("used up", self.concerts.status()["error"])

    def test_concerts_gone_by_and_another_town_are_left_out(self):
        self.concerts.set("secret", "Helsinki")
        self.answers["Band 0"] = [listing("Band 0", "Dec 10", "Thu, Dec 10, 8 PM")]
        self.concerts.night()
        self.assertEqual(len(self.concerts.answer("max")["concerts"]), 1)
        self.now += 3 * 86400  # it's been
        self.assertEqual(self.concerts.answer("max")["concerts"], [])
        self.now -= 3 * 86400
        self.concerts.set(town="Tampere")  # what was found was Helsinki's
        self.assertEqual(self.concerts.answer("max")["concerts"], [])
        self.concerts.set(forget=True)
        self.assertFalse(self.concerts.status()["on"])

    def test_a_key_turned_away_says_so(self):
        import urllib.error

        def refuse(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)
        self.concerts.open = refuse
        self.concerts.set("secret", "Helsinki")
        self.assertEqual(self.concerts.night(), 0)
        self.assertIn("key", self.concerts.status()["error"])


if __name__ == "__main__":
    unittest.main()
