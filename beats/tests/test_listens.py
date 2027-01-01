"""The listening history (beats/listens.py): listens kept once, exports of Koito, Last.fm and ListenBrainz read, the
numbers of a month or a year on the listener's clock, and listens sent on to Last.fm."""

import datetime
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from beats import listens as L  # noqa: E402
from beats.store import Store  # noqa: E402
from beats.vault import Vault  # noqa: E402
from test_service import Service  # noqa: E402
import fakes  # noqa: E402


def at(text):
    """Seconds since 1970 of ``text`` (UTC)."""
    return int(datetime.datetime.fromisoformat(text).replace(tzinfo=datetime.timezone.utc).timestamp())


class FakeLastFm(L.LastFm):
    """Last.fm's stand-in: keeps what it's sent; ``fail`` is the error it answers with."""

    def __init__(self):
        super().__init__()
        self.sent, self.playing, self.signed_in, self.fail, self.loved = [], [], [], None, []
        self.sent_rows = []

    def session(self, api_key, secret, name, password):
        if password != "right":
            raise L.LastFmError("Last.fm: Authentication Failed - You do not have permissions to access the service", 4)
        self.signed_in.append((api_key, secret, name))
        return "session-" + name

    def scrobble(self, keys, rows):
        if self.fail:
            raise self.fail
        assert keys == {"api_key": "key", "secret": "shh!", "session": "session-max"}, keys
        self.sent.append([(r["at"], r["artist"], r["title"]) for r in rows])
        self.sent_rows.append(rows)

    def now_playing(self, keys, row):
        self.playing.append((row["artist"], row["title"]))

    def love(self, keys, artist, title, loved=True):
        self.loved.append((artist, title, loved))


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def read(self, name, content):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content if isinstance(content, str) else json.dumps(content))
        kind, rows = L.read_export(path)
        return kind, list(rows)

    def test_koitos_export(self):
        alias = lambda name, primary=True: {"alias": name, "source": "Canonical", "is_primary": primary}  # noqa: E731
        kind, rows = self.read("koito_export.json", {"version": "1", "exported_at": "2026-11-11T10:00:00Z", "user": "max", "listens": [
            {"listened_at": "2022-01-08T22:32:08Z", "client": "Siansa",
             "track": {"mbid": None, "duration": 354, "aliases": [alias("Every Wave", False), alias("Every Wave To Ever Rise")]},
             "album": {"image_url": "", "mbid": None, "aliases": [alias("LP3")], "various_artists": False},
             "artists": [{"mbid": None, "is_primary": False, "aliases": [alias("Elizabeth Powell")]},
                         {"mbid": None, "is_primary": True, "aliases": [alias("American Football")]}]}]})
        self.assertEqual(kind, "koito")
        self.assertEqual(rows, [{"at": at("2022-01-08T22:32:08"), "artist": "American Football", "title": "Every Wave To Ever Rise",
                                 "album": "LP3", "duration": 354, "client": "Siansa"}])

    def test_last_fms_exports(self):
        track = {"artist": {"mbid": "", "#text": "Röyksopp"}, "album": {"mbid": "", "#text": "Melody A.M."},
                 "name": "Eple", "mbid": "", "image": [], "date": {"uts": "1262304000", "#text": "01 Jan 2010, 00:00"}}
        playing = {"artist": {"#text": "Now"}, "name": "Playing", "album": {"#text": ""}, "@attr": {"nowplaying": "true"}}
        want = [{"at": 1262304000, "artist": "Röyksopp", "title": "Eple", "album": "Melody A.M."}]
        # The export tool's JSON: pages of Last.fm's own answer (what's playing while it ran isn't a listen).
        self.assertEqual(self.read("recenttracks-max.json", [{"track": [playing, track]}]), ("lastfm", want))
        self.assertEqual(self.read("pages.json", [[track]]), ("lastfm", want))
        # Its CSV, and the older tool's four columns without a first line.
        self.assertEqual(self.read("a.csv", "uts,utc_time,artist,artist_mbid,album,album_mbid,track,track_mbid\n"
                                            '1262304000,"01 Jan 2010, 00:00",Röyksopp,,Melody A.M.,,Eple,\n'), ("lastfm", want))
        self.assertEqual(self.read("b.csv", "Röyksopp,Melody A.M.,Eple,01 Jan 2010 00:00\n"), ("lastfm", want))
        # Another site's JSON: milliseconds.
        self.assertEqual(self.read("stats.json", {"username": "max", "scrobbles": [
            {"track": "Eple", "artist": "Röyksopp", "album": "Melody A.M.", "date": 1262304000000}]}), ("lastfm", want))

    def test_listenbrainz_export(self):
        listen = {"listened_at": 1262304000, "track_metadata": {"artist_name": "Röyksopp", "track_name": "Eple",
                  "release_name": "Melody A.M.", "additional_info": {"duration_ms": 216000, "media_player": "Siansa"}}}
        want = [{"at": 1262304000, "artist": "Röyksopp", "title": "Eple", "album": "Melody A.M.", "duration": 216, "client": "Siansa"}]
        self.assertEqual(self.read("lb.json", [listen]), ("listenbrainz", want))
        self.assertEqual(self.read("lb.jsonl", json.dumps(listen) + "\n" + json.dumps(listen) + "\n")[1], want * 2)

    def test_a_file_thats_none_of_them_says_so(self):
        for name, content in (("x.json", {"hello": 1}), ("x.csv", "one,two\n1,2\n"), ("x.json", "{broken")):
            with self.assertRaises(L.CantRead):
                self.read(name, content)
        with open(os.path.join(self.tmp, "x.zip"), "wb") as f:
            f.write(b"PK\x03\x04rest")
        with self.assertRaisesRegex(L.CantRead, "unpack"):
            L.read_export(os.path.join(self.tmp, "x.zip"))


