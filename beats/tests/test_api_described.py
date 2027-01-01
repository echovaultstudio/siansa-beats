"""The app's API is described (beats/openapi.json): every path the service has, every call the table in docs/api.md names, and
the answers no other test asks for. What each answer holds is checked by api_check.py, which every test file runs under."""

import io
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from api_check import MORE, PREFIX, Description, Kept, watch  # noqa: E402
from beats import ai as A  # noqa: E402
from beats import api_v1  # noqa: E402
from test_service import Service  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICE = os.path.join(HERE, "..", "beats")
OLDER = "/api/v1/audiomuse/"  # the older names of the paths under /api/v1/sound/


def source():
    texts = []
    for name in sorted(os.listdir(SERVICE)):
        if name.endswith(".py"):
            with open(os.path.join(SERVICE, name), encoding="utf-8") as f:
                texts.append(f.read())
    return "\n".join(texts)


class EveryPathIsDescribed(unittest.TestCase):
    def setUp(self):
        self.described = set(Description().spec["paths"])

    def test_every_path_of_the_service(self):
        # As the service compares them: path == "/api/v1/listens", path in ("/api/v1/genre", …).
        asked = set(re.findall(r'"(/api/v1/[a-z0-9/._-]*[a-z0-9])"', source()))
        asked -= {api_v1.SOUND, api_v1.AUDIOMUSE}  # what the paths below start with
        asked |= {api_v1.SOUND + new for new in api_v1.SOUND_PATHS} | {api_v1.AUDIOMUSE + old for old in api_v1.SOUND_PATHS.values()}
        self.assertGreater(len(asked), 40)
        self.assertEqual([], sorted(asked - self.described), "describe these in beats/openapi.json")
        gone = {p for p in self.described if p.startswith(PREFIX)} - asked
        self.assertEqual([], sorted(gone), "described, but the service doesn't have them")

    def test_every_described_path_is_in_the_docs(self):
        with open(os.path.join(HERE, "..", "..", "docs", "api.md"), encoding="utf-8") as f:
            table = f.read().split("## The app's API (v1)", 1)[1].split("\n## ", 1)[0]
        named = set(re.findall(r"(/api/[a-z0-9/._{}-]*[a-z0-9}])", table))
        wanted = {p for p in self.described if not p.startswith(OLDER)} - {"/api/health"}
        self.assertEqual([], sorted(wanted - named), "add these to docs/api.md's table of the app's API")


