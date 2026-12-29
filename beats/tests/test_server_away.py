"""1.8.3: a music server that's away (a restart, the network down) doesn't fail its songs: they wait, and carry on by
themselves once it answers. A song the server answers for but can't give still fails, and so does the rest as before."""

import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from beats.store import Store  # noqa: E402
from beats.subsonic import ServerAway, ServerError  # noqa: E402
from beats.vocals import Vocals  # noqa: E402
from beats.worker import Worker  # noqa: E402
from test_service import Service  # noqa: E402


class Client:
    """A music server that can be switched off, and that can't give the songs in ``bad``."""

    def __init__(self, on=True, bad=()):
        self.on, self.bad, self.asked, self.pinged = on, bad, [], 0

    def ping(self):
        self.pinged += 1
        if not self.on:
            raise ServerError("ping: connection refused")

    def download(self, item_id, path):
        self.asked.append(item_id)
        if not self.on:
            raise ServerError("stream: connection refused")
        if item_id in self.bad:
            raise ServerError("stream: HTTP 404")
        with open(path, "wb") as out:
            return out.write(b"sound")


class Servers:
    default_id = "main"

    def __init__(self, **clients):
        self.clients = clients

    def client(self, server=None):
        return self.clients[server or "main"]

    def all(self):
        return [self.get(s) for s in self.clients]

    def get(self, server):
        return {"id": server, "name": server.title(), "kind": "navidrome"} if server in self.clients else None

    def several(self):
        return len(self.clients) > 1