class History(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(os.path.join(self.tmp, "beats.db"))
        self.addCleanup(self.store.close)
        self.now = at("2026-11-11T12:00:00")
        self.lastfm = FakeLastFm()
        self.listens = L.Listens(self.store, Vault(self.tmp), self.lastfm, now=lambda: self.now)

    def row(self, when, artist="Röyksopp", title="Eple", **more):
        return {"at": at(when), "artist": artist, "title": title, **more}

    def test_a_listen_is_kept_once_however_its_written(self):
        first = self.listens.add("max", [self.row("2026-11-01T10:00:00"), self.row("2026-11-01T10:00:00", "RÖYKSOPP", "eple!")])
        self.assertEqual(first, {"kept": 1, "known": 1, "skipped": 0})
        again = self.listens.add("max", [self.row("2026-11-01T10:00:00")], source="lastfm")  # the same listen in an export
        self.assertEqual(again, {"kept": 0, "known": 1, "skipped": 0})
        other = self.listens.add("kids", [self.row("2026-11-01T10:00:00")])  # another listener's is their own
        self.assertEqual(other["kept"], 1)
        bad = self.listens.add("max", [{"at": None, "artist": "A", "title": "B"}, self.row("2026-11-01T10:00:00", ""),
                                       self.row("1999-01-01T00:00:00"), self.row("2031-01-01T00:00:00")])
        self.assertEqual(bad, {"kept": 0, "known": 0, "skipped": 4})
        self.assertEqual([(u["user"], u["listens"]) for u in self.listens.users()], [("kids", 1), ("max", 1)])

    def test_the_numbers_of_a_month_a_year_and_all_time_on_the_listeners_clock(self):
        rows = [self.row("2025-12-31T22:30:00", duration=200),  # 00:30 on 1 Jan 2026 in Helsinki
                self.row("2026-01-10T08:00:00", duration=200), self.row("2026-01-10T09:00:00", "Moby", "Porcelain", album="Play"),
                self.row("2026-01-11T09:00:00", "Moby", "Porcelain", album="Play", duration=240),
                self.row("2026-03-05T20:00:00", "Moby", "Honey", album="Play")]
        self.listens.add("max", rows)
        year = self.listens.summary("max", 2026, None, "Europe/Helsinki")
        self.assertEqual(year["period"]["label"], "2026")
        self.assertEqual(year["totals"]["listens"], 5)  # the one just after midnight there is 2026's
        self.assertEqual((year["totals"]["artists"], year["totals"]["songs"], year["totals"]["albums"], year["totals"]["days"]), (2, 3, 1, 4))
        # Lengths: its own, its song's from another listen (Porcelain: 240), else a typical one (Honey).
        self.assertEqual((year["totals"]["seconds"], year["totals"]["guessed"]), (200 + 200 + 240 + 240 + L.TYPICAL_SECONDS, 1))
        self.assertEqual(year["months"][:3], [4, 0, 1])
        self.assertEqual([p["listens"] for p in year["chart"]["points"]][:3], [4, 0, 1])
        self.assertEqual([(s["artist"], s["title"], s["listens"]) for s in year["top"]["songs"]],
                         [("Moby", "Porcelain", 2), ("Röyksopp", "Eple", 2), ("Moby", "Honey", 1)])  # a tie: the later one first
        self.assertEqual([(a["artist"], a["listens"]) for a in year["top"]["artists"]], [("Moby", 3), ("Röyksopp", 2)])
        self.assertEqual(year["top"]["albums"], [{"album": "Play", "artist": "Moby", "listens": 3, "song": None}])
        self.assertEqual(year["hours"][0], 1)  # half past midnight, Helsinki's clock
        self.assertEqual(year["records"]["streak"], 2)
        self.assertEqual(year["records"]["busiest_day"], {"date": "2026-01-10", "listens": 2})
        self.assertEqual([y["year"] for y in year["years"]], [2026])
        utc = self.listens.summary("max", 2026, None, "UTC")
        self.assertEqual((utc["totals"]["listens"], [y["year"] for y in utc["years"]]), (4, [2025, 2026]))

        january = self.listens.summary("max", 2026, 1, "Europe/Helsinki")
        self.assertEqual((january["period"]["label"], january["totals"]["listens"], len(january["chart"]["points"])), ("January 2026", 4, 31))
        self.assertEqual(january["totals"]["new_artists"], 2)
        march = self.listens.summary("max", 2026, 3, "Europe/Helsinki")
        self.assertEqual((march["totals"]["listens"], march["totals"]["new_artists"]), (1, 0))  # Moby isn't new in March
        everything = self.listens.summary("max", None, None, "Europe/Helsinki")
        self.assertEqual((everything["period"]["label"], everything["totals"]["listens"], everything["chart"]["unit"]), ("All time", 5, "year"))
        # A new listen shows at once: the kept numbers are worked out again.
        self.listens.add("max", [self.row("2026-03-06T20:00:00", "Moby", "Honey")])
        self.assertEqual(self.listens.summary("max", 2026, 3, "Europe/Helsinki")["totals"]["listens"], 2)

    def test_numbers_that_take_long_are_given_at_once_and_worked_out_again_behind(self):
        """0.42.3 (Listening took seconds to open with 69,000 listens): a long history's numbers
        are given old, at once, when a listen has been added, and are new the next time; what's just been listened
        to is always there; a history brought in or removed is never shown with old numbers."""
        self.listens.add("max", [self.row("2026-03-05T20:00:00", "Moby", "Porcelain")])
        zone = "Europe/Helsinki"
        self.assertEqual(self.listens.summary("max", 2026, 3, zone)["totals"]["listens"], 1)
        key = ("max", 2026, 3, zone, 25)
        seen, answer, _ = self.listens._kept[key]
        self.listens._kept[key] = (seen, answer, L.SLOW_SUMMARY + 1)  # as if it had taken long
        self.listens.add("max", [self.row("2026-03-06T20:00:00", "Moby", "Honey")])
        at_once = self.listens.summary("max", 2026, 3, zone)
        self.assertEqual(at_once["totals"]["listens"], 1)  # the old numbers, without waiting
        self.assertEqual(at_once["recent"][0]["title"], "Honey")  # but the latest listen is there
        self.assertEqual((at_once["changes"], self.listens.changes), (seen, seen + 1))  # and says which listens it's of
        end = time.time() + 5
        while time.time() < end and self.listens._kept[key][0] != self.listens.changes:
            time.sleep(0.02)
        now = self.listens.summary("max", 2026, 3, zone)
        self.assertEqual((now["totals"]["listens"], now["changes"]), (2, self.listens.changes))
        # A history brought in (more than a few at once): nothing old is given.
        seen, answer, _ = self.listens._kept[key]
        self.listens._kept[key] = (seen, answer, L.SLOW_SUMMARY + 1)
        self.listens.add("max", [self.row(f"2026-03-{d:02d}T10:00:00", "Moby", f"Song {d}") for d in range(7, 7 + L.A_FEW_LISTENS + 1)])
        self.assertEqual(self.listens.summary("max", 2026, 3, zone)["totals"]["listens"], 2 + L.A_FEW_LISTENS + 1)
        self.listens._kept[key] = (*self.listens._kept[key][:2], L.SLOW_SUMMARY + 1)
        self.listens.remove("max")
        self.assertEqual(self.listens.summary("max", 2026, 3, zone)["totals"]["listens"], 0)

    def test_listens_without_a_name_become_the_apps_listeners(self):
        # A real case: Koito's export brought in without a name, then the app scrobbling as "max".
        self.listens.add("", [self.row("2026-11-01T10:00:00"), self.row("2026-11-02T10:00:00")], source="koito")
        self.listens.add("max", [self.row("2026-11-02T10:00:00")])
        self.listens.connect_lastfm("", "key", "shh!", "max", "right")
        self.listens.set_playing("max", {"artist": "Moby", "title": "Honey"})
        self.assertEqual([u["user"] for u in self.listens.users()], ["", "max"])
        self.assertEqual(self.listens.rename("", "max"), 1)  # the one max had already is kept once
        self.assertEqual([(u["user"], u["listens"]) for u in self.listens.users()], [("max", 2)])
        self.assertTrue(self.listens.lastfm_status("max")["connected"])  # sending on moved with them
        self.assertFalse(self.listens.relays(""))
        self.assertEqual(self.listens.rename("max", "max"), 0)

    def test_the_apps_listens_since_connecting_go_on_once_joined(self):
        # Last.fm was connected while the listens without a name were shown; the app's came in as "max" meanwhile.
        self.listens.add("", [self.row("2026-11-01T10:00:00")], source="koito")
        self.now = at("2026-11-11T10:30:00")
        self.listens.connect_lastfm("", "key", "shh!", "max", "right")
        self.listens.add("max", [self.row("2026-11-11T10:00:00", "Before", "Connecting")])  # not sent: from before
        self.now = at("2026-11-11T12:00:00")
        self.listens.add("max", [self.row("2026-11-11T11:00:00", "Moby", "Honey")])
        self.assertEqual(self.listens.relay(), {"": 0})  # nothing of max's is sent to the account of ""
        self.listens.rename("", "max")
        self.assertEqual(self.listens.relay(), {"max": 1})
        self.assertEqual(self.lastfm.sent, [[(at("2026-11-11T11:00:00"), "Moby", "Honey")]])

    def test_hearts_go_on_to_last_fm(self):
        self.assertFalse(self.listens.love("max", "Moby", "Honey"))  # not connected: nothing to pass on to
        self.connect()
        self.assertTrue(self.listens.love("max", "Moby", "Honey"))
        self.assertTrue(self.listens.love("max", "Moby", "Honey", loved=False))
        self.assertFalse(self.listens.love("max", "", "Honey"))
        end = time.time() + 5
        while time.time() < end and len(self.lastfm.loved) < 2:
            time.sleep(0.02)
        self.assertEqual(sorted(self.lastfm.loved), [("Moby", "Honey", False), ("Moby", "Honey", True)])

    def test_the_app_listener_shows_before_it_has_a_listen(self):
        self.listens.add("", [self.row("2026-11-01T10:00:00")], source="koito")
        self.listens.set_playing("max", {"artist": "Moby", "title": "Honey", "duration": 200})
        self.assertEqual([u["user"] for u in self.listens.users()], ["", "max"])
        self.assertEqual([(p["user"], p["title"]) for p in self.listens.all_playing()], [("max", "Honey")])

    def test_an_artists_own_page(self):
        self.listens.add("max", [
            self.row("2024-03-01T20:00:00", "Moby", "Porcelain", album="Play", duration=240),
            self.row("2025-03-01T20:00:00", "moby", "Porcelain", album="Play"),
            self.row("2025-03-02T21:30:00", "Moby", "Honey", album="Play"),
            self.row("2025-04-01T08:00:00", "Moby", "Go", album="Moby"),
            self.row("2025-04-02T08:00:00", "Röyksopp", "Eple"), self.row("2025-04-03T08:00:00", "Röyksopp", "Eple"),
            self.row("2025-04-04T08:00:00", "Röyksopp", "Eple"), self.row("2025-04-05T08:00:00", "Röyksopp", "Eple"),
            self.row("2025-04-06T08:00:00", "Röyksopp", "Eple"), self.row("2025-04-07T08:00:00", "Burial", "Archangel")])
        moby = self.listens.artist("max", "MOBY", "UTC")
        self.assertEqual((moby["artist"], moby["totals"]["listens"], moby["totals"]["songs"], moby["totals"]["albums"]), ("Moby", 4, 3, 2))
        self.assertEqual(moby["totals"]["rank"], 2)  # after Röyksopp's 5
        self.assertEqual(moby["totals"]["share"], 40.0)
        self.assertEqual(moby["totals"]["seconds"], 240 + 240 + 2 * L.TYPICAL_SECONDS)  # Porcelain's length known once
        self.assertEqual([(s["title"], s["listens"]) for s in moby["songs"]], [("Porcelain", 2), ("Go", 1), ("Honey", 1)])
        self.assertEqual([(a["album"], a["listens"], a["songs"]) for a in moby["albums"]], [("Play", 3, 2), ("Moby", 1, 1)])
        self.assertEqual(moby["years"], [{"year": 2024, "listens": 1}, {"year": 2025, "listens": 3}])
        self.assertEqual(moby["busiest_year"], {"year": 2025, "listens": 3})
        self.assertEqual((moby["first"]["title"], moby["last"]["title"]), ("Porcelain", "Go"))
        self.assertEqual(moby["hours"][20], 2)
        self.assertEqual(moby["recent"][0]["title"], "Go")
        self.assertIsNone(self.listens.artist("max", "Nobody", "UTC"))
        self.assertIsNone(self.listens.artist("kids", "Moby", "UTC"))

    def test_whats_playing_shows_while_it_can_be(self):
        self.assertTrue(self.listens.set_playing("max", {"artist": "Moby", "title": "Honey", "duration": 200}))
        self.assertFalse(self.listens.set_playing("max", {"artist": "", "title": "Honey"}))
        self.assertEqual(self.listens.now_playing("max")["title"], "Honey")
        self.now += 209
        self.assertEqual(self.listens.now_playing("max")["title"], "Honey")
        self.assertEqual([(p["user"], p["left"]) for p in self.listens.all_playing()], [("max", 1)])  # for a second yet
        self.now += 2  # 11 seconds past its length
        self.assertIsNone(self.listens.now_playing("max"))
        self.assertEqual(self.listens.all_playing(), [])
        self.listens.set_playing("max", {"artist": "Moby", "title": "Porcelain"})  # its length isn't said: 10 minutes
        self.now += 609
        self.assertEqual(self.listens.now_playing("max")["title"], "Porcelain")
        self.now += 2
        self.assertIsNone(self.listens.now_playing("max"))

    def connect(self):
        return self.listens.connect_lastfm("max", "key", "shh!", "max", "right")

    def test_new_listens_go_on_to_last_fm_and_files_never(self):
        with self.assertRaises(L.LastFmError):
            self.listens.connect_lastfm("max", "key", "shh!", "max", "wrong")
        with self.assertRaises(ValueError):
            self.listens.connect_lastfm("max", "key", "", "max", "right")
        self.listens.add("max", [self.row("2026-11-10T10:00:00")])  # before it was connected: not sent
        self.assertEqual(self.connect()["connected"], True)
        saved = json.dumps(self.store.setting("lastfm_relay"))
        self.assertNotIn("shh!", saved)  # encrypted (never with a !), the password isn't kept at all
        self.assertNotIn("right", saved)
        self.assertNotIn("session-max", saved)
        self.listens.add("max", [self.row("2026-11-11T10:00:00"), self.row("2026-11-11T10:05:00", "Moby", "Honey"),
                                 self.row("2026-10-01T10:00:00", "Old", "Listen")])  # the last one: over two weeks old
        self.listens.add("max", [self.row("2026-11-11T09:00:00", "From", "A file")], source="koito")
        self.listens.add("kids", [self.row("2026-11-11T11:00:00")])  # another listener's never go to max's account
        self.assertEqual(self.listens.lastfm_status("max")["waiting"], 3)
        self.assertEqual(self.listens.relay(), {"max": 2})
        self.assertEqual(self.lastfm.sent, [[(at("2026-11-11T10:00:00"), "Röyksopp", "Eple"), (at("2026-11-11T10:05:00"), "Moby", "Honey")]])
        status = self.listens.lastfm_status("max")
        self.assertEqual((status["waiting"], status["sent"], status["turned_away"], status["error"]), (0, 2, 1, None))
        self.assertEqual(self.listens.relay(), {"max": 0})  # nothing twice

    def test_listens_wait_while_last_fm_cant_be_reached(self):
        self.connect()
        self.listens.add("max", [self.row("2026-11-11T10:00:00")])
        self.lastfm.fail = L.LastFmError("Last.fm couldn't be reached: timed out")
        self.assertEqual(self.listens.relay(), {"max": 0})
        self.assertIn("tried again later", self.listens.lastfm_status("max")["error"])
        self.assertEqual(self.listens.lastfm_status("max")["waiting"], 1)
        self.lastfm.fail = L.LastFmError("Last.fm: Invalid session key - Please re-authenticate", 9)
        self.listens.relay()
        self.assertIn("connect Last.fm again", self.listens.lastfm_status("max")["error"])
        self.assertEqual(self.listens.lastfm_status("max")["waiting"], 1)
        self.lastfm.fail = None
        self.assertEqual(self.listens.relay(), {"max": 1})
        self.assertIsNone(self.listens.lastfm_status("max")["error"])
        # Disconnected: what's waiting isn't sent later.
        self.listens.add("max", [self.row("2026-11-11T11:00:00")])
        self.assertTrue(self.listens.disconnect_lastfm("max"))
        self.assertEqual(self.listens.relay(), {})
        self.assertEqual(self.listens.lastfm_status("max")["waiting"], 0)

    def test_each_listener_has_their_own_switch_for_last_fm(self):
        """0.92: each listener has their own switch for not sending to Last.fm."""
        self.connect()
        self.listens.add("max", [self.row("2026-11-11T10:00:00")])
        self.assertTrue(self.listens.pause_lastfm("max", True))
        self.assertFalse(self.listens.pause_lastfm("kids", True))  # not connected: nothing to switch
        status = self.listens.lastfm_status("max")
        self.assertEqual((status["connected"], status["paused"], status["waiting"]), (True, True, 0))  # still connected
        self.listens.add("max", [self.row("2026-11-11T12:05:00", "Moby", "Honey")])  # after it was connected, while off
        self.assertEqual(self.listens.relay(), {})  # nothing goes while it's off
        self.assertFalse(self.listens.love("max", "Moby", "Honey"))
        self.listens.set_playing("max", {"artist": "Moby", "title": "Honey"})
        time.sleep(0.1)
        self.assertEqual(self.lastfm.playing, [])
        self.now = at("2026-11-11T12:10:00")
        self.assertTrue(self.listens.pause_lastfm("max", False))  # on again: new listens go, those from while off never
        self.assertFalse(self.listens.lastfm_status("max")["paused"])
        self.listens.add("max", [self.row("2026-11-11T12:12:00", "Burial", "Archangel")])
        self.assertEqual(self.listens.relay(), {"max": 1})
        self.assertEqual(self.lastfm.sent, [[(at("2026-11-11T12:12:00"), "Burial", "Archangel")]])
        # A rename queues the app's listens since sending on again (a name in other capitals): never those from while off.
        self.listens.add("Max", [self.row("2026-11-11T12:13:00", "Moby", "Go")])
        self.listens.rename("Max", "max")
        self.assertEqual(self.listens.relay(), {"max": 1})
        self.assertEqual(self.lastfm.sent[-1], [(at("2026-11-11T12:13:00"), "Moby", "Go")])  # not Honey, from while off

    def test_whats_playing_is_said_to_last_fm(self):
        self.connect()
        self.listens.set_playing("max", {"artist": "Moby", "title": "Honey"})
        end = time.time() + 5
        while time.time() < end and not self.lastfm.playing:
            time.sleep(0.02)
        self.assertEqual(self.lastfm.playing, [("Moby", "Honey")])

    def test_a_refused_now_playing_is_said_on_the_page(self):
        self.connect()

        def refuse(keys, row):
            raise L.LastFmError("Last.fm: Invalid session key", 9)

        self.lastfm.now_playing = refuse
        self.listens.set_playing("max", {"artist": "Moby", "title": "Honey"})
        end = time.time() + 5
        while time.time() < end and not self.listens.lastfm_status("max")["error"]:
            time.sleep(0.02)
        self.assertIn("wasn't told what's playing", self.listens.lastfm_status("max")["error"])

    def test_last_fms_requests_are_signed(self):
        seen = {}

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"scrobbles": {"@attr": {"accepted": 1}}}'

        def opener(request, timeout=None):
            seen.update(urllib.parse.parse_qsl(request.data.decode()))
            return Answer()

        L.LastFm(opener).scrobble({"api_key": "key", "secret": "shh!", "session": "sk"},
                                  [{"at": 1, "artist": "Moby • Sinéad O'Connor", "title": "Honey", "album": "Play",
                                    "album_artist": "Moby", "duration": 200}])
        import hashlib
        signed = {k: v for k, v in seen.items() if k not in ("api_sig", "format")}
        self.assertEqual(seen["api_sig"], hashlib.md5(("".join(k + signed[k] for k in sorted(signed)) + "shh!").encode()).hexdigest())
        self.assertEqual((seen["artist[0]"], seen["track[0]"], seen["timestamp[0]"], seen["method"]),
                         ("Moby • Sinéad O'Connor", "Honey", "1", "track.scrobble"))
        # The album's artist too (0.37): Last.fm finds the album, and its cover, by it when the song's artist is a
        # collaboration or the album a compilation.
        self.assertEqual((seen["album[0]"], seen["albumArtist[0]"]), ("Play", "Moby"))
        seen.clear()
        L.LastFm(opener).now_playing({"api_key": "key", "secret": "shh!", "session": "sk"},
                                     {"artist": "Moby", "title": "Honey", "album": "Play", "album_artist": "Moby"})
        self.assertEqual((seen["method"], seen["albumArtist"]), ("track.updateNowPlaying", "Moby"))

    def test_the_album_artist_is_kept_and_sent_on(self):
        self.connect()
        self.listens.add("max", [self.row("2026-11-11T10:00:00", "Moby • Sinéad O'Connor", "Honey", album="Play", album_artist="Moby")])
        self.listens.relay()
        self.assertEqual(self.lastfm.sent_rows[-1][0]["album_artist"], "Moby")