class TheCheckItself(unittest.TestCase):
    def setUp(self):
        self.about = Description({"paths": {
            "/api/v1/things": {"get": {
                "parameters": [{"name": "user", "in": "query"}],
                "responses": {"200": {"content": {"application/json": {"schema": {
                    "type": "object", "required": ["n"], "properties": {
                        "n": {"type": "integer"}, "kind": {"type": ["string", "null"], "enum": ["a", None]},
                        "all": {"allOf": [{"type": "object", "properties": {"x": {"type": "number"}}},
                                          {"type": "object", "properties": {"y": {"type": "number"}}}]}}}}}}}}},
            "/api/mixes/cover/{key}": {"get": {"responses": {"200": {}}}}}})

    def test_lists_queries_and_bodies_are_held_to_it_too(self):
        about = Description({"paths": {"/api/v1/many": {"post": {
            "parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer", "maximum": 9}},
                           {"name": "only", "in": "query", "schema": {"type": "boolean"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["all"], "properties": {"all": {"type": "array", "maxItems": 2}}}}}},
            "responses": {"200": {"content": {"application/json": {"schema": {"type": "object", "properties": {"n": {"type": "integer"}}}}}}}}}}})
        ask = lambda query, body: about.request("POST", "/api/v1/many" + query, body)  # noqa: E731
        at = "POST /api/v1/many "
        self.assertEqual([], ask("?limit=5&only=true", {"all": [1, 2]}))
        self.assertEqual([at + "?limit: str, described as integer"], ask("?limit=no-number", {"all": []}))
        self.assertEqual([at + "?limit: 10, described as any to 9"], ask("?limit=10", {"all": []}))
        self.assertEqual([at + "?only: str, described as boolean"], ask("?only=5", {"all": []}))
        self.assertEqual([at + "body.all: 3 items, described as 0 to 2"], ask("", {"all": [1, 2, 3]}))
        self.assertEqual([at + "body.all: missing"], ask("", {}))
        self.assertEqual([at + "body: missing"], ask("", None))
        about.spec["paths"]["/api/v1/many"]["post"]["requestBody"]["required"] = False
        self.assertEqual([], ask("", None))
        self.assertEqual([at + "body.all: missing"], ask("", {}))  # one that came is held to it, needed or not
        said = lambda body, kind="application/json": about.answer("POST", "/api/v1/many", 200, body, kind)  # noqa: E731
        self.assertEqual([at + "200 .n: str, described as integer"], said(b'{"n": "1"}'))
        self.assertEqual([at + "200 the answer: bool, described as object"], said("false"))
        self.assertEqual([at.strip() + " 200: image/jpeg, described as application/json"], said(b"\xff\xd8", "image/jpeg"))
        for body in ({"n": float("inf")}, b'{"n": -Infinity}'):
            self.assertEqual([at.strip() + " 200: a number in it can't be written as JSON"], said(body))
        for body in (b"", "not JSON"):
            self.assertEqual([at.strip() + " 200: its JSON can't be read"], said(body))

    def test_a_query_that_is_needed_and_how_long_a_text_may_be(self):
        about = Description({"paths": {"/api/v1/named": {"get": {
            "parameters": [{"name": "ids", "in": "query", "required": True, "schema": {"type": "string", "maxLength": 3}},
                           {"name": "limit", "in": "query", "schema": {"type": "integer"}}],
            "responses": {"200": {"content": {"image/jpeg": {}}}}}}}})
        ask, at = lambda query: about.request("GET", "/api/v1/named" + query), "GET /api/v1/named "  # noqa: E731
        self.assertEqual([at + "?ids: missing"], ask(""))
        self.assertEqual([], ask("?ids=abc"))
        self.assertEqual([at + "?ids: 4 characters, described as 3 at most"], ask("?ids=abcd"))
        self.assertEqual([], about.answer("GET", "/api/v1/named", 200, b"\xff\xd8", "image/jpeg"))

    def said(self, body, status=200):
        return self.about.answer("GET", "/api/v1/things?user=max", status, body)

    def test_an_answer_as_described(self):
        self.assertEqual([], self.said({"n": 1, "kind": None, "all": {"x": 1, "y": 0.5}}))

    def test_what_isnt_as_described(self):
        at = "GET /api/v1/things 200 "
        self.assertEqual([at + ".new: not described"], self.said({"n": 1, "new": 2}))
        self.assertEqual([at + ".n: missing"], self.said({}))
        self.assertEqual([at + ".n: str, described as integer"], self.said({"n": "1"}))
        self.assertEqual([at + ".kind: 'b' isn't one of those described"], self.said({"n": 1, "kind": "b"}))
        self.assertEqual([at + ".all.z: not described"], self.said({"n": 1, "all": {"z": 1}}))
        self.assertEqual(["GET /api/v1/things: answers 418, not described"], self.said({}, 418))

    def test_a_request(self):
        ask = self.about.request
        self.assertEqual([], ask("GET", "/api/v1/things?user=max", looked_for={"user", "server"}))
        self.assertEqual(["GET /api/v1/things ?size: not described"], ask("GET", "/api/v1/things?size=3"))
        self.assertEqual(["GET /api/v1/things ?size: not described"], ask("GET", "/api/v1/things", looked_for={"size"}))
        self.assertEqual(["POST /api/v1/things: not described"], ask("POST", "/api/v1/things"))
        self.assertEqual([], ask("GET", "/api/mixes/cover/now-1@main?"))
        self.assertTrue(MORE.fullmatch("/api/tv/claim"))


