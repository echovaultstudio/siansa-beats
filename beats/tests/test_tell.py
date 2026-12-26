"""Help improve Siansa Beats (beats/tell.py): off until it's switched on, and then what went wrong or slow is sent without
anything that says whose it is."""

import ast
import glob
import http.server
import io
import json
import logging
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from beats import __version__, tell  # noqa: E402
from beats.requests import SLOW_TIMES, Requests  # noqa: E402
from beats.store import Store  # noqa: E402
from test_service import Service  # noqa: E402

# What must never be in anything sent.
PRIVATE = ("Midnight Song", "Ana Artist", "max", "music.example.org", "192.168.1.20", "s3cret", "/mnt/music", "abc123id")


class Tracker(http.server.ThreadingHTTPServer):
    """Takes events as GlitchTip does."""

    def __init__(self, status=200):
        self.got, self.asked, self.status = [], [], status
        outer = self

        class Taker(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                outer.asked.append(self.path)
                outer.got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(outer.status)
                self.end_headers()

            def log_message(self, *args):
                pass

        super().__init__(("127.0.0.1", 0), Taker)
        self.dsn = f"http://akey@127.0.0.1:{self.server_address[1]}/7"
        threading.Thread(target=self.serve_forever, daemon=True).start()


def broken(error, cause=None):
    try:
        if cause is None:
            raise error
        try:
            raise cause
        except Exception as e:
            raise error from e
    except Exception as e:
        return e


class WordsTest(unittest.TestCase):
    def test_words_python_wrote_are_told(self):
        for error, said in ((ZeroDivisionError("division by zero"), "division by zero"),
                            (AttributeError("'NoneType' object has no attribute 'bpm'"), "'NoneType' object has no attribute 'bpm'"),
                            (sqlite3.OperationalError("database is locked"), "database is locked"),
                            (OSError(28, "No space left on device", "/mnt/music/Ana Artist/x.flac"), "ENOSPC"),
                            (urllib.error.HTTPError("http://music.example.org/", 500, "max", {}, None), "HTTP 500")):
            self.assertEqual(tell.words(error), said)

    def test_any_other_errors_words_stay_here(self):
        for error in (ValueError("Midnight Song"), KeyError("abc123id"), RuntimeError("ffmpeg couldn't read /mnt/music/a.flac"),
                      urllib.error.URLError("music.example.org"), Exception("max"), OSError("music.example.org")):
            self.assertEqual(tell.words(error), "", error)

    def test_addresses_files_and_quoted_text_are_taken_out(self):
        said = tell.clean('cannot open https://max:s3cret@music.example.org/x at 192.168.1.20:4533 for /mnt/music/Ana Artist '
                          'near "Midnight Song"\nmax')
        for private in PRIVATE:
            self.assertNotIn(private, said)
        self.assertIn("[file]", said)
        for path in ("/mnt/music/Ana Artist/x.flac", "/Ana Artist/x.flac", "C:\\Music\\Ana Artist\\x.flac"):
            self.assertEqual(tell.clean(f"cannot open {path} here"), "cannot open [file]")
        self.assertEqual(tell.clean("unsupported operand type(s) for /: 'int' and 'str'"),
                         "unsupported operand type(s) for /: 'int' and 'str'")
        self.assertLessEqual(len(tell.clean("x" * 5000)), tell.MOST_WORDS)


class EventTest(unittest.TestCase):
    def test_an_error_says_what_broke_and_where(self):
        e = broken(ValueError("Midnight Song"), ZeroDivisionError("division by zero"))
        sent = tell.event(e, "The mixes for %s weren't made ahead", "anid", {"device": "cpu"})
        self.assertEqual([(v["type"], v["value"]) for v in sent["exception"]["values"]],
                         [("ZeroDivisionError", "division by zero"), ("ValueError", "")])
        self.assertEqual((sent["release"], sent["user"], sent["tags"]), (f"siansa-beats@{__version__}", {"id": "anid"}, {"device": "cpu"}))
        self.assertEqual(sent["fingerprint"][0], "ZeroDivisionError")
        self.assertNotIn("Midnight", json.dumps(sent))

    def test_frames_name_our_code_and_not_where_its_installed(self):
        try:
            tell.address(None).nothing()
        except Exception as e:
            sent = tell.event(e)
        ours = [f for v in sent["exception"]["values"] for f in v["stacktrace"]["frames"] if f["in_app"]]
        self.assertEqual({f["filename"] for f in ours}, {"beats/tell.py"})
        self.assertEqual(sent["transaction"], "beats.tell.address")
        self.assertNotIn(os.path.dirname(HERE), json.dumps(sent))

    def test_causes_that_go_round_end(self):
        a, b = ValueError("a"), ValueError("b")
        a.__cause__, b.__cause__ = b, a
        self.assertEqual(len(tell.event(a)["exception"]["values"]), 2)

    def test_the_address_from_a_dsn(self):
        self.assertEqual(tell.address("https://key@errors.example.org/2"), "https://errors.example.org/api/2/store/?sentry_key=key")


class PathTest(unittest.TestCase):
    def test_ids_and_names_are_taken_out(self):
        for path, said in (("/api/v1/mixes", "/api/v1/mixes"), ("/api/songs/abc123id/marks", "/api/songs/*/marks"),
                           ("/api/art/cover/0f3a9c", "/api/art/cover/*"), ("/rest/getAlbumList2.view", "/rest/*"),
                           ("/rest/getSong.view", "/rest/getSong.view"), ("/server/max/rest/getSong", "/server/*/rest/getSong"),
                           ("/api/v1/similar/7hQpZrTnWvXbKdLmYcJfGs", "/api/v1/similar/*"), ("/api/songs/Midnight Song", "/api/songs/*")):
            self.assertEqual(tell.path_said(path), said)


class BlendTest(unittest.TestCase):
    def test_only_numbers_and_plain_labels(self):
        label, numbers = tell.blend("bass swap, bar on bar", {
            "overlap_ms": 15000, "from_bpm": 128.0, "why": "Midnight Song into another", "at_ms": 1234, "eq_style": "glide",
            "to_bpm": "Ana Artist", "bars": True, "extra": "max"}, [{"bpm": 127.9, "song_id": "abc123id", "ends": {}}, None])
        self.assertEqual(label, "bass swap, bar on bar")
        self.assertEqual(numbers, {"overlap_ms": 15000, "from_bpm": 128.0, "eq_style": "glide", "from": {"bpm": 127.9}, "to": {}})
        for odd in ("Midnight Song", "x" * 200, "http://music.example.org", None, 7):
            self.assertEqual(tell.blend(odd, None, [None, None])[0], "other")


class TellerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(os.path.join(self.tmp.name, "beats.db"))
        self.addCleanup(self.store.close)
        self.tracker = Tracker()
        self.addCleanup(self.tracker.server_close)
        self.addCleanup(self.tracker.shutdown)
        self.teller = tell.Teller(self.store, self.tracker.dsn)
        self.log = logging.Logger("a test")
        self.log.addHandler(self.teller)

    def told(self):
        self.teller.wait()
        return self.tracker.got

    def test_off_until_switched_on(self):
        self.log.error("It broke", exc_info=broken(ValueError("x")))
        self.teller.blend("fade", {}, lambda: self.fail("asked while it's off"))
        self.teller.slow("GET", "/api/v1/mixes", 3, 1, 2)
        self.teller.trouble("Something")
        self.assertEqual(self.told(), [])
        self.assertFalse(self.teller.on)
        self.assertIsNone(self.store.setting(tell.SETTING))

    def test_an_error_is_told_once_without_what_was_put_in_the_line(self):
        self.teller.switch(True)
        for _ in range(3):
            self.log.error("The mixes for %s weren't made ahead", "max", exc_info=broken(ValueError("Midnight Song")))
        self.log.error("A server didn't answer: %s", "music.example.org")  # no traceback: nothing broke here
        got = self.told()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["extra"], {"log": "The mixes for %s weren't made ahead"})
        self.assertEqual(self.tracker.asked, ["/api/7/store/?sentry_key=akey"])
        for private in PRIVATE:
            self.assertNotIn(private, json.dumps(got))

    def test_the_rest_is_told_with_its_tags(self):
        self.teller.switch(True)
        self.teller.tags = {"device": "cuda", "servers": "emby"}
        for _ in range(2):
            self.teller.blend("fade", {"overlap_ms": 9000}, lambda: [None, None])
            self.teller.slow("GET", "/api/songs/abc123id", 3, 1.23, 4.56)
            self.teller.trouble("Something", songs=1)
        got = self.told()
        self.assertEqual(sorted(e["message"] for e in got),
                         ["Bad blend: fade", "Bad blend: fade", "Slow: GET /api/songs/*", "Something"])  # each blend is told
        self.assertTrue(all(e["tags"]["servers"] == "emby" and e["level"] == "warning" for e in got))
        self.assertEqual([e["extra"] for e in got if e["message"].startswith("Slow")], [{"times": 3, "fastest_s": 1.2, "slowest_s": 4.6}])

    def test_so_many_a_day_and_the_next_day_again(self):
        self.teller.switch(True)
        for n in range(tell.MOST_A_DAY["trouble"] + 3):
            self.teller.trouble(f"Trouble {n}")
        self.teller.slow("GET", "/api/v1/mixes", 3, 1, 2)  # another kind has its own count
        self.assertEqual(len(self.told()), tell.MOST_A_DAY["trouble"] + 1)
        self.teller._told = {k: at - tell.A_DAY - 1 for k, at in self.teller._told.items()}
        self.teller.trouble("Trouble 0")
        self.assertEqual(len(self.told()), tell.MOST_A_DAY["trouble"] + 2)

    def test_off_forgets_the_id_and_on_again_makes_another(self):
        self.teller.switch(True)
        first = self.teller.sender
        self.assertEqual(tell.Teller(self.store).sender, first)  # kept across restarts
        self.teller.switch(False)
        self.assertIsNone(self.store.setting(tell.SETTING))
        self.teller.switch(True)
        self.assertNotIn(self.teller.sender, ("", first))

    def test_a_tracker_that_cant_be_reached_breaks_nothing(self):
        self.tracker.status = 503
        self.teller.switch(True)
        self.teller.trouble("One")
        self.told()
        self.tracker.status = 200
        self.teller.trouble("Two")
        self.assertEqual([e["message"] for e in self.told()], ["One", "Two"])
        self.teller._tell("trouble", lambda sender: 1 / 0)  # nor does making it

    def test_a_path_that_keeps_being_slow_is_told(self):
        self.teller.switch(True)
        now = [1000.0]
        requests = Requests(now=lambda: now[0], started=0, on_slow=self.teller.slow)
        for _ in range(SLOW_TIMES):
            now[0] += 5
            requests.seen("GET", "/api/v1/mixes?user=max", 200, 2.5)
        got = self.told()
        self.assertEqual([e["message"] for e in got], ["Slow: GET /api/v1/mixes"])
        self.assertNotIn("max", json.dumps(got))

    def test_the_test_from_docker(self):
        env, out = {"DATA_DIR": self.tmp.name}, io.StringIO()
        self.assertEqual(tell.main(env, out, self.tracker.dsn), 1)
        self.assertIn("is off", out.getvalue())
        self.teller.switch(True)
        self.assertEqual(tell.main(env, out, self.tracker.dsn), 0)
        self.assertEqual(self.tracker.got[0]["exception"]["values"][0]["value"], "A test from python -m beats.tell")
        self.tracker.status = 500
        self.assertEqual(tell.main(env, out, self.tracker.dsn), 1)
        self.assertEqual(tell.main({"DATA_DIR": os.path.join(self.tmp.name, "none")}, out), 1)


