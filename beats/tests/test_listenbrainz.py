"""Other apps' scrobbles through the ListenBrainz address (beats.listenbrainz, 1.1, issue #274)."""

import json
import os
import sys
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from beats.listenbrainz import MOST_LISTENS, rows, Failed  # noqa: E402
from test_service import Service  # noqa: E402

LB = "/apis/listenbrainz/1/"


def listen(artist, title, at, album=None, ms=None, player=None):
    extra = {k: v for k, v in (("duration_ms", ms), ("media_player", player)) if v}
    meta = {"artist_name": artist, "track_name": title, **({"release_name": album} if album else {}),
            **({"additional_info": extra} if extra else {})}
    return {"listened_at": at, "track_metadata": meta}


class Payload(unittest.TestCase):
    def test_a_listen_is_read_as_listenbrainz_sends_it(self):
        got = rows([listen("Artist A", "Song B", 1700000000, album="Album C", ms=241500, player="Spotify")])
        self.assertEqual(got, [{"at": 1700000000, "artist": "Artist A", "title": "Song B", "album": "Album C",
                                "duration": 241, "album_artist": None, "client": "Spotify"}])

    def test_what_is_not_a_list_of_listens_is_turned_away(self):
        for payload in (None, {}, "x", [{}], [{"track_metadata": {"artist_name": "A"}}],
                        [listen("A", "B", 1)] * (MOST_LISTENS + 1)):
            with self.assertRaises(Failed) as caught:
                rows(payload)
            self.assertEqual(caught.exception.code, 400)