class AwayTest(unittest.TestCase):
    def worker(self, songs, **clients):
        """A worker over ``songs`` (``{song: [its servers]}``), queued in turn."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = Store(os.path.join(folder.name, "beats.db"))
        self.addCleanup(store.close)
        with store._write():
            for n, (song, servers) in enumerate(songs.items()):
                store.db.execute("INSERT INTO songs (id, title, artist) VALUES (?, ?, 'A')", (song, song))
                store.db.execute("INSERT INTO jobs (song_id, state, queued_at) VALUES (?, 'queued', ?)", (song, n))
                for server in servers:
                    store.db.execute("INSERT INTO links VALUES (?, ?, ?, '1')", (server, song, song))
        return Worker(store, Servers(**clients), lambda samples: ([], []), lambda path: [0.0] * 22_050, folder.name, "m",
                      measure=lambda samples: None, sound=lambda path, samples, rate: {"ref_lufs": -9.0})

    def states(self, w):
        return {r["song_id"]: r["state"] for r in w.store._rows("SELECT song_id, state FROM jobs")}

    def test_songs_wait_while_their_server_is_away_and_go_on_after(self):
        main = Client(on=False)
        w = self.worker({"a": ["main"], "b": ["main"]}, main=main)
        self.assertEqual(w.store.claim_next(w.away()), "a")
        self.assertIsNone(w.prepare("a"))
        self.assertEqual(self.states(w), {"a": "queued", "b": "queued"})
        self.assertIsNone(w.preparing)
        self.assertEqual(w.away(), ["main"])
        self.assertIsNone(w.store.claim_next(w.away()), "it's left alone for a while")
        self.assertFalse(w.queue_waits())
        said = [e["message"] for e in w.store.events(limit=10)]
        self.assertEqual(len([m for m in said if "Main doesn't answer" in m]), 1, said)
        w._away["main"] = 0  # the while is over, and it's back
        main.on = True
        self.assertEqual(w.store.claim_next(w.away()), "a")
        self.assertIsNotNone(w.prepare("a"))
        self.assertIn("Main answers again: carrying on", [e["message"] for e in w.store.events(limit=10)])
        self.assertEqual([f for f in os.listdir(w.data_dir) if f.startswith("song-")], [])

    def test_a_song_the_server_cant_give_still_fails(self):
        w = self.worker({"a": ["main"]}, main=Client(bad=("a",)))
        self.assertIsNone(w.prepare(w.store.claim_next()))
        self.assertEqual(self.states(w), {"a": "failed"})
        self.assertEqual(w.away(), [])

    def test_another_servers_songs_go_on_meanwhile(self):
        w = self.worker({"a": ["main"], "b": ["main", "other"], "c": ["other"], "unlinked": []},
                        main=Client(on=False), other=Client())
        self.assertIsNone(w.prepare(w.store.claim_next()))
        self.assertEqual([w.store.claim_next(w.away()) for _ in range(3)], ["b", "c", None])
        self.assertIsNotNone(w.prepare("b"), "the other server has it")
        for song in "abc":
            w.store.set_state(song, "done")
        self.assertEqual(sorted(w.store.songs_without_style(limit=2, away=w.away())), ["b", "c"], "however many wait before them")
        self.assertEqual({song for song, _ in w._lacking(2)}, {"c"}, "b was measured on the way")
        for ask in (w.store.without_sound, lambda **more: w.store.without_maps(1, **more)):
            self.assertEqual(sorted(ask(away=["main"])), ["b", "c"])
            self.assertEqual(sorted(ask(away=["other"])), ["a", "b"])
        w._away["main"] = 0
        self.assertEqual({song for song, _ in w._lacking()}, {"a", "c"})

    def test_a_song_not_had_leaves_a_later_ones_time_alone(self):
        w = self.worker({"a": ["main"]}, main=Client())

        def away(song_id, path):
            if later:
                w.last_work = later  # another song was finished meanwhile
            raise ServerAway("main")
        w.download = away
        for work in (w.prepare, lambda song: w._catch_up(song, {"sound"})):
            for later in (None, 7):
                w.last_work = 5
                work("a")
                self.assertEqual(w.last_work, later or 5)

    def test_the_rest_of_a_songs_analysis_isnt_marked_as_failed(self):
        w = self.worker({"a": ["main"]}, main=Client(on=False))
        w.store.set_state("a", "done")
        w._catch_up("a", {"loudness", "map", "sound"})
        self.assertIsNone(w.store.measure("a"))
        self.assertEqual(w._lacking(), [], "not asked for until the server is back")
        got = w._fetch_for_style("a")
        self.assertIsInstance(got["error"], ServerAway)
        w.last_work = 5
        w._style_pass([got])
        self.assertEqual(w.last_work, 5, "the models may still be let go")
        w._away["main"] = 0
        self.assertIn(("a", {"loudness"}), w._lacking())
        self.assertEqual(w.store.songs_without_style(limit=5), ["a"])
        self.assertEqual([f for f in os.listdir(w.data_dir) if not f.startswith("beats.db")], [])

    def test_vocals_wait_too(self):
        w = self.worker({"a": ["main"]}, main=Client(on=False))
        w.store.set_state("a", "done")
        finder = Vocals(w.store, type("S", (), {"available": True, "model": None})(), w.download,
                        lambda song: ([0.0, 2.0], 0.0, 30.0, 30.0), lambda ids: {}, lambda: False, w.data_dir,
                        voice_known=lambda: False)
        finder.last_work = 5
        self.assertEqual(finder.one("a"), "away")
        self.assertEqual(finder.last_work, 5, "the model may still be let go")
        self.assertEqual(sum(w.store.vocal_counts(1).values()), w.store.vocal_counts(1)["waiting"])

    def test_only_vocals_ends_when_the_rest_is_out_of_reach(self):
        w = self.worker({"a": ["main"]}, main=Client(on=False))
        w.store.set_state("a", "done")
        finder = Vocals(w.store, type("S", (), {"available": True, "model": None})(), w.download,
                        lambda song: ([0.0, 2.0], 0.0, 30.0, 30.0), lambda ids: {}, lambda: False, w.data_dir,
                        voice_known=lambda: False)
        finder.set_on(True)
        ended = []
        finder.alone, finder.done_alone = True, lambda: ended.append(1)
        for _ in range(4):  # a short restart doesn't end it
            finder.turn(), finder.turn()
        self.assertTrue(finder.alone)
        finder._away_since -= 300
        finder.turn(), finder.turn()
        self.assertEqual((finder.alone, ended), (False, [1]))
        self.assertEqual(w.store.without_vocals(1, limit=5), ["a"], "still to be found")

    def test_a_server_back_just_after_a_download_failed_gets_it_asked_again(self):
        main = Client()
        w = self.worker({"a": ["main"]}, main=main)
        given = main.download

        def refused_once(item_id, path):
            main.download = given
            raise ServerError("stream: connection refused")
        main.download = refused_once
        self.assertIsNotNone(w.prepare(w.store.claim_next()))

    def test_a_file_cut_off_isnt_taken_for_the_song(self):
        import io

        from beats.subsonic import save

        answer = io.BytesIO(b"x" * 500)
        answer.headers = {"Content-Length": "1000"}
        with self.assertRaisesRegex(ServerError, "cut off after 500"):
            save(answer, io.BytesIO())

    def test_the_song_a_loop_broke_off_on_goes_back_in_the_queue(self):
        w = self.worker({"a": ["main"]}, main=Client())
        w.TROUBLE_SECONDS = 0.01
        prepare, tried, showing = w.prepare, [], []

        def breaks_once(song_id):
            tried.append(song_id)
            showing.append(w.preparing)
            w.preparing = {"id": song_id}
            if len(tried) == 1:
                raise OSError("database is locked")
            w._stop.set()
            return prepare(song_id)
        w.prepare = breaks_once
        thread = threading.Thread(target=w._keep_going, args=(w._prepare_loop,), daemon=True)
        thread.start()
        thread.join(5)
        self.assertEqual((tried, showing), (["a", "a"], [None, None]))

    def test_songs_fetched_for_their_style_are_let_go_when_it_breaks_off(self):
        w = self.worker({s: ["main"] for s in "abcdef"}, main=Client())
        for s in "abcdef":
            w.store.set_state(s, "done")

        def full(group):
            for got in group:
                w._drop_fetched(got)
            raise OSError("No space left on device")
        w._style_pass = full
        with self.assertRaises(OSError):
            w._style_round(list("abcdef"))
        self.assertEqual([f for f in os.listdir(w.data_dir) if f.startswith("style-")], [])

    def test_a_loop_that_breaks_off_goes_on(self):
        w = self.worker({}, main=Client())
        w.TROUBLE_SECONDS = 0.01
        turns = []

        def loop():
            turns.append(1)
            if len(turns) < 3:
                raise OSError("No space left on device")
            w._stop.set()
        thread = threading.Thread(target=w._keep_going, args=(loop,))
        with self.assertLogs("siansa_beats", "ERROR") as logged:
            thread.start()
            thread.join(5)
        self.assertEqual((len(turns), len(logged.records)), (3, 2))


class ServiceAwayTest(Service):
    def test_a_whole_library_survives_a_restart_of_its_server(self):
        self.start()
        self.app.worker.AWAY_SECONDS = 0.3
        self.call("/api/pause", "POST")
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        servers, client = self.app.servers, self.app.servers.client
        off = Client(on=False)
        servers.client = lambda server=None: off
        self.call("/api/resume", "POST")
        end = time.time() + 5
        while off.pinged < 2 and time.time() < end:
            time.sleep(0.05)
        counts = self.app.store.counts()
        self.assertEqual(counts.get("failed", 0), 0)
        servers.client = client
        counts = self.wait_done()
        self.assertEqual((counts["done"], counts["failed"]), (3, 1))  # as without the restart: "bad" can't be decoded

    def test_a_posted_call_too_big_is_refused_unread(self):
        import http.client
        import socket

        self.start(password="s3cret")
        host = self.base.removeprefix("http://")
        for path, length in (("/rest/ping", str(1 << 40)), ("/rest/ping", "-1"), ("/api/v1/mixes/pick", str(2 << 20)),
                             ("/api/tv/claimed", str(2 << 20)), ("/api/signin", str(2 << 20))):
            connection = http.client.HTTPConnection(host, timeout=5)
            connection.putrequest("POST", path)
            connection.putheader("Content-Length", length)
            if path.startswith("/api/v1/"):
                connection.putheader("Authorization", "Bearer s3cret")
            connection.endheaders()
            self.assertEqual(connection.getresponse().status, 413, path)
            connection.close()
        name, port = host.split(":")
        with socket.create_connection((name, int(port)), timeout=5) as raw:  # what follows isn't read as another request
            raw.sendall(b"POST /api/pause HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer s3cret\r\nContent-Length: -5\r\n\r\nGET /api/status HTTP/1.1\r\nHost: x\r\n\r\n")
            said = b""
            try:
                while more := raw.recv(65536):
                    said += more
            except ConnectionResetError:  # closed with bytes left unread
                pass
        self.assertEqual(said.count(b"HTTP/1.1 "), 1)


if __name__ == "__main__":
    unittest.main()
