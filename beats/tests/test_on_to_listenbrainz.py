"""Listens sent on to ListenBrainz (beats/on_to_listenbrainz.py): against a server of its own here that answers as
ListenBrainz does, so the calls are the real ones."""

import http.server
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
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from beats import listens as L  # noqa: E402
from beats import on_to_listenbrainz as O  # noqa: E402
from beats.store import Store  # noqa: E402
from beats.vault import Vault  # noqa: E402
from test_service import Service  # noqa: E402

NOW = 1798560000
TOKEN = "0a1b2c3d-secret-token"


class FakeListenBrainz:
    """Keeps what it's sent. ``fail``: the status it answers a submit with; ``unlisted``: it can't say what it has;
    ``moved``: where it says every call has gone; ``page``: how many listens it lists at once."""

    def __init__(self):
        self.kept, self.playing, self.calls, self.agents = [], [], [], set()
        self.fail, self.unlisted, self.moved, self.page = None, None, None, 1000
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, code, said):
                data = json.dumps(said).encode()
                self.send_response(code)
                if code == 302:
                    self.send_header("Location", fake.moved)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def handle_one(self, body=None):
                parts = urllib.parse.urlsplit(self.path)
                fake.calls.append(parts.path)
                fake.agents.add(self.headers["User-Agent"])
                if fake.moved:
                    return self.answer(302, {})
                good = self.headers["Authorization"] == "Token " + TOKEN
                if parts.path == "/1/validate-token":
                    return self.answer(200, {"code": 200, "valid": good, **({"user_name": "max lb"} if good else {})})
                if not good:
                    return self.answer(401, {"code": 401, "error": "Invalid authorization token."})
                if parts.path == "/1/user/max%20lb/listens":
                    if fake.unlisted:
                        return self.answer(fake.unlisted, {"error": "no"})
                    before = int(urllib.parse.parse_qs(parts.query)["max_ts"][0])
                    older = sorted((r for r in fake.kept if r["listened_at"] < before), key=lambda r: -r["listened_at"])
                    return self.answer(200, {"payload": {"listens": older[:fake.page]}})
                if fake.fail:
                    return self.answer(fake.fail, {"code": fake.fail, "error": "Not now"})
                if any(r["track_metadata"]["track_name"] == "Refused" for r in body["payload"]):
                    return self.answer(400, {"code": 400, "error": "A listen isn't right"})
                if body["listen_type"] == "playing_now":
                    fake.playing += body["payload"]
                else:
                    fake.kept += body["payload"]
                return self.answer(200, {"status": "ok"})

            def do_GET(self):
                self.handle_one()

            def do_POST(self):
                self.handle_one(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def titles(self):
        return [r["track_metadata"]["track_name"] for r in self.kept]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def listen(at, title="Honey", artist="Moby", **more):
    return {"listened_at": at, "track_metadata": {"artist_name": artist, "track_name": title, **more}}


def until(true, seconds=5):
    end = time.time() + seconds
    while time.time() < end and not true():
        time.sleep(0.01)
    return true()


class Addresses(unittest.TestCase):
    def test_what_is_typed_becomes_the_apis_address(self):
        for typed, want in (("", O.HOME), (None, O.HOME), ("listenbrainz.org", O.HOME), ("https://api.listenbrainz.org/1/", O.HOME),
                            ("koito.example", "https://koito.example/apis/listenbrainz/1"),
                            ("http://nas:4110/", "http://nas:4110/apis/listenbrainz/1"),
                            ("http://nas:4110/apis/listenbrainz", "http://nas:4110/apis/listenbrainz/1"),
                            ("http://nas:4110/apis/listenbrainz/1", "http://nas:4110/apis/listenbrainz/1"),
                            ("http://192.168.1.5:4110", "http://192.168.1.5:4110/apis/listenbrainz/1"),
                            ("https://notlistenbrainz.org", "https://notlistenbrainz.org/apis/listenbrainz/1")):
            self.assertEqual(O.api_root(typed), want, typed)
        for wrong in ("ftp://nas", "file:///etc/passwd", "http://", "http://a:b@nas", "http://nas:port", "http://nas/?a=1", "http://[nas",
                      "http://koito.example", "http://203.0.114.5:4110", "http://[2606:4700::1111]:4110"):  # the token would cross the internet unencrypted
            with self.assertRaises(ValueError, msg=wrong):
                O.api_root(wrong)
        self.assertEqual((O.place(O.HOME), O.place("http://nas:4110/apis/listenbrainz/1")), ("ListenBrainz", "nas:4110"))


    def test_a_token_goes_out_encrypted_however_https_is_written(self):
        for address, safe in (("HTTPS://koito.example", True), ("https://koito.example", True), ("http://koito.example", False), ("http://nas", True)):
            self.assertEqual(O.OnToListenBrainz._safe(address), safe, address)


class On(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(os.path.join(self.tmp, "beats.db"))
        self.fake = FakeListenBrainz()
        self.addCleanup(self.fake.close)
        self.now, self.waited = NOW, []
        self.listens = self.again()

    def again(self):
        """The listens as after a start."""
        return L.Listens(self.store, Vault(self.tmp), now=lambda: self.now, listenbrainz=O.Client(wait=self.waited.append))

    @property
    def onward(self):
        return self.listens.onward

    def connect(self, user="max"):
        return self.onward.connect(user, TOKEN, self.fake.url)

    def add(self, after, title="Honey", artist="Moby", source="siansa", user="max", **more):
        return self.listens.add(user, [{"at": NOW + after, "artist": artist, "title": title, **more}], source=source)

    def relay(self):
        self.now += O.SETTLE
        return self.onward.relay()

    def test_new_listens_go_on_and_files_never(self):
        with self.assertRaises(O.ListenBrainzError) as e:
            self.onward.connect("max", "wrong", self.fake.url)
        self.assertEqual(e.exception.code, 401)
        for token in ("", None, "two\nlines", "tökén"):
            with self.assertRaises(ValueError):
                self.onward.connect("max", token, self.fake.url)
        self.assertFalse(self.onward.status("max")["connected"])
        self.add(-100, "Before")
        status = self.connect()
        self.assertEqual((status["connected"], status["name"], status["place"]), (True, "max lb", self.fake.url[7:-2]))
        self.assertNotIn(TOKEN, json.dumps(self.store.setting(O.SETTING)) + json.dumps(status))
        self.add(-50, "Played before, sent late")
        self.add(1, "Honey", album="Play", album_artist="Moby", duration=208)
        self.add(300, "Archangel", "Burial", source="scrobbler", client="Pano Scrobbler")
        self.add(400, "From a file", source="koito")
        self.add(500, "Navidrome's own to send", source="opensubsonic")
        self.add(600, "Another's", user="kids")
        self.assertEqual(self.onward.status("max")["waiting"], 2)
        self.assertEqual(self.onward.relay(), {})  # another scrobbler may be sending it this moment
        self.assertEqual(self.relay(), {"max": 2})
        first, second = self.fake.kept
        self.assertEqual(first, {"listened_at": NOW + 1, "track_metadata": {
            "artist_name": "Moby", "track_name": "Honey", "release_name": "Play", "additional_info": {
                "submission_client": "Siansa Beats", "submission_client_version": O.__version__, "media_player": "Siansa",
                "duration_ms": 208000, "release_artist_name": "Moby"}}})
        self.assertEqual(second["track_metadata"]["additional_info"]["media_player"], "Pano Scrobbler")
        self.assertNotIn("release_name", second["track_metadata"])
        self.assertEqual(self.fake.agents, {f"SiansaBeats/{O.__version__} (https://siansa.app)"})
        self.assertEqual(self.relay(), {"max": 0})  # nothing twice
        status = self.onward.status("max")
        self.assertEqual((status["sent"], status["waiting"], status["error"]), (2, 0, None))
        self.assertTrue(self.waited)  # no more than a call a second

    def test_a_play_thats_there_already_isnt_sent(self):
        self.connect()
        self.fake.kept = [listen(NOW + 10), listen(NOW + 500, "Archangel", "Burial"), listen(NOW + 1000, "Eple", "Röyksopp")]
        self.add(12, "Honey", duration=200)  # the app sent this one itself, a moment apart
        self.add(212, "Honey", duration=200)  # played again right after: another listen
        self.add(500, "ARCHANGEL", "burial")
        self.add(700, "Eple", "Röyksopp", duration=200)  # played before the one that's there
        self.assertEqual(self.relay(), {"max": 2})
        self.assertEqual([r["listened_at"] for r in self.fake.kept[3:]], [NOW + 212, NOW + 700])
        self.assertEqual(self.onward.status("max")["waiting"], 0)

    def test_the_plays_there_already_are_looked_for_back_to_the_oldest_that_waits(self):
        self.connect()
        self.fake.page = 3
        self.fake.kept = [listen(NOW + 10)] + [listen(NOW + 1000 + n * 300, f"Other {n}") for n in range(8)]
        self.add(10)
        self.add(5000, "Archangel", "Burial")
        self.assertEqual(self.relay(), {"max": 1})
        self.assertEqual(self.fake.titles()[9:], ["Archangel"])

    def test_a_second_that_fills_a_whole_list_doesnt_hide_whats_before_it(self):
        self.connect()
        self.fake.page = 3
        self.fake.kept = [listen(NOW + 10)] + [listen(NOW + 1000, f"Imported {n}") for n in range(4)]
        self.add(10)
        self.add(5000, "Archangel", "Burial")
        self.assertEqual(self.relay(), {"max": 1})
        self.assertEqual(self.fake.titles()[5:], ["Archangel"])

    def test_an_error_goes_once_everything_is_found_there(self):
        self.connect()
        self.add(10)
        self.fake.unlisted = 503
        self.relay()
        self.assertTrue(self.onward.status("max")["error"])
        self.fake.unlisted, self.fake.kept = None, [listen(NOW + 10)]
        self.assertEqual(self.relay(), {"max": 0})
        status = self.onward.status("max")
        self.assertEqual((status["sent"], status["waiting"], status["error"]), (1, 0, None))

    def test_nothing_goes_once_its_switched_off_or_connected_again(self):
        for change in (lambda: self.onward.pause("max", True), lambda: self.onward.disconnect("max"), self.connect):
            self.connect()
            self.now += 1000
            self.add(self.now - NOW)
            self.now += 10
            # Switched off while the service is asked what it has.
            with mock.patch.object(self.onward.client, "listens", side_effect=lambda *_, change=change: change() and []):
                self.assertEqual(self.relay(), {"max": 0})
            self.assertEqual((self.fake.kept, self.onward.status("max")["waiting"]), ([], 0))

    def test_listens_that_keep_coming_hold_the_others_up_for_a_while_only(self):
        self.connect()
        sent = []
        for i in range(6):  # one comes 5 seconds before each look, every 30 seconds
            self.now += 25
            self.add(self.now - NOW, f"Song {i}")
            self.now += 5
            sent.append(self.onward.relay().get("max", 0))
        self.assertEqual(sent, [0, 0, 3, 0, 0, 3])

    def test_whats_playing_isnt_said_once_its_switched_off(self):
        self.connect()
        keys = self.onward._keys("max")
        self.onward.disconnect("max")  # while it waited for its turn
        self.onward._say_playing("max", keys, {"artist": "Moby", "title": "Honey"})
        self.assertEqual((self.fake.playing, self.onward.trouble), ([], {}))

    def test_another_account_is_told_whats_playing_too(self):
        self.connect()
        for _ in range(2):
            self.onward.playing("max", {"artist": "Moby", "title": "Honey"})
            self.assertTrue(until(lambda: not self.onward._saying))
        self.assertEqual(len(self.fake.playing), 1)
        self.connect()
        self.onward.playing("max", {"artist": "Moby", "title": "Honey"})
        self.assertTrue(until(lambda: not self.onward._saying))
        self.assertEqual(len(self.fake.playing), 2)

    def test_an_account_connected_just_as_a_song_starts_is_told_the_next_time(self):
        self.connect()
        read, others = self.onward._keys, []

        def meanwhile(user):
            keys = read(user)
            if not others:
                others.append(threading.Thread(target=self.connect))
                others[0].start()
                others[0].join(1)
            return keys
        with mock.patch.object(self.onward, "_keys", side_effect=meanwhile):
            self.onward.playing("max", {"artist": "Moby", "title": "Honey"})
            others[0].join(5)
            self.assertTrue(until(lambda: not self.onward._saying))
        self.fake.playing.clear()
        self.onward.playing("max", {"artist": "Moby", "title": "Honey"})
        self.assertTrue(until(lambda: not self.onward._saying))
        self.assertEqual(len(self.fake.playing), 1)

    def test_a_new_listen_with_a_removed_ones_id_still_waits(self):
        self.connect()
        self.add(10)
        send = self.onward.client.submit

        def submit(*args):
            self.listens.remove("max")
            self.add(900, "Archangel", "Burial")
            return send(*args)
        with mock.patch.object(self.onward.client, "submit", side_effect=submit):
            self.onward._relay_user("max", dict(self.onward._keys("max")))
        self.assertIn("Honey", self.fake.titles())
        self.assertIn("Archangel", self.fake.titles())

    def test_a_listen_that_became_anothers_meanwhile_still_waits_for_their_account(self):
        self.connect("old")
        self.connect("max")
        self.add(10, user="old")

        def join(*_):
            self.listens.rename("old", "max")
            return [(NOW + 10, "Moby", "Honey")]  # old's account has it, max's may not
        with mock.patch.object(self.onward.client, "listens", side_effect=join):
            self.onward._relay_user("old", self.onward._keys("old"))
        self.assertEqual(self.onward.status("max")["waiting"], 1)
        self.assertEqual(self.relay(), {"max": 1})

    def test_what_went_before_it_was_switched_off_still_counts(self):
        self.connect()
        self.add(10)
        self.add(500, "Archangel", "Burial")
        send = self.onward.client.submit

        def submit(keys, rows, still):
            if len(rows) > 1:
                raise O.ListenBrainzError("turned down", 400)  # so each goes by itself
            send(keys, rows, still)
            self.onward.pause("max", True)
        with mock.patch.object(self.onward.client, "submit", side_effect=submit):
            self.assertEqual(self.relay(), {"max": 1})
        self.assertEqual(self.fake.titles(), ["Honey"])

    def test_a_listen_kept_while_another_account_is_connected_isnt_for_that_one(self):
        self.connect()
        self.now += 100

        def named(*_):
            self.connect()
        with mock.patch.object(self.listens, "_named", side_effect=named):
            self.add(10)
        self.assertEqual(self.onward.status("max")["waiting"], 0)

    def test_a_server_that_cant_say_what_it_has_is_just_sent_them(self):
        self.connect()
        self.fake.unlisted = 404
        self.add(10)
        self.assertEqual(self.relay(), {"max": 1})
        self.fake.unlisted = 503  # away for a moment: looked at again later
        self.add(300)
        self.assertEqual(self.relay(), {"max": 0})
        self.fake.unlisted = None
        self.assertEqual(self.relay(), {"max": 1})

    def test_a_list_that_isnt_one_holds_up_nobody_else(self):
        self.connect("alma")
        self.connect("max")
        self.add(10, user="alma")
        self.add(20, user="max")
        ask = self.onward.client.call
        broken = iter([5])

        def call(keys, path, *args, **kwargs):
            if "/listens?" in path and (n := next(broken, None)):
                return {"payload": {"listens": n}}
            return ask(keys, path, *args, **kwargs)
        with mock.patch.object(self.onward.client, "call", side_effect=call):
            self.assertEqual(self.relay(), {"alma": 0, "max": 1})
        self.assertIn("no list of listens", self.onward.status("alma")["error"])
        self.assertEqual(self.onward.status("alma")["waiting"], 1)
        with mock.patch.object(self.onward.client, "call", return_value={"payload": {"listens": None}}):
            self.assertEqual(self.onward.client.listens(self.onward._keys("max"), NOW), [])
        for answer in ({}, {"payload": {}}, {"payload": None}):  # none at all isn't an empty one
            with mock.patch.object(self.onward.client, "call", return_value=answer), \
                    self.assertRaisesRegex(O.ListenBrainzError, "no list of listens"):
                self.onward.client.listens(self.onward._keys("max"), NOW)

    def test_listens_wait_while_it_cant_take_them(self):
        self.connect()
        self.add(10)
        for code, said in ((500, "tried again later"), (429, "tried again later"), (404, "tried again later"), (401, "connect again")):
            self.fake.fail = code
            self.assertEqual(self.relay(), {"max": 0})
            status = self.onward.status("max")
            self.assertIn(said, status["error"])
            self.assertEqual(status["waiting"], 1)
        self.fake.fail = None
        self.now += 30 * 86400  # it takes old listens, unlike Last.fm
        self.assertEqual(self.relay(), {"max": 1})
        self.assertIsNone(self.onward.status("max")["error"])

    def test_one_listen_it_wont_have_doesnt_hold_up_the_rest(self):
        self.connect()
        for n in range(7):
            self.add(n * 300, "Refused" if n == 4 else f"Song {n}")
        self.assertEqual(self.relay(), {"max": 6})
        self.assertEqual(self.fake.titles(), [f"Song {n}" for n in (0, 1, 2, 3, 5, 6)])
        status = self.onward.status("max")
        self.assertEqual((status["sent"], status["turned_away"], status["waiting"]), (6, 1, 0))

    def test_the_token_never_follows_a_redirect(self):
        other = FakeListenBrainz()
        self.addCleanup(other.close)
        self.fake.moved = other.url + "/validate-token"
        with self.assertRaises(O.ListenBrainzError) as e:
            self.connect()
        self.assertEqual(e.exception.code, 302)
        self.assertEqual(other.calls, [])

    def test_a_server_thats_away_or_isnt_one(self):
        gone = FakeListenBrainz()
        gone.close()
        with self.assertRaisesRegex(O.ListenBrainzError, "couldn't be reached"):
            self.onward.connect("max", TOKEN, gone.url)

        class Page:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def read(self):
                return b"<html>"
        with self.assertRaisesRegex(O.ListenBrainzError, "isn't JSON"):
            O.Client(lambda request, timeout: Page()).user({"token": "t", "address": O.HOME})

    def test_the_switch_and_disconnecting(self):
        self.assertFalse(self.onward.pause("max", True))
        self.assertFalse(self.onward.disconnect("max"))
        self.connect()
        self.add(1, "Waiting")
        self.assertTrue(self.onward.pause("MAX", True))
        self.now += 100
        self.add(50, "While off")
        self.listens.set_playing("max", {"artist": "Moby", "title": "Honey"})
        self.assertEqual(self.relay(), {})
        self.assertTrue(self.onward.status("max")["paused"])
        self.now = NOW + 200
        self.assertTrue(self.onward.pause("max", False))
        self.add(60, "While off, come late")
        self.add(300, "On again")
        self.now = NOW + 400
        self.assertEqual(self.relay(), {"max": 1})
        self.assertEqual((self.fake.titles(), self.fake.playing), (["On again"], []))
        self.add(600, "Not sent")
        self.assertTrue(self.onward.disconnect("max"))
        self.assertEqual(self.relay(), {})
        self.assertEqual(self.onward.status("max")["waiting"], 0)
        self.connect()  # another account: what waited for the first isn't its
        self.assertEqual(self.relay(), {"max": 0})

    def test_whats_playing_is_said_on_once(self):
        self.connect()
        playing = {"artist": "Moby", "title": "Honey", "duration": 200, "client": "Finamp"}
        self.listens.set_playing("max", playing)
        self.assertTrue(until(lambda: self.fake.playing))
        self.listens.set_playing("max", playing)  # come back from another Siansa Beats: it ends here
        self.assertEqual(self.onward._said["max"][1], NOW)
        self.now += 200
        self.listens.set_playing("max", playing)  # played again
        self.assertTrue(until(lambda: len(self.fake.playing) == 2))
        self.assertNotIn("listened_at", self.fake.playing[0])
        self.assertEqual(self.fake.playing[0]["track_metadata"]["additional_info"]["media_player"], "Finamp")
        self.fake.fail = 500
        self.listens.set_playing("max", {"artist": "Moby", "title": "Go"})
        self.assertTrue(until(lambda: self.onward.status("max")["error"]))
        self.assertIn("wasn't told what's playing", self.onward.status("max")["error"])
        self.fake.fail = None
        self.listens.set_playing("max", playing)
        self.assertTrue(until(lambda: not self.onward.status("max")["error"]))

    def test_joining_two_listeners_moves_it_along(self):
        self.connect("")
        self.add(10, user="max")
        self.add(-10, "Before", user="max")
        self.listens.rename("", "max")
        self.assertTrue(self.onward.status("max")["connected"])
        self.assertFalse(self.onward.status("")["connected"])
        self.assertEqual(self.relay(), {"max": 1})
        self.assertEqual(self.fake.titles(), ["Honey"])

    def test_what_waited_for_ones_account_isnt_for_the_others(self):
        self.connect("old")
        self.add(10, user="old")
        self.now += 100
        self.connect("max")
        self.add(150, "Since", user="old")
        self.listens.rename("old", "max")
        self.assertEqual(self.relay(), {"max": 1})
        self.assertEqual(self.fake.titles(), ["Since"])
        self.onward.pause("max", True)
        self.connect("old")
        self.add(500, "Later", user="old")
        self.listens.rename("old", "max")
        self.assertEqual(self.onward.status("max")["waiting"], 0)

    def test_a_listener_is_known_by_it_before_a_listen_is_kept(self):
        self.connect("Max")
        self.assertEqual(self.listens.who("max"), "Max")
        self.assertEqual([u["user"] for u in self.listens.users()], ["Max"])
        self.assertTrue(self.listens.users()[0]["to_listenbrainz"]["connected"])

    def test_after_a_start_and_with_an_older_database(self):
        with self.store._write():  # as a version before 1.9 left it
            self.store.db.execute("DROP INDEX listens_waiting_lb")
            self.store.db.execute("ALTER TABLE listens DROP COLUMN lb_relayed")
        self.listens = self.again()
        self.connect()
        self.add(10)
        self.listens = self.again()
        self.assertEqual(self.onward.relay(), {"max": 1})

    def test_songs_changed_fast_are_said_one_at_a_time_and_only_the_latest(self):
        self.connect()
        going, go, said = threading.Event(), threading.Event(), []

        def slow(keys, row, still):
            said.append((row["title"], still()))
            going.set()
            go.wait(5)
        with mock.patch.object(self.onward.client, "now_playing", side_effect=slow):
            self.onward.playing("max", {"artist": "Moby", "title": "Song 0"})
            self.assertTrue(going.wait(5))
            for i in range(1, 6):
                self.onward.playing("max", {"artist": "Moby", "title": f"Song {i}"})
            go.set()
            self.assertTrue(until(lambda: not self.onward._saying))
        self.assertEqual(said, [("Song 0", True), ("Song 5", True)])

    def test_an_address_that_isnt_one_keeps_what_was_connected(self):
        self.connect()
        self.add(10)
        for answer in ({"message": "hello"}, {"user_name": "someone"}):
            with mock.patch.object(self.onward.client, "call", return_value=answer), self.assertRaises(O.ListenBrainzError):
                self.onward.connect("max", TOKEN, "https://elsewhere.example")
        self.assertEqual(self.onward.status("max")["waiting"], 1)

    def test_what_went_before_the_rest_failed_counts(self):
        self.connect()
        self.add(10)
        self.add(500, "Archangel", "Burial")
        answers = [O.ListenBrainzError("turned down", 400), None, O.ListenBrainzError("away", 503)]
        with mock.patch.object(self.onward.client, "submit", side_effect=answers):
            self.assertEqual(self.relay(), {"max": 1})
        self.assertEqual((self.onward.status("max")["sent"], self.onward.status("max")["waiting"]), (1, 1))

    def test_a_public_http_address_from_before_gets_nothing(self):
        self.connect()
        self.add(10)
        saved = self.onward.relays()
        self.onward._save({"max": {**saved["max"], "address": "http://koito.example/apis/listenbrainz/1"}})
        with mock.patch.object(self.onward.client, "call", side_effect=AssertionError("sent")):
            self.onward.playing("max", {"artist": "Moby", "title": "Honey"})
            self.assertEqual(self.relay(), {})
        self.assertIn("needs https://", self.onward.status("max")["error"])
        self.assertEqual(self.onward.status("max")["waiting"], 1)

    def test_a_lost_key_is_said(self):
        self.connect()
        os.remove(os.path.join(self.tmp, "secret.key"))
        self.listens = self.again()
        self.add(10)
        self.assertEqual(self.relay(), {})
        self.assertIn("connect again", self.onward.status("max")["error"])
        with self.assertRaises(ValueError):
            self.listens.onward.vault = None
            self.connect()


class OnThePage(Service):
    def test_it_is_connected_on_the_page_without_showing_the_token(self):
        fake = FakeListenBrainz()
        self.addCleanup(fake.close)
        self.start()
        where = "/api/listens/to-listenbrainz"

        def refused(body, code, **more):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call(where, "POST", body, **more)
            self.assertEqual(e.exception.code, code)
            return json.loads(e.exception.read())["error"]
        refused({"user": "max", "token": "wrong", "address": fake.url}, 502)
        refused({"user": "max", "token": ""}, 400)
        refused({"user": "max", "token": TOKEN, "address": "ftp://nas"}, 400)
        made = self.call("/api/listens/tokens", "POST", {"user": "max"})["token"]
        self.assertIn("made here", refused({"user": "max", "token": made, "address": fake.url}, 400))
        status = self.call(where, "POST", {"user": "max", "token": TOKEN, "address": fake.url})
        self.assertEqual((status["connected"], status["name"]), (True, "max lb"))
        self.call("/api/v1/listens", "POST", {"user": "max", "listens": [{"at": int(time.time()) + 1, "artist": "Moby", "title": "Honey"}]})
        self.app.listens.onward._came.clear()
        self.assertEqual(self.app.listens.onward.relay(), {"max": 1})
        page = json.dumps(self.call("/api/listens?user=max"))
        self.assertIn('"to_listenbrainz": {"connected": true', page)
        _, report = self.call("/api/debug", raw=True)
        self.assertNotIn(TOKEN, page + report.decode())
        self.assertTrue(self.call(where, "POST", {"user": "max", "paused": True})["paused"])
        self.assertFalse(self.call(where, "POST", {"user": "max", "paused": False})["paused"])
        self.assertFalse(self.call(where, "POST", {"user": "max", "disconnect": True})["connected"])

    def test_another_sites_page_cant_say_where_listens_go(self):
        self.start()  # no password: whoever is at home may, but not a site open in a browser there
        where, off = "/api/listens/to-listenbrainz", {"user": "max", "disconnect": True}
        host = urllib.parse.urlsplit(self.base).netloc
        for headers in ({"Origin": "https://elsewhere.example"}, {"Origin": "null"}, {"Origin": "http://[bad"},
                        {"Origin": "http://127.0.0.1:1"}, {"Origin": "http://127.0.0.1"}, {"Origin": "http://127.0.0.1:port"},
                        {"Origin": "https://beats.example:8443", "X-Forwarded-Host": "beats.example"},
                        {"Origin": "http://beats.example", "X-Forwarded-Host": "beats.example", "X-Forwarded-Proto": "https"},
                        {"Origin": f"http://{host}", "Sec-Fetch-Site": "cross-site"}):
            with self.assertRaises(urllib.error.HTTPError, msg=headers) as e:
                self.call(where, "POST", off, headers=headers)
            self.assertEqual(e.exception.code, 403)
        for headers in ({}, {"Origin": f"http://{host}"}, {"Origin": "https://beats.example", "X-Forwarded-Host": "beats.example"},
                        {"Origin": "https://beats.example", "X-Forwarded-Host": "beats.example:443"},
                        {"Origin": "https://beats.example:8443", "X-Forwarded-Host": "beats.example:8443"},
                        {"Origin": "https://beats.example", "X-Forwarded-Host": "beats.example", "X-Forwarded-Proto": "https"},
                        {"Origin": "https://beats.example", "Sec-Fetch-Site": "same-origin"}):
            self.assertFalse(self.call(where, "POST", off, headers=headers)["connected"], headers)

    def test_another_sites_page_cant_set_the_password(self):
        self.start()
        path = "/api/access/password"  # text/plain: what a page may send elsewhere without asking first
        for origin in ("http://127.0.0.1:1", "https://elsewhere.example"):
            with self.assertRaises(urllib.error.HTTPError, msg=origin) as e:
                self.call(path, "POST", {"password": "taken-over"}, headers={"Origin": origin, "Content-Type": "text/plain"})
            self.assertEqual(e.exception.code, 403)
        self.assertFalse(self.app.access().get("password"))

    def test_an_apps_key_cant_say_where_listens_go(self):
        self.start(password="page", api_key="app-key")
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/listens/to-listenbrainz", "POST", {"user": "max", "disconnect": True}, headers={"Authorization": "Bearer app-key"}, password="")
        self.assertEqual(e.exception.code, 403)


if __name__ == "__main__":
    unittest.main()