class Address(Service):
    def setUp(self):
        super().setUp()
        self.start()
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.song = dict(self.app.store._rows("SELECT id, artist, title FROM songs WHERE title IS NOT NULL LIMIT 1")[0])

    def token(self, user):
        return self.call("/api/listens/tokens", "POST", {"user": user})["token"]

    def lb(self, call, token=None, body=None, method=None):
        request = urllib.request.Request(self.base + LB + call, method=method or ("POST" if body is not None else "GET"),
                                         data=json.dumps(body).encode() if body is not None else None)
        request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("Authorization", f"Token {token}")
        try:
            with urllib.request.urlopen(request, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def listens(self, user):
        return [dict(r) for r in self.app.store._rows(
            "SELECT at, artist, title, song_id, source, client FROM listens WHERE user=? ORDER BY at", (user,))]

    def test_a_token_is_checked(self):
        token = self.token("max")
        self.assertEqual(len(token), 40)
        self.assertEqual(self.lb("validate-token", token), (200, {"code": 200, "message": "Token valid.", "valid": True,
                                                                  "user_name": "max"}))
        self.assertEqual(self.lb("validate-token", "0" * 40)[1]["valid"], False)
        self.assertEqual(self.lb("validate-token")[1]["valid"], False)
        self.assertNotIn(token, json.dumps(self.app.store.setting("listenbrainz_tokens")))  # only its hash is kept

    def test_listens_are_kept_linked_or_not(self):
        token = self.token("max")
        at = int(time.time()) - 3600
        status, answer = self.lb("submit-listens", token, {"listen_type": "single", "payload": [
            listen(self.song["artist"], self.song["title"], at, ms=200000, player="Pano Scrobbler")]})
        self.assertEqual((status, answer), (200, {"status": "ok"}))
        self.lb("submit-listens", token, {"listen_type": "import", "payload": [
            listen("Someone Not Here", "A Spotify Song", at + 600), listen("Someone Not Here", "Another One", at + 900)]})
        kept = self.listens("max")
        self.assertEqual([(r["title"], r["source"]) for r in kept],
                         [(self.song["title"], "scrobbler"), ("A Spotify Song", "scrobbler"), ("Another One", "scrobbler")])
        self.assertEqual(kept[0]["song_id"], self.song["id"])  # in the library: linked, so the mixes learn from it
        self.assertIsNone(kept[1]["song_id"])  # not in the library: counted in Listening only
        self.assertEqual(kept[0]["client"], "Pano Scrobbler")
        self.assertEqual(self.app.listens.users()[0]["sources"], {"scrobbler": 3})
        token_row = self.call("/api/listens/tokens")["tokens"][0]
        self.assertTrue(token_row["used"])

    def test_whats_playing_shows_with_its_song(self):
        token = self.token("max")
        self.assertEqual(self.lb("submit-listens", token, {"listen_type": "playing_now", "payload": [
            {"track_metadata": {"artist_name": self.song["artist"], "track_name": self.song["title"]}}]})[0], 200)
        shown = self.app.listens.all_playing()
        self.assertEqual([(p["user"], p["title"], p["song"]) for p in shown], [("max", self.song["title"], self.song["id"])])
        self.assertEqual(self.lb("submit-listens", token, {"listen_type": "playing_now", "payload": [
            {"track_metadata": {"artist_name": "Not", "track_name": "Here"}}]})[0], 200)
        self.assertEqual([(p["title"], p["song"]) for p in self.app.listens.all_playing()], [("Here", None)])

    def test_a_token_check_with_a_body_leaves_the_connection_good(self):
        """Navidrome sends ``{}`` with its GET, then its first listen on the same connection."""
        import http.client

        token = self.token("max")
        host, port = self.base[len("http://"):].split(":")
        c = http.client.HTTPConnection(host, int(port), timeout=5)
        auth = {"Authorization": f"Token {token}", "Content-Type": "application/json"}
        for call, body, status in (("validate-token", "{}", 200), ("nothing-here", "{}", 404), ("validate-token", "{}", 200)):
            c.request("GET", LB + call, body=body, headers=auth)
            r = c.getresponse()
            self.assertEqual((r.status, bool(json.loads(r.read()))), (status, True), call)
        sock = c.sock
        self.assertIsNotNone(sock)
        c.request("POST", LB + "submit-listens", headers=auth, body=json.dumps(
            {"listen_type": "single", "payload": [listen("A", "First", int(time.time()) - 600)]}))
        r = c.getresponse()
        self.assertEqual((r.status, json.loads(r.read())), (200, {"status": "ok"}))
        self.assertIs(c.sock, sock)  # the same connection all along
        c.close()
        self.assertEqual([r["title"] for r in self.listens("max")], ["First"])

    def test_playing_now_is_not_a_listen(self):
        token = self.token("max")
        status, answer = self.lb("submit-listens", token, {"listen_type": "playing_now", "payload": [
            {"track_metadata": {"artist_name": "A", "track_name": "B"}}]})
        self.assertEqual((status, answer), (200, {"status": "ok"}))
        self.assertEqual(self.listens("max"), [])

    def test_one_play_said_twice_is_kept_once(self):
        token = self.token("max")
        at = int(time.time()) - 3600
        # The Siansa app kept it, then a scrobbler on the phone sends the same play 20 seconds apart.
        self.app.listens.add("max", [{"at": at, "artist": self.song["artist"], "title": self.song["title"], "duration": 200}])
        one = listen(self.song["artist"], self.song["title"], at + 20, ms=200000)
        self.lb("submit-listens", token, {"listen_type": "single", "payload": [one]})
        self.lb("submit-listens", token, {"listen_type": "import", "payload": [one, one]})
        self.assertEqual(len(self.listens("max")), 1)
        # The same song played again later is a listen of its own.
        self.lb("submit-listens", token, {"listen_type": "single", "payload": [
            listen(self.song["artist"], self.song["title"], at + 1200, ms=200000)]})
        self.assertEqual(len(self.listens("max")), 2)

    def test_each_listeners_token_keeps_their_own_history(self):
        mine, theirs = self.token("max"), self.token("Kids")
        at = int(time.time()) - 3600
        self.lb("submit-listens", mine, {"listen_type": "single", "payload": [listen("A", "Mine", at)]})
        self.lb("submit-listens", theirs, {"listen_type": "single", "payload": [listen("A", "Theirs", at)]})
        self.assertEqual([r["title"] for r in self.listens("max")], ["Mine"])
        self.assertEqual([r["title"] for r in self.listens("Kids")], ["Theirs"])

    def test_a_removed_token_stops_working(self):
        token = self.token("max")
        made = self.call("/api/listens/tokens")["tokens"][0]
        self.assertEqual(self.call(f"/api/listens/tokens/{made['id']}", "DELETE")["tokens"], [])
        self.assertFalse(self.lb("validate-token", token)[1]["valid"])
        status, answer = self.lb("submit-listens", token, {"listen_type": "single", "payload": [listen("A", "B", 1700000000)]})
        self.assertEqual((status, answer["code"]), (401, 401))
        self.assertEqual(self.listens("max"), [])

    def test_broken_requests_are_told_why(self):
        token = self.token("max")
        cases = [({"listen_type": "single", "payload": []}, 400),
                 ({"listen_type": "single", "payload": [listen("A", "B", 1), listen("A", "C", 2)]}, 400),
                 ({"listen_type": "sometimes", "payload": [listen("A", "B", 1)]}, 400),
                 ({"listen_type": "single", "payload": [{"track_metadata": {"artist_name": "A", "track_name": "B"}}]}, 400),
                 ({"listen_type": "import", "payload": [listen("A", "B", 1)] * (MOST_LISTENS + 1)}, 400)]
        for body, code in cases:
            status, answer = self.lb("submit-listens", token, body)
            self.assertEqual((status, answer["code"]), (code, code), body)
            self.assertTrue(answer["error"])
        self.assertEqual(self.lb("submit-listens", None, {"listen_type": "single", "payload": [listen("A", "B", 1)]})[0], 401)
        self.assertEqual(self.lb("user/max/listens", token)[0], 404)
        self.assertEqual(self.listens("max"), [])

    def test_tokens_made_and_used_at_once_are_all_kept(self):
        import threading

        first = self.token("max")
        made, errors = [], []

        def use():
            for n in range(15):
                self.lb("submit-listens", first, {"listen_type": "playing_now", "payload": [
                    {"track_metadata": {"artist_name": "A", "track_name": str(n)}}]})

        def make():
            for _ in range(15):
                try:
                    made.append(self.app.listenbrainz.make("Kids")["token"])
                except Exception as e:  # noqa: BLE001
                    errors.append(e)

        threads = [threading.Thread(target=use), threading.Thread(target=make), threading.Thread(target=use)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(self.call("/api/listens/tokens")["tokens"]), 16)
        self.assertTrue(all(self.lb("validate-token", t)[1]["valid"] for t in made[:3]))
        # Removed while in use: it stays gone.
        gone = next(t["id"] for t in self.call("/api/listens/tokens")["tokens"] if t["user"] == "max")
        self.call(f"/api/listens/tokens/{gone}", "DELETE")
        self.assertEqual(self.lb("submit-listens", first, {"listen_type": "playing_now", "payload": [
            {"track_metadata": {"artist_name": "A", "track_name": "B"}}]})[0], 401)
        self.assertFalse(self.lb("validate-token", first)[1]["valid"])

    def test_wrong_tokens_from_one_place_must_wait_but_good_ones_still_get_in(self):
        good = self.token("max")
        for _ in range(10):
            self.lb("submit-listens", "f" * 40, {"listen_type": "single", "payload": [listen("A", "B", 1)]})
        self.assertEqual(self.lb("validate-token", "e" * 40)[0], 429)
        self.assertEqual(self.lb("validate-token", good)[1]["valid"], True)  # the same address, a good token
        at = int(time.time()) - 600
        self.assertEqual(self.lb("submit-listens", good, {"listen_type": "single", "payload": [listen("A", "Good", at)]})[0], 200)

    def test_a_length_that_isnt_one_is_turned_away(self):
        import http.client

        token = self.token("max")
        host, port = self.base[len("http://"):].split(":")
        for length in ("-1", "lots"):
            c = http.client.HTTPConnection(host, int(port), timeout=5)
            c.putrequest("POST", LB + "submit-listens")
            c.putheader("Authorization", f"Token {token}")
            c.putheader("Content-Length", length)
            c.endheaders()
            r = c.getresponse()
            self.assertEqual((r.status, json.loads(r.read())["code"]), (400, 400), length)
            self.assertEqual(r.getheader("Connection"), "close", length)  # its unread body can't be the next request
            c.close()

    def test_one_play_sent_twice_at_once_is_kept_once(self):
        import threading

        token = self.token("max")
        at = int(time.time()) - 3600
        body = {"listen_type": "single", "payload": [listen(self.song["artist"], self.song["title"], at, ms=200000)]}
        threads = [threading.Thread(target=self.lb, args=("submit-listens", token, body)) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.listens("max")), 1)

    def test_joining_listeners_moves_their_tokens(self):
        token = self.token("max from a file")
        self.call("/api/listens/rename", "POST", {"from": "max from a file", "to": "max"})
        self.assertEqual(self.lb("validate-token", token)[1]["user_name"], "max")

    def test_an_apps_key_cant_join_listeners(self):
        token = self.token("old")
        self.app.set_password("the-pages-password")
        key = self.app.devices.add("Phone", "app")[1]
        onward = self.app.listens.onward
        onward._save({"old": {"name": "elsewhere", "since": 1}})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("/api/listens/rename", "POST", {"from": "old", "to": "max"}, password="", headers={"Authorization": "Bearer " + key})
        self.assertEqual(caught.exception.code, 403)
        self.assertEqual(self.lb("validate-token", token)[1]["user_name"], "old")
        self.assertEqual(list(onward.relays()), ["old"])
        self.call("/api/listens/rename", "POST", {"from": "old", "to": "max"}, password="the-pages-password")
        self.assertEqual(self.lb("validate-token", token)[1]["user_name"], "max")
        self.assertEqual(list(onward.relays()), ["max"])

    def test_the_tokens_are_the_pages_to_hand_out(self):
        self.app.set_password("the-pages-password")
        for method, path, body in (("GET", "/api/listens/tokens", None), ("POST", "/api/listens/tokens", {"user": "max"})):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call(path, method, body, password="")
            self.assertEqual(caught.exception.code, 401, path)
        self.assertEqual(self.call("/api/listens/tokens", password="the-pages-password")["tokens"], [])


if __name__ == "__main__":
    unittest.main()