class ListeningService(Service):
    """Through the running service: the app's scrobbles, a file brought in on the page, the numbers."""

    def started(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.lastfm = self.app.listens.lastfm = FakeLastFm()

    def test_the_app_scrobbles_and_the_page_shows_it(self):
        self.started()
        caps = self.call("/api/v1/capabilities")["features"]["scrobbling"]
        self.assertEqual((caps["available"], caps["listens"]), (True, 0))
        now = int(time.time())
        sent = self.call("/api/v1/listens", "POST", {"user": "max", "listens": [
            {"id": "t140", "at": now - 600, "artist": "Ecsape", "title": "Control", "album": "Test", "duration": 60},
            {"id": "t140", "at": now - 300, "artist": "Ecsape", "title": "Control", "duration": 60},
            {"id": "not-here", "at": now - 100, "artist": "Someone", "title": "Elsewhere"}]})
        self.assertEqual(sent, {"kept": 3, "known": 0, "skipped": 0})
        self.assertEqual(self.call("/api/v1/listens", "POST", {"user": "max", "listens": [
            {"id": "t140", "at": now - 600, "artist": "Ecsape", "title": "Control"}]})["known"], 1)  # sent again after a failure
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/v1/listens", "POST", {"user": "max", "listens": "all of them"})
        self.assertEqual(e.exception.code, 400)
        self.call("/api/v1/listens/now", "POST", {"user": "max", "artist": "House Test", "title": "Deep", "duration": 50})
        # Songs left before they counted (0.64): kept for the mixes, and no listen.
        self.assertTrue(caps["skips"])
        skipped = self.call("/api/v1/skips", "POST", {"user": "max", "skips": [
            {"id": "t140", "at": now - 50, "heard": 9}, {"id": "not-here", "at": now - 40}]})
        self.assertEqual(skipped, {"kept": 1, "known": 0, "skipped": 1})
        self.assertEqual(self.app.listens.skips("max"), [(self.app.store.resolve(["t140"])["t140"], now - 50)])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/v1/skips", "POST", {"user": "max", "skips": "some"})
        self.assertEqual(e.exception.code, 400)

        top = self.call("/api/v1/listens/top?user=max&kind=songs")
        self.assertEqual([(t["title"], t["listens"], t["id"]) for t in top["top"]], [("Control", 2, "t140"), ("Elsewhere", 1, None)])
        self.assertEqual(self.call(f"/api/v1/listens/top?user=max&kind=artists&from={now - 200}")["top"], [{"artist": "Someone", "listens": 1, "song": None}])
        # The same stretch in numbers, for the app's reports: two listens of a 60 s song and one of unknown length.
        totals = self.call("/api/v1/listens/totals?user=max&tz=Europe/Helsinki")
        self.assertEqual((totals["listens"], totals["artists"], totals["songs"], totals["new_artists"], totals["guessed"]), (3, 2, 2, 2, 1))
        self.assertEqual(totals["seconds"], 60 + 60 + L.TYPICAL_SECONDS)
        self.assertEqual((sum(totals["hours"]), len(totals["hours"])), (3, 24))
        late = self.call(f"/api/v1/listens/totals?user=max&from={now - 200}")
        self.assertEqual((late["listens"], late["artists"], late["new_artists"]), (1, 1, 1))  # Someone, first heard then
        self.assertEqual(self.call("/api/v1/listens/totals?user=nobody")["listens"], 0)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/v1/listens/totals?user=max&from=yesterday")
        self.assertEqual(e.exception.code, 400)
        self.assertTrue(self.call("/api/v1/capabilities")["features"]["scrobbling"]["totals"])
        page = self.call("/api/listens?tz=Europe/Helsinki")  # the first listener's, all time
        self.assertEqual((page["user"], page["totals"]["listens"], page["now"]["title"]), ("max", 3, "Deep"))
        self.assertEqual([u["user"] for u in page["users"]], ["max"])
        self.assertEqual(len(page["recent"]), 3)
        self.assertEqual(self.call("/api/v1/capabilities")["features"]["scrobbling"]["listens"], 3)

    def test_the_app_keeps_a_copy(self):
        self.started()
        self.assertTrue(self.call("/api/v1/capabilities")["features"]["scrobbling"]["since"])
        now = int(time.time())
        self.call("/api/v1/listens", "POST", {"user": "max", "listens": [
            {"id": "t140", "at": now - 600, "artist": "Ecsape", "title": "Control", "album": "Test", "duration": 60},
            {"id": "not-here", "at": now - 100, "artist": "Someone", "title": "Elsewhere"}]})
        first = self.call("/api/v1/listens/since?user=max&limit=1")
        self.assertEqual(([(r["id"], r["title"], r["at"], r["duration"]) for r in first["listens"]], first["more"]),
                         ([("t140", "Control", now - 600, 60)], True))
        rest = self.call(f"/api/v1/listens/since?user=max&after={first['next']}")
        self.assertEqual(([(r["id"], r["title"]) for r in rest["listens"]], rest["more"], rest["taken_away"]),
                         ([(None, "Elsewhere")], False, 0))
        self.assertEqual(self.call("/api/v1/listens/since?user=nobody")["listens"], [])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/v1/listens/since?user=max&after=yesterday")
        self.assertEqual(e.exception.code, 400)
        self.assertIn("/api/v1/listens/since", self.call("/api/v1/openapi.json")["paths"])

    def test_whats_playing_is_said_without_counting_anything(self):
        """1.4.5: the page asks it every few seconds, and for the numbers again only when ``changes`` moved."""
        self.started()
        self.call("/api/v1/listens", "POST", {"user": "max", "listens": [
            {"id": "t140", "at": int(time.time()) - 300, "artist": "Ecsape", "title": "Control", "duration": 60}]})
        page = self.call("/api/listens?user=max&tz=UTC")
        with mock.patch.object(self.app.listens, "summary", side_effect=AssertionError("the numbers were worked out")):
            self.assertEqual(self.call("/api/listens/now"), {"playing": [], "changes": page["changes"]})
            self.call("/api/v1/listens/now", "POST", {"user": "johanna", "id": "t122", "artist": "House Test", "title": "Deep", "duration": 50})
            now = self.call("/api/listens/now")
            self.assertEqual([(p["user"], p["title"]) for p in now["playing"]], [("johanna", "Deep")])
            self.assertTrue(50 < now["playing"][0]["left"] <= 60)
            self.assertEqual(now["playing"][0]["cover"], self.app.store.resolve(["t122"])["t122"])
            self.assertEqual(now["changes"], page["changes"])  # nothing listened to yet
        self.call("/api/v1/listens", "POST", {"user": "johanna", "listens": [
            {"id": "t122", "at": int(time.time()), "artist": "House Test", "title": "Deep", "duration": 50}]})
        self.assertNotEqual(self.call("/api/listens/now")["changes"], page["changes"])

    def test_a_file_is_brought_in_on_the_page(self):
        self.started()
        export = json.dumps({"version": "1", "user": "max", "listens": [
            {"listened_at": "2024-05-01T10:00:00Z", "client": "x", "track": {"duration": 60, "aliases": [{"alias": "Control", "is_primary": True}]},
             "album": {"aliases": [{"alias": "Test", "is_primary": True}]}, "artists": [{"is_primary": True, "aliases": [{"alias": "Ecsape", "is_primary": True}]}]},
            {"listened_at": "2024-05-02T10:00:00Z", "client": "x", "track": {"duration": 60, "aliases": [{"alias": "Unknown song", "is_primary": True}]},
             "album": {"aliases": []}, "artists": [{"is_primary": True, "aliases": [{"alias": "Nobody", "is_primary": True}]}]}]}).encode()

        def upload(data, name="koito_export.json"):
            request = urllib.request.Request(self.base + "/api/listens/import?user=max&name=" + name, data=data, method="POST")
            with urllib.request.urlopen(request, timeout=10) as r:
                json.loads(r.read())
            end = time.time() + 10
            while time.time() < end:
                state = self.call("/api/listens/import")
                if not state.get("running"):
                    return state
                time.sleep(0.05)
            self.fail("the file wasn't brought in")

        state = upload(export)
        self.assertEqual((state["format"], state["kept"], state["known"], state.get("error")), ("koito", 2, 0, None))
        self.assertEqual(upload(export)["known"], 2)  # the same file again adds nothing
        self.assertIn("isn't an export", upload(b'{"hello": 1}', "other.json")["error"])
        self.assertEqual(os.listdir(os.path.join(self.tmp, "data", "tmp")), [])  # the files aren't kept
        may = self.call("/api/listens?user=max&year=2024&month=5&tz=UTC")
        self.assertEqual((may["period"]["label"], may["totals"]["listens"]), ("May 2024", 2))
        self.assertEqual((may["previous"]["label"], may["decades"]), ("April 2024", []))
        # My profile (0.59): all of a listener's history, its artists with their pictures' songs.
        profile = self.call("/api/listens/profile?user=max&tz=UTC")
        self.assertEqual(profile["totals"]["listens"], 2)
        self.assertIn("face", profile["artists"][0])
        self.assertIn("face", profile["bubbles"][0])
        # A listen from a file is linked to the song here by artist and title, so the app gets an id to play.
        top = self.call("/api/v1/listens/top?user=max")["top"]
        self.assertEqual({t["title"]: t["id"] for t in top}, {"Control": "t140", "Unknown song": None})
        self.assertEqual(self.call("/api/listens/remove", "POST", {"user": "max", "source": "koito"}), {"removed": 2})

    def test_last_fm_is_connected_on_the_page_without_showing_a_key(self):
        self.started()
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/listens/lastfm", "POST", {"user": "max", "api_key": "key", "secret": "shh!", "name": "max", "password": "wrong"})
        self.assertEqual(e.exception.code, 502)
        status = self.call("/api/listens/lastfm", "POST", {"user": "max", "api_key": "key", "secret": "shh!", "name": "max", "password": "right"})
        self.assertEqual((status["connected"], status["name"]), (True, "max"))
        self.call("/api/v1/listens", "POST", {"user": "max", "listens": [{"at": int(time.time()) - 60, "artist": "Moby", "title": "Honey"}]})
        self.assertEqual(self.app.listens.relay(), {"max": 1})
        page = json.dumps(self.call("/api/listens?user=max"))
        self.assertIn('"sent": 1', page)
        for secret in ("shh!", "session-max", "right"):
            self.assertNotIn(secret, page)
        _, report = self.call("/api/debug", raw=True)
        for secret in ("shh!", "session-max"):
            self.assertNotIn(secret, report.decode())
        self.assertEqual(self.call("/api/v1/loves", "POST", {"user": "max", "artist": "Moby", "title": "Honey", "loved": True}), {"passed_on": True})
        self.assertEqual(self.call("/api/v1/loves", "POST", {"user": "kids", "artist": "Moby", "title": "Honey"}), {"passed_on": False})
        self.assertFalse(self.call("/api/listens/lastfm", "POST", {"user": "max", "disconnect": True})["connected"])


class Pictures(Service):
    """Covers and artists' pictures for the listening page: the music server's own, never its stand-in."""

    def started(self):
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()

    def picture(self, path):
        request = urllib.request.Request(self.base + path)
        with urllib.request.urlopen(request, timeout=10) as r:
            return r.read(), r.headers["Content-Type"], r.headers["Cache-Control"]

    def test_a_rows_picture_is_the_servers_own_and_kept(self):
        self.started()
        self.fake.pictures = {"mf-t140", "ar-artist-of-t140"}
        now = int(time.time())
        self.call("/api/v1/listens", "POST", {"user": "max", "listens": [
            {"id": "t140", "at": now - 600, "artist": "Ecsape", "title": "Control", "album": "Test"},
            {"at": now - 300, "artist": "ECSAPE", "title": "Another of theirs, not in the library", "album": "Elsewhere"},
            {"at": now - 200, "artist": "Nobody Here", "title": "Unknown", "album": "Nowhere"}]})
        self.call("/api/v1/listens/now", "POST", {"user": "max", "id": "t140", "artist": "Ecsape", "title": "Control"})
        page = self.call("/api/listens?user=max")
        songs = {r["title"]: r["cover"] for r in page["top"]["songs"]}
        self.assertEqual(songs, {"Control": "t140", "Another of theirs, not in the library": None, "Unknown": None})
        # An artist's picture is asked through any song of theirs here, also for a listen that isn't linked itself.
        self.assertEqual({r["artist"]: r["face"] for r in page["top"]["artists"]}, {"Ecsape": "t140", "Nobody Here": None})
        self.assertEqual((page["playing"][0]["cover"], page["playing"][0]["face"]), ("t140", "t140"))
        self.assertEqual(page["recent"][-1]["cover"], "t140")

        data, kind, cache = self.picture("/api/art/cover/t140?size=300")
        self.assertEqual((data, kind), (fakes.PICTURE + b"mf-t140", "image/png"))
        self.assertIn("max-age", cache)  # the browser may keep it; nothing else on the page is kept
        self.assertEqual(self.picture("/api/art/artist/t140?size=640")[0], fakes.PICTURE + b"ar-artist-of-t140")
        # Kept in the data folder: the server isn't asked again.
        before = len([p for p, q in self.fake.requests if p.endswith("getCoverArt")])
        self.picture("/api/art/cover/t140?size=300")
        self.assertEqual(len([p for p, q in self.fake.requests if p.endswith("getCoverArt")]), before)
        self.assertEqual(self.app.art.kept()["pictures"], 2)

    def test_an_artist_page_through_the_service(self):
        self.started()
        self.fake.pictures = {"mf-t140", "ar-artist-of-t140"}
        now = int(time.time())
        self.call("/api/v1/listens", "POST", {"user": "max", "listens": [
            {"id": "t140", "at": now - 600, "artist": "Ecsape", "title": "Control", "album": "Test"},
            {"id": "t140", "at": now - 300, "artist": "Ecsape", "title": "Control", "album": "Test"}]})
        page = self.call("/api/listens/artist?user=max&name=ecsape&tz=UTC")
        self.assertEqual((page["artist"], page["face"], page["totals"]["listens"], page["songs"][0]["cover"]), ("Ecsape", "t140", 2, "t140"))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/listens/artist?user=max&name=Nobody")
        self.assertEqual(e.exception.code, 404)
        # Opened straight from its address, with no one asked for: the listener Listening shows first.
        self.assertEqual(self.call("/api/listens/artist?name=Ecsape")["user"], "max")

    def test_the_servers_stand_in_is_no_picture(self):
        self.started()  # no picture for anything: Navidrome answers with its blue disc, as an ordinary picture
        for path in ("/api/art/cover/t122", "/api/art/artist/t122", "/api/art/cover/not-a-song"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.picture(path)
            self.assertEqual(e.exception.code, 404, path)
        self.assertEqual(self.app.art.kept()["pictures"], 0)
        # "None" is remembered, so a page of rows doesn't ask the server for each again.
        before = len(self.fake.requests)
        with self.assertRaises(urllib.error.HTTPError):
            self.picture("/api/art/cover/t122")
        self.assertEqual(len(self.fake.requests), before)

    def test_an_animated_cover_shows_as_its_first_frame(self):
        import io

        from PIL import Image

        self.started()
        frames = [Image.new("RGB", (800, 800), colour) for colour in ("red", "blue", "green")]
        moving = io.BytesIO()
        frames[0].save(moving, "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
        self.fake.real_pictures = {"mf-t140": (moving.getvalue(), "image/gif")}
        self.fake.cant_resize = {"mf-t140"}  # Navidrome failing to shrink it: asked for as it is
        data, kind, _ = self.picture("/api/art/cover/t140?size=96")
        self.assertEqual(kind, "image/jpeg")
        with Image.open(io.BytesIO(data)) as still:
            self.assertFalse(getattr(still, "is_animated", False))
            self.assertEqual(still.size, (96, 96))
            red, green, blue = still.convert("RGB").getpixel((48, 48))
            self.assertTrue(red > 200 and green < 60 and blue < 60, (red, green, blue))  # the first frame
        # The other sizes were made from the same download: the server isn't asked again.
        before = len([p for p, q in self.fake.requests if p.endswith("getCoverArt")])
        with Image.open(io.BytesIO(self.picture("/api/art/cover/t140?size=640")[0])) as big:
            self.assertEqual(big.size, (640, 640))
        self.assertEqual(len([p for p, q in self.fake.requests if p.endswith("getCoverArt")]), before)

    def test_of_a_huge_animated_cover_only_the_first_frame_is_fetched(self):
        """0.101: covers of 37, 120 and 139 MB, of which only the first frame is shown, and pictures
        that took 5 to 8 seconds. Navidrome gives an animated WebP or PNG whole whatever size is asked; the frame
        shown stands at its start, so the download stops there."""
        import io
        import struct

        from PIL import Image

        from beats import frames

        self.started()
        made = {}
        for kind, how in (("WEBP", {"quality": 90}), ("PNG", {})):
            moving = io.BytesIO()
            shots = [Image.new("RGB", (800, 800), colour) for colour in ("red", "blue", "green")]
            shots[0].save(moving, kind, save_all=True, append_images=shots[1:], duration=100, **how)
            made[kind] = moving.getvalue()
        # 24 MB of animation after the first frame: the last frame's chunk again and again, as a long clip has them.
        webp = made["WEBP"]
        last = webp.rindex(b"ANMF")
        huge = webp + webp[last:] * (24 * 1024 * 1024 // len(webp[last:]))
        huge = huge[:4] + struct.pack("<I", len(huge) - 8) + huge[8:]
        self.assertGreater(len(huge), 20 * 1024 * 1024)
        self.fake.real_pictures = {"mf-t140": (huge, "image/webp"), "mf-t122": (made["PNG"], "image/png")}
        for song in ("t140", "t122"):
            data, kind, _ = self.picture(f"/api/art/cover/{song}?size=300")
            self.assertEqual(kind, "image/jpeg")
            with Image.open(io.BytesIO(data)) as still:
                self.assertEqual(still.size, (300, 300))
                red, green, blue = still.convert("RGB").getpixel((150, 150))
                self.assertTrue(red > 200 and green < 60 and blue < 60, (song, red, green, blue))  # the first frame
            # The other sizes come from the same frame: the server isn't asked again.
            before = len([p for p, q in self.fake.requests if p.endswith("getCoverArt")])
            self.assertEqual(Image.open(io.BytesIO(self.picture(f"/api/art/cover/{song}?size=640")[0])).size, (640, 640))
            self.assertEqual(len([p for p, q in self.fake.requests if p.endswith("getCoverArt")]), before)
        # Of the 24 MB, what went out is the first frame and what was on its way when Siansa Beats hung up.
        self.assertLess(self.fake.sent["mf-t140"], 4 * 1024 * 1024)
        # The reader by itself: a first frame is a still picture of its own, and nothing else is touched.
        for name, data in made.items():
            reader = frames.Reader(io.BytesIO(data).read)
            still, kind = frames.first(reader)
            self.assertLess(len(reader.data), len(data), name)
            with Image.open(io.BytesIO(still)) as one:
                self.assertEqual((one.size, getattr(one, "is_animated", False)), ((800, 800), False), name)
        for plain in (fakes.PICTURE + b"mf-t140", b"\xff\xd8\xff\xe0 a JPEG", b"", b"RIFF", huge[:25], made["PNG"][:40]):
            reader = frames.Reader(io.BytesIO(plain).read)
            self.assertIsNone(frames.first(reader))
            self.assertEqual(reader.rest(1 << 20), plain)  # read whole as before, nothing lost
        one = io.BytesIO()
        Image.new("RGB", (64, 64), "red").save(one, "WEBP")
        self.assertIsNone(frames.first(frames.Reader(io.BytesIO(one.getvalue()).read)))  # a still WebP: not touched

    def test_an_ordinary_picture_stays_as_the_server_gave_it(self):
        from beats import art

        self.assertIsNone(art.stills(fakes.PICTURE + b"not really a picture"))



class NamesInAnyCapitals(unittest.TestCase):
    """Issue 1178 of the app: the TV, signed in as "Max", wasn't sent on to the Last.fm that "max" connected."""

    def test_a_name_in_other_capitals_is_the_same_listener(self):
        store = Store(":memory:")
        listens = L.Listens(store)
        store.set_setting("lastfm_relay", {"max": {"name": "max-fm", "since": 0}})
        at = int(listens.now())
        self.assertEqual(listens.add("Max", [{"at": at, "artist": "A", "title": "T"}])["kept"], 1)
        self.assertEqual(listens.add(" MAX ", [{"at": at - 300, "artist": "A", "title": "U"}])["kept"], 1)
        rows = store._rows("SELECT user, relayed FROM listens")
        self.assertEqual({(r["user"], r["relayed"]) for r in rows}, {("max", 0)})  # both wait for Last.fm
        self.assertEqual(listens.who("mAx"), "max")
        self.assertEqual(listens.count(listens.who("MAX")), 2)
        self.assertEqual(len(listens.recent("Max")), 2)
        self.assertEqual(listens.who("maxine"), "maxine")  # another name stays another listener
        self.assertEqual(listens.who(""), "")

    def test_listens_kept_under_other_capitals_join_at_the_start_and_go_on(self):
        store = Store(":memory:")
        first = L.Listens(store)
        at = int(first.now())
        store.set_setting("lastfm_relay", {"max": {"name": "max-fm", "since": at - 3600}})
        with store._write():  # as 0.46 kept them: the TV's under "Max", never to be sent
            for user, when, title, relayed in (("max", at - 60, "Phone", 1), ("Max", at - 30, "TV", None),
                                               ("Max", at - 60, "Phone", None), ("Max", at - 7200, "Before", None)):
                store.db.execute("INSERT INTO listens (user, at, artist, title, source, akey, tkey, relayed) "
                                 "VALUES (?, ?, 'A', ?, 'siansa', 'a', ?, ?)", (user, when, title, title.lower(), relayed))
        again = L.Listens(store)
        rows = {r["title"]: (r["user"], r["relayed"]) for r in store._rows("SELECT user, title, relayed FROM listens")}
        self.assertEqual(rows, {"Phone": ("max", 1),      # kept once, not sent twice
                                "TV": ("max", 0),         # goes on to Last.fm now
                                "Before": ("max", None)})  # from before Last.fm was connected: not sent
        self.assertEqual(again.count(), 3)

    def test_two_names_with_their_own_lastfm_stay_two(self):
        store = Store(":memory:")
        L.Listens(store)
        store.set_setting("lastfm_relay", {"max": {"name": "one", "since": 0}, "Max": {"name": "two", "since": 0}})
        with store._write():
            for user in ("max", "Max"):
                store.db.execute("INSERT INTO listens (user, at, artist, title, source, akey, tkey) "
                                 "VALUES (?, 5, 'A', 'T', 'siansa', 'a', 't')", (user,))
        listens = L.Listens(store)
        self.assertEqual(sorted(r["user"] for r in store._rows("SELECT user FROM listens")), ["Max", "max"])
        self.assertEqual(listens.who("Max"), "Max")


class Fresh(unittest.TestCase):
    """History's start, without its checks."""
    setUp, row = History.setUp, History.row


class ACopyInTheApp(Fresh):
    """1.4.6: the app keeps a copy of a listener's listens, and asks for what it doesn't have yet."""

    def test_every_listen_comes_once_a_page_at_a_time(self):
        self.listens.add("max", [self.row(f"2026-11-{d:02d}T10:00:00", title=f"Song {d}") for d in range(1, 8)])
        self.listens.add("eva", [self.row("2026-11-05T10:00:00", title="Hers")])
        seen, after, asked = [], 0, 0
        while True:
            page = self.listens.since("Max", after, 3)
            self.assertLessEqual(len(page["listens"]), 3)
            seen, after, asked = seen + page["listens"], page["next"], asked + 1
            if not page["more"]:
                break
        self.assertEqual([r["title"] for r in seen], [f"Song {d}" for d in range(1, 8)])
        self.assertEqual(asked, 3)
        self.assertEqual({k: seen[0][k] for k in ("at", "artist", "album", "duration", "id")},
                         {"at": at("2026-11-01T10:00:00"), "artist": "Röyksopp", "album": None, "duration": None, "id": None})
        # Nothing since: the same number to go on after.
        self.assertEqual(self.listens.since("max", after), {"listens": [], "next": after, "more": False, "taken_away": 0})

    def test_what_comes_later_is_next_however_old_it_is(self):
        self.listens.add("max", [self.row("2026-11-01T10:00:00", title="New")])
        after = self.listens.since("max")["next"]
        self.listens.add("max", [self.row("2011-01-01T10:00:00", title="From a file"), self.row("2026-11-01T10:00:00", title="New")], source="lastfm")
        self.assertEqual([r["title"] for r in self.listens.since("max", after)["listens"]], ["From a file"])

    def test_a_copy_is_told_when_listens_went(self):
        self.listens.add("max", [self.row("2026-11-01T10:00:00")])
        self.listens.add("", [self.row("2026-11-02T10:00:00", title="Nameless")])
        self.listens.add("eva", [self.row("2026-11-03T10:00:00")])
        before = self.listens.since("max")["taken_away"]
        self.listens.rename("", "max")  # older than what a copy has: not after its last one
        joined = self.listens.since("max")
        self.assertNotEqual(joined["taken_away"], before)
        self.assertEqual(len(joined["listens"]), 2)
        self.assertEqual(self.listens.since("eva")["taken_away"], 0)  # hers stay as they are
        self.listens.remove("max", "lastfm")  # none of those: nothing went
        self.listens.rename("nobody", "max")  # a name with no listens: nothing came
        self.assertEqual(self.listens.since("max")["taken_away"], joined["taken_away"])
        self.listens.remove("max")
        self.assertNotEqual(self.listens.since("max")["taken_away"], joined["taken_away"])
        self.assertEqual(L.Listens(self.store).since("max")["taken_away"], self.listens.since("max")["taken_away"])  # kept over a restart


    def test_two_that_go_at_once_are_both_counted(self):
        users = [f"listener {n}" for n in range(12)]
        for user in users:
            self.listens.add(user, [self.row("2026-11-01T10:00:00")])
        going = [threading.Thread(target=self.listens.remove, args=(user,)) for user in users]
        for one in going:
            one.start()
        for one in going:
            one.join()
        self.assertEqual(self.store.setting("listens_taken_away"), {user: 1 for user in users})


class Graphs(Fresh):
    """0.59 (more charts of the listening): a month beside the one before, what was played by genre and decade, and the listening profile."""

    def setUp(self):
        super().setUp()
        song = {"album": "Play", "duration": 200.0, "suffix": "flac", "tag_bpm": None}
        self.store.add_songs([{**song, "id": "porcelain", "title": "Porcelain", "artist": "Moby"},
                              {**song, "id": "eple", "title": "Eple", "artist": "Röyksopp", "album": "Melody AM"},
                              {**song, "id": "teardrop", "title": "Teardrop", "artist": "Massive Attack", "album": "Mezzanine"}])
        db = self.store.db
        db.execute("INSERT INTO sound (song_id, year) VALUES ('porcelain', 1999), ('eple', 2001), ('teardrop', 1998)")
        db.executemany("INSERT INTO genres VALUES (?,?,?,?)", [
            ("porcelain", "sound", "Electronic---Downtempo", 0.6), ("porcelain", "sound", "Electronic---Ambient", 0.3),
            ("eple", "sound-doubted", "Electronic---Synth-pop", 0.5), ("teardrop", "tag", "Trip Hop", 1.0)])
        db.commit()
        self.listens.add("max", [
            self.row("2026-09-20T10:00:00", "Moby", "Porcelain", id="porcelain"),
            self.row("2026-10-03T10:00:00", "Moby", "Porcelain", id="porcelain"),
            self.row("2026-10-03T11:00:00", "Moby", "Porcelain", id="porcelain"),
            self.row("2026-11-01T10:00:00", "Moby", "Porcelain", id="porcelain"),
            self.row("2026-11-02T10:00:00", "Röyksopp", "Eple", id="eple"),
            self.row("2026-11-02T11:00:00", "Massive Attack", "Teardrop", id="teardrop"),
            self.row("2026-11-03T11:00:00", "Nobody Here", "Unknown")])

    def test_a_month_has_the_one_before_its_genres_and_decades(self):
        november = self.listens.summary("max", 2026, 11, "UTC")
        before = november["previous"]
        self.assertEqual((before["label"], before["totals"]["listens"], before["totals"]["days"], len(before["points"])),
                         ("October 2026", 2, 1, 31))
        self.assertEqual(before["points"][2], 2)  # both on 3 October
        self.assertEqual(before["totals"]["new_artists"], 0)  # Moby was first heard in September
        g = november["genres"]
        self.assertEqual(g["known"], 3)  # the song that isn't in the library has none
        self.assertEqual([(x["name"], x["family"]) for x in g["styles"]],
                         [("Downtempo", "Electronic"), ("Synth-pop", "Electronic"), ("Trip Hop", "Trip Hop")])  # a tie: as heard
        self.assertEqual(g["families"][0], {"name": "Electronic", "listens": 2})
        self.assertEqual(november["decades"], [{"decade": 1990, "listens": 2}, {"decade": 2000, "listens": 1}])
        self.assertEqual(november["discovery"], 0.75)  # three of four listens of artists new in November
        year = self.listens.summary("max", 2026, None, "UTC")
        self.assertEqual((year["previous"]["label"], year["previous"]["totals"]["listens"], len(year["previous"]["points"])), ("2025", 0, 12))
        self.assertIsNone(self.listens.summary("max", None, None, "UTC")["previous"])
        january = self.listens.summary("max", 2027, 1, "UTC")
        self.assertEqual(january["previous"]["label"], "December 2026")

    def test_the_style_of_a_song_in_a_mix_is_the_one_heard_in_it(self):
        songs = ["porcelain", "eple", "teardrop", "not-here"]
        heard = {"porcelain": "Electronic---Downtempo", "eple": "Electronic---Synth-pop"}
        self.assertEqual(self.listens.heard_styles(songs), heard)  # Teardrop has a tag alone
        self.store.set_genres("teardrop", "sound", ["Electronic---Trip Hop"], [0.7])  # analysed since the styles were read
        self.assertEqual(self.listens.heard_styles(songs), {**heard, "teardrop": "Electronic---Trip Hop"})
        self.assertEqual(self.listens.song_facts()[1]["teardrop"], "Trip Hop")  # Listening's own: with the next read of them

    def test_a_songs_name_is_looked_up_before_every_song_is_read(self):
        with mock.patch.object(self.listens, "_songs", side_effect=AssertionError("every song was read")):
            self.assertEqual(self.listens.song_named("moby", "PORCELAIN"), "porcelain")
            self.listens.add("max", [self.row("2026-11-05T10:00:00", "Moby", "Porcelain")])
        self.assertEqual(self.listens.song_named("Moby", "Porcelain!"), "porcelain")  # written otherwise: among all of them
        self.assertIsNone(self.listens.song_named("Moby", "Honey"))
        self.assertEqual(self.listens.top("max", "songs")[0]["listens"], 5)  # the listen was the song's

    def test_the_profile_over_all_time(self):
        p = self.listens.profile("max", "UTC")
        self.assertEqual([(m["label"], m["listens"], m["new_artists"]) for m in p["months"]],
                         [("Sep 2026", 1, 1), ("Oct 2026", 2, 0), ("Nov 2026", 4, 3)])
        self.assertEqual(p["artists"][0]["artist"], "Moby")
        self.assertEqual(p["artists"][0]["months"], [1, 2, 1])
        self.assertEqual(sum(sum(h) for h in p["clock"]), 7)
        self.assertEqual(p["clock"][6][10], 2)  # Sundays 20 September and 1 November, 10:00
        self.assertEqual(p["genres"]["names"][0], "Downtempo")  # four listens of Porcelain
        self.assertEqual([m["counts"][0] for m in p["genres"]["months"]], [1, 2, 1])
        self.assertEqual(p["decades"][0], {"decade": 1990, "listens": 5})
        f = p["fingerprint"]
        self.assertEqual(f["axes"], ["Consistency", "Discovery", "Variety", "Concentration", "Replay"])
        self.assertEqual(len(f["recent"]), 5)
        self.assertTrue(all(0 <= v <= 100 for v in f["recent"]))
        self.assertEqual(f["recent"][1], 100.0)  # every artist was first heard in the last twelve months
        self.assertEqual(f["recent"][3], 100.0)  # fewer than ten artists: all in the ten most played
        self.assertEqual(f["recent"][4], round(3 / 7 * 100, 1))  # Porcelain heard again three times
        self.assertIsNone(f["before"])
        self.assertEqual(p["totals"]["artists"], 4)
        # Kept until a listen comes in.
        self.assertIs(self.listens.profile("max", "UTC"), p)
        self.listens.add("max", [self.row("2026-11-04T11:00:00", "Moby", "Porcelain", id="porcelain")])
        self.assertEqual(self.listens.profile("max", "UTC")["months"][-1]["listens"], 5)

    def test_an_artist_first_heard_next_month_by_a_wrong_clock_doesnt_break_it(self):
        months = len(self.listens.profile("max", "UTC")["months"])
        self.listens.now = lambda: self.row("2026-11-30T23:30:00", "", "")["at"]
        self.listens.add("max", [self.row("2026-12-01T00:30:00", "Ahead", "Of Time")])
        p = self.listens.profile("max", "UTC")
        self.assertEqual(len(p["months"]), months)
        self.listens.now = lambda: self.row("2026-12-01T01:00:00", "", "")["at"]  # that month begins: not the kept answer
        self.assertEqual([(m["label"], m["new_artists"]) for m in self.listens.profile("max", "UTC")["months"]][-1], ("Dec 2026", 1))

    def test_a_listener_with_nothing_has_an_empty_profile(self):
        p = self.listens.profile("nobody", "UTC")
        self.assertEqual((p["months"], p["fingerprint"], p["totals"]["listens"]), ([], None, 0))


class EveryArtistOfASong(Fresh):
    """0.47: a listen of "A feat. B" counts for A and for B, as the song's tags have them (15 Nov:
    "Fred V & Grafix feat. Amy J Pryce" was an artist of its own on Listening)."""

    LINE = "Fred V & Grafix feat. Amy J Pryce"

    def setUp(self):
        super().setUp()
        song = {"title": "Ignite", "artist": self.LINE, "album": "Oxygen", "duration": 306.0, "suffix": "flac",
                "tag_bpm": None, "artists": ["Fred V & Grafix", "Amy J Pryce"]}
        self.store.add_songs([dict(song, id="ignite"),
                              {**song, "id": "ultra", "title": "Ultraviolet", "artist": "Fred V & Grafix",
                               "artists": ["Fred V & Grafix"]}])
        self.listens.add("max", [self.row("2026-11-01T10:00:00", self.LINE, "Ignite", id="ignite", album="Oxygen"),
                                 self.row("2026-11-01T10:10:00", "Fred V & Grafix", "Ultraviolet", id="ultra", album="Oxygen"),
                                 # the same credit line from a file, for a song that isn't here: split as the line is here
                                 self.row("2026-11-01T10:20:00", self.LINE, "Altitude", album="Oxygen"),
                                 self.row("2026-11-01T10:30:00", "Someone & Friends", "Theirs")])

    def test_a_listen_counts_for_each_artist_on_its_song(self):
        top = self.listens.top("max", "artists")
        self.assertEqual([(r["artist"], r["listens"]) for r in top],
                         [("Fred V & Grafix", 3), ("Amy J Pryce", 2), ("Someone & Friends", 1)])  # a name with "&" stays whole
        self.assertEqual(top[0]["song"], "ultra")
        self.assertIsNone(top[1]["song"])  # a guest: not the host's picture
        page = self.listens.summary("max", 2026, 11)
        self.assertEqual(page["totals"]["artists"], 3)
        self.assertEqual(sorted(r["artist"] for r in page["new_artists"]), ["Amy J Pryce", "Fred V & Grafix", "Someone & Friends"])
        self.assertEqual(self.listens.totals("max")["artists"], 3)
        self.assertEqual(self.listens.totals("max")["new_artists"], 3)

    def test_the_album_is_its_first_artists_once(self):
        albums = self.listens.top("max", "albums")
        self.assertEqual([(r["album"], r["artist"], r["listens"]) for r in albums], [("Oxygen", "Fred V & Grafix", 3)])
        self.assertEqual(self.listens.summary("max")["totals"]["albums"], 1)

    def test_an_artists_page_has_every_listen_they_are_on(self):
        guest = self.listens.artist("max", "Amy J Pryce")
        self.assertEqual((guest["artist"], guest["totals"]["listens"], guest["totals"]["rank"]), ("Amy J Pryce", 2, 2))
        self.assertEqual([r["title"] for r in guest["songs"]], ["Altitude", "Ignite"])
        host = self.listens.artist("max", "fred v & grafix")
        self.assertEqual((host["totals"]["listens"], host["totals"]["songs"], host["totals"]["albums"]), (3, 3, 1))
        # An address kept from before, with the whole line: its first artist's page.
        self.assertEqual(self.listens.artist("max", self.LINE)["artist"], "Fred V & Grafix")
        self.assertIsNone(self.listens.artist("max", "Nobody"))

    def test_lastfm_gets_the_songs_first_artist(self):
        self.listens.connect_lastfm("max", "key", "shh!", "max", "right")
        self.now = at("2026-11-11T12:00:00")
        self.listens.add("max", [self.row("2026-11-11T11:00:00", self.LINE, "Ignite", id="ignite", album="Oxygen"),
                                 self.row("2026-11-11T11:10:00", "Someone & Friends", "Theirs")])
        self.listens.relay()
        self.assertEqual([[(artist, title) for _, artist, title in sent] for sent in self.lastfm.sent],
                         [[("Fred V & Grafix", "Ignite"), ("Someone & Friends", "Theirs")]])
        self.assertEqual(self.listens.first_artist(self.LINE), "Fred V & Grafix")  # by the line, without the song
        self.assertEqual(self.listens.first_artist("A feat. B"), "A feat. B")  # nothing here says: left as it is

    def test_a_library_read_again_splits_what_was_kept_before(self):
        self.listens.add("max", [self.row("2026-11-02T10:00:00", "Old • Line", "Song", id="old")])
        self.assertEqual(self.listens.top("max", "artists", at("2026-11-02T00:00:00"))[0]["artist"], "Old • Line")
        self.store.add_songs([{"id": "old", "title": "Song", "artist": "Old • Line", "album": "", "duration": 100.0,
                               "suffix": "mp3", "tag_bpm": None, "artists": ["Old", "Line"]}])
        self.listens.add("max", [self.row("2026-11-02T11:00:00", "Old • Line", "Song", id="old")])
        top = self.listens.top("max", "artists", at("2026-11-02T00:00:00"))
        self.assertEqual(sorted((r["artist"], r["listens"]) for r in top), [("Line", 2), ("Old", 2)])

    def test_numbers_kept_from_before_a_library_read_are_worked_out_again(self):
        self.listens.add("max", [self.row("2026-11-02T10:00:00", "Old • Line", "Song", id="old")])
        self.assertEqual(self.listens.summary("max", 2026, 11)["totals"]["artists"], 4)
        self.store.add_songs([{"id": "old", "title": "Song", "artist": "Old • Line", "album": "", "duration": 100.0,
                               "suffix": "mp3", "tag_bpm": None, "artists": ["Old", "Line"]}])
        self.assertEqual(self.listens.summary("max", 2026, 11)["totals"]["artists"], 5)  # no new listen was needed

    def test_the_first_listen_of_someone_with_none_in_memory(self):
        self.assertEqual(self.listens.summary("new")["totals"]["listens"], 0)
        self.listens.add("new", [self.row("2026-11-02T10:00:00")])
        self.assertEqual(self.listens.summary("new")["totals"]["listens"], 1)


class InMemory(Fresh):
    """0.47: the numbers are worked out from the listens kept in memory; they're the database's at every moment."""

    def test_a_listen_added_later_or_from_before_is_counted(self):
        self.listens.add("max", [self.row("2026-11-01T10:00:00"), self.row("2026-11-03T10:00:00", title="Later")])
        self.assertEqual(self.listens.summary("max")["totals"]["listens"], 2)
        self.listens.add("max", [self.row("2026-11-04T10:00:00", title="Newest")])
        self.listens.add("max", [self.row("2026-11-02T10:00:00", title="Kept offline")])  # from before the last one
        page = self.listens.summary("max", 2026, 11)
        self.assertEqual(page["totals"]["listens"], 4)
        self.assertEqual(page["records"]["streak"], 4)
        self.assertEqual(page["records"]["first"]["title"], "Eple")
        seconds = [r[L.AT] for r in self.listens.book("max").rows]
        self.assertEqual(seconds, sorted(seconds))
        self.assertEqual(self.listens.count("max"), len(self.listens.book("max").rows))

    def test_two_asks_at_once_read_the_listens_once(self):
        """1.4.5: the page asks for all time's numbers and a month's at once."""
        self.listens.add("max", [self.row("2026-11-01T10:00:00")])
        self.listens.library()
        reads, rows, asked = [], self.store._rows, threading.Barrier(2, timeout=10)

        def counted(sql, *args):
            if "FROM listens WHERE user" in sql:
                reads.append(sql)
                time.sleep(0.1)  # the other ask comes meanwhile
            return rows(sql, *args)

        def ask():
            asked.wait()
            books.append(self.listens.book("max"))
        books = []
        with mock.patch.object(self.store, "_rows", counted):
            threads = [threading.Thread(target=ask) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
        self.assertEqual((len(books), books[0] is books[1], len(reads)), (2, True, 1))

    def test_removed_and_renamed_listens_leave_memory(self):
        self.listens.add("max", [self.row("2026-11-01T10:00:00")], source="lastfm")
        self.listens.add("Other", [self.row("2026-11-02T10:00:00")])
        self.assertEqual([u["listens"] for u in self.listens.users()], [1, 1])
        self.assertEqual(self.listens.summary("max")["totals"]["listens"], 1)
        self.listens.rename("Other", "max")
        self.assertEqual(self.listens.summary("max")["totals"]["listens"], 2)
        self.assertEqual([(u["user"], u["listens"]) for u in self.listens.users()], [("max", 2)])
        self.assertEqual(self.listens.remove("max", "lastfm"), 1)
        self.assertEqual(self.listens.summary("max")["totals"]["listens"], 1)
        self.assertEqual(self.listens.top("max", "songs")[0]["listens"], 1)

    def test_the_days_and_hours_are_the_zones(self):
        self.listens.add("max", [self.row("2026-10-31T22:30:00")])  # 00:30 on 1 Nov in Helsinki (UTC+2 by then)
        page = self.listens.summary("max", 2026, 11, "Europe/Helsinki")
        self.assertEqual((page["totals"]["listens"], page["hours"][0], page["records"]["busiest_day"]["date"]), (1, 1, "2026-11-01"))
        self.assertEqual(self.listens.summary("max", 2026, 11, "UTC")["totals"]["listens"], 0)

    def test_what_was_sent_on_is_counted_as_it_changes(self):
        self.listens.connect_lastfm("max", "key", "shh!", "max", "right")
        self.listens.add("max", [self.row("2026-11-11T11:00:00")])
        self.assertEqual(self.listens.lastfm_status("max")["waiting"], 1)
        self.listens.relay()
        status = self.listens.lastfm_status("max")
        self.assertEqual((status["waiting"], status["sent"]), (0, 1))

    def test_listens_leave_memory_when_not_asked_for_and_come_back(self):
        self.listens.add("max", [self.row("2026-11-01T10:00:00")])
        self.assertEqual(self.listens.summary("max")["totals"]["listens"], 1)
        self.assertEqual(self.listens.memory(), {"minutes": 30, "listens": 1})
        self.now += 29 * 60
        self.assertFalse(self.listens.tidy())
        self.now += 2 * 60
        self.assertTrue(self.listens.tidy())
        self.assertEqual(self.listens.memory()["listens"], 0)
        self.listens.add("max", [self.row("2026-11-02T10:00:00")])
        self.assertEqual(self.listens.summary("max")["totals"]["listens"], 2)  # read again, with what came since
        self.assertFalse(self.listens.set_memory(7))
        self.assertTrue(self.listens.set_memory(-1))
        self.now += 10 ** 6
        self.assertFalse(self.listens.tidy())
        self.assertEqual(self.listens.memory(), {"minutes": -1, "listens": 2})
        self.assertTrue(self.listens.set_memory(0))  # not kept: gone at once
        self.assertEqual(self.listens.memory()["listens"], 0)
        self.assertEqual(L.Listens(self.store, now=lambda: self.now).memory_minutes, 0)  # the choice is kept


if __name__ == "__main__":
    unittest.main()