class LinesTest(unittest.TestCase):
    def test_a_line_with_a_traceback_is_written_in_the_code(self):
        """The line goes along as the code has it: one made of data (an f-string, a sum) would tell what's in it."""
        for path in glob.glob(os.path.join(HERE, "..", "beats", "*.py")):
            with open(path) as f:
                tree = ast.parse(f.read())
            for call in ast.walk(tree):
                if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.args):
                    continue
                of_log = isinstance(call.func.value, ast.Name) and call.func.value.id in ("_log", "_activity", "logger")
                traced = call.func.attr == "exception" or any(k.arg == "exc_info" for k in call.keywords)
                if of_log and traced:
                    self.assertIsInstance(call.args[0], ast.Constant, f"{os.path.basename(path)}:{call.lineno}")


class ServiceTellTest(Service):
    def test_the_switch_and_a_bad_blend(self):
        self.start()
        tracker = Tracker()
        self.addCleanup(tracker.server_close)
        self.addCleanup(tracker.shutdown)
        self.app.tell.url = tell.address(tracker.dsn)
        self.assertFalse(self.call("/api/status")["help_improve"])
        with self.assertRaises(urllib.error.HTTPError) as no:
            self.call("/api/improve", "POST", {"on": "yes"})
        no.exception.close()
        self.assertEqual(self.call("/api/improve", "POST", {"on": True}), {"on": True})
        self.assertTrue(self.call("/api/status")["help_improve"])
        self.call("/api/v1/bad-blends", "POST", {"from_id": "t140", "to_id": "t122", "technique": "bar on bar", "details": {"bars": 8}})
        self.app.model_loaded("No GPU here")
        self.app.tell.wait()
        self.assertEqual([e["message"] for e in tracker.got], ["Bad blend: bar on bar", "The model isn't on the GPU it was asked to run on"])
        self.assertEqual(tracker.got[0]["tags"]["servers"], "navidrome")
        self.assertNotIn("t140", json.dumps(tracker.got))
        self.assertEqual(self.call("/api/improve", "POST", {"on": False}), {"on": False})


if __name__ == "__main__":
    unittest.main()