class BodiesAsTheyCame(unittest.TestCase):
    def test_what_isnt_an_object_is_said_though_the_service_reads_it_as_an_empty_one(self):
        ask = Description().request
        for sent, right in ((b"", True), (b"{}", True), (b"[]", False), (b"false", False), (b"null", False), (b"{broken", False)):
            file = Kept(io.BytesIO(sent))
            self.assertEqual(sent, file.read(len(sent)))
            self.assertEqual(right, not ask("POST", "/api/v1/mixes/again", file.said()), sent)


class AnswersNothingElseAsksFor(Service):
    def setUp(self):
        super().setUp()
        self.wrong = set()

    def start(self, *args, **kwargs):
        made = super().start(*args, **kwargs)
        # Also when this file is run by itself, without api_check.py around it.
        from beats.http_answers import Answers
        kept = {n: getattr(Answers, n) for n in ("_send", "_body", "_query")}
        self.addCleanup(lambda: [setattr(Answers, n, f) for n, f in kept.items()])
        watch(self.wrong, set())
        return made

    def tearDown(self):
        super().tearDown()
        self.assertEqual(set(), self.wrong)

    def test_a_name_looked_for_but_never_sent(self):
        self.start()
        found, about = set(), Description()
        call = about.spec["paths"]["/api/v1/similar/albums"]["get"]
        call["parameters"] = [p for p in call["parameters"] if p["name"] != "limit"]
        watch(found, set(), about)
        self.call("/api/v1/similar/albums?track_id=t140")
        self.assertEqual({"GET /api/v1/similar/albums ?limit: not described"}, found)

    def test_discover(self):
        self.start()
        album = {"id": 3, "title": "New", "released": "2026-12-01", "kind": "ep", "cover": "https://cdn/3.jpg", "link": "https://deezer/3"}
        kept = {"seeds": [{"name": "Ecsape", "weight": 1.5, "month": 3, "all": 9, "servers": ["main"]}],
                "artists": [{"id": 7, "name": "Other", "photo": None, "albums": 2, "fans": 10, "link": "https://deezer/7",
                             "because": ["Ecsape"], "servers": ["main"], "score": 0.5}],
                "releases": [{**album, "artist": "Ecsape", "servers": ["main"]}],
                "missing": [{"artist": "Ecsape", "deezer": 1, "have": 1, "total": 2, "servers": ["main"], "albums": [album]}]}
        discover = self.app.discover
        with mock.patch.object(discover, "kept", return_value=(discover.now(), kept)), mock.patch.object(discover, "start", return_value=False):
            answer = self.call("/api/v1/discover?user=max&tz=Europe/Helsinki")
        self.assertEqual(["Other"], [a["name"] for a in answer["artists"]])
        with mock.patch.object(discover.deezer, "preview", side_effect=[{"title": "T", "url": "https://cdn/t.mp3"}, None]):
            self.assertEqual("T", self.call("/api/v1/discover/preview?artist=7")["title"])
        self.assertEqual("Other", self.call("/api/v1/discover/hide", "POST", {"user": "max", "name": "Other"})["hidden"])

    def test_grid_reports(self):
        self.start()
        report = {"id": "t140", "partner": "t122", "end": "outro", "off_ms": 33.0, "kicks": 68, "beat_ms": 428.6}
        self.assertEqual([], self.call("/api/v1/grid-reports", "POST", {"reports": [report], "song_ids": ["t140", "t122"]})["fixed"])
        fixed = {"id": "t140", "end": "outro", "state": "redone", "shift_ms": None}
        with mock.patch("beats.gridfix.decide", return_value=fixed):
            answer = self.call("/api/v1/grid-reports", "POST", {"reports": [dict(report, beat_ms=None)]})
        self.assertEqual([fixed], answer["fixed"])

    def test_the_ai_picks_a_blend(self):
        self.start()
        options = [{"id": n, "technique": "filter fade", "bars": 8, "why": "fits"} for n in (0, 1)]
        with mock.patch.object(A.Ai, "ready", True), mock.patch.object(self.app.ai, "pick_blend", side_effect=[1, None]):
            for picked in (1, None):
                answer = self.call("/api/v1/blend-pick", "POST", {"options": options, "facts": {"from_bpm": 125.0}})
                self.assertEqual(picked, answer["pick"])


if __name__ == "__main__":
    unittest.main()
