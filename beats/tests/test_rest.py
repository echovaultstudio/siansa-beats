"""Siansa Beats as an OpenSubsonic server (0.70): an app signs in to Siansa Beats with its music server's user name and
password. Everything is the music server's own answer, passed on; similar songs, song paths and the mixes are made
here. The music server is tests/fakes.py's Navidrome."""

import json
import os
import sys
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from beats import rest  # noqa: E402
from beats.subsonic import Subsonic  # noqa: E402
from fakes import PASSWORD, SECOND_PASSWORD, USER  # noqa: E402
from test_service import CATALOG, Service  # noqa: E402
from test_sound import kept_row, track  # noqa: E402

NS = "{http://subsonic.org/restapi}"


class Render(unittest.TestCase):
    def test_xml_is_subsonics_attributes_for_values_elements_for_lists(self):
        body, kind = rest.render({"status": "ok", "openSubsonic": True, "sonicMatch": [
            {"entry": {"id": "a", "title": 'Tom & "Jerry" <live>', "genres": [{"name": "Rock"}]}, "similarity": 0.5}]}, {})
        self.assertTrue(kind.startswith("application/xml"))
        root = ET.fromstring(body)
        self.assertEqual((root.tag, root.get("status"), root.get("openSubsonic")), (NS + "subsonic-response", "ok", "true"))
        match = root.find(NS + "sonicMatch")
        self.assertEqual(match.get("similarity"), "0.5")
        self.assertEqual(match.find(NS + "entry").get("title"), 'Tom & "Jerry" <live>')
        self.assertEqual(match.find(NS + "entry").find(NS + "genres").get("name"), "Rock")

    def test_json_and_a_callback_only_by_a_plain_name(self):
        self.assertEqual(json.loads(rest.render({"status": "ok"}, {"f": "json"})[0]), {"subsonic-response": {"status": "ok"}})
        self.assertTrue(rest.render({"status": "ok"}, {"f": "jsonp", "callback": "done"})[0].startswith("done({"))
        self.assertTrue(rest.render({"status": "ok"}, {"f": "jsonp", "callback": "alert(1);x"})[0].startswith("{"))

    def test_the_addresses(self):
        self.assertEqual(rest.match("/rest/ping.view?u=a"), (None, "ping", True))
        self.assertEqual(rest.match("/server/My%20Navidrome/rest/getUser"), ("My Navidrome", "getUser", False))
        self.assertIsNone(rest.match("/api/v1/capabilities"))
        self.assertIsNone(rest.match("/rest/../api/status"))


class OpenSubsonic(Service):
    def login(self, user=USER, password=PASSWORD, **more):
        # The login as an app says it (Subsonic's token and salt), made by the service's own client.
        return {**Subsonic("", user, password)._params(), "c": "an-app", **more}

    def ask(self, method, raw=False, base="", data=None, headers=None, **params):
        said = urllib.parse.urlencode(self.login(**params), doseq=True)
        request = urllib.request.Request(f"{self.base}{base}/rest/{method}" + ("" if data is not None else "?" + said),
                                         data=said.encode() if data is not None else None, headers=headers or {})
        with urllib.request.urlopen(request, timeout=10) as r:
            body = r.read()
            return (r, body) if raw else json.loads(body)["subsonic-response"]

    def ready(self, password=""):
        self.start(password=password)
        self.call("/api/libraries", "POST", {"ids": ["1"]})
        self.wait_done()
        self.app.store.save_sound([kept_row(s["id"], track(s)) for s in CATALOG if s["id"] != "bad"], source="beats")
        end = time.time() + 5
        while time.time() < end and self.call("/api/status")["sound"]["sound"] != 3:
            time.sleep(0.05)

    def test_everything_else_is_the_music_servers_own_answer(self):
        self.ready(password="the-pages-password")  # the page's password isn't asked for here: the music server's is
        self.assertEqual(self.ask("ping.view")["type"], "navidrome")
        self.assertEqual(self.ask("getUser", username=USER)["user"]["username"], USER)
        self.assertEqual(self.ask("getSong", id="t122")["song"]["title"], "Deep")
        # Another user of the server signs in with their own password; a wrong one is the server's own no.
        self.assertEqual(self.ask("ping", user="second", password=SECOND_PASSWORD)["status"], "ok")
        wrong = self.ask("getSonicSimilarTracks", password="wrong", id="t140")
        self.assertEqual((wrong["status"], wrong["error"]["code"]), ("failed", 40))
        self.assertEqual(self.ask("getSong", password="wrong", id="t122")["status"], "failed")
        # The parameters in a form (OpenSubsonic's formPost), and by the server's name.
        self.assertEqual(self.ask("getSong", data=True, id="t140", headers={
            "Content-Type": "application/x-www-form-urlencoded"})["song"]["title"], "Control")
        self.assertEqual(self.ask("ping", base="/server/navidrome")["status"], "ok")
        self.assertIn("No music server nowhere", self.ask("ping", base="/server/nowhere")["error"]["message"])

    def test_a_song_plays_with_seeking(self):
        self.ready()
        response, whole = self.ask("stream", raw=True, id="t140")
        self.assertEqual((response.status, response.headers["Content-Type"]), (200, "audio/flac"))
        response, part = self.ask("stream", raw=True, id="t140", headers={"Range": "bytes=100-"})
        self.assertEqual((response.status, part), (206, whole[100:]))
        self.assertEqual(response.headers["Content-Range"], f"bytes 100-{len(whole) - 1}/{len(whole)}")
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
        self.fake.pictures.add("mf-t140")
        response, picture = self.ask("getCoverArt", raw=True, id="mf-t140", size="300")
        self.assertEqual((response.headers["Content-Type"], response.headers["ETag"]), ("image/png", '"v1"'))

    def test_songs_that_sound_alike_and_a_path(self):
        self.ready()
        names = [e["name"] for e in self.ask("getOpenSubsonicExtensions")["openSubsonicExtensions"]]
        self.assertEqual(names, ["formPost", "sonicSimilarity"])
        alike = self.ask("getSonicSimilarTracks", id="t140", count="5")
        self.assertEqual((alike["status"], alike["type"]), ("ok", "navidrome"))
        self.assertEqual([m["entry"]["id"] for m in alike["sonicMatch"]], ["t122", "t96w"])
        self.assertEqual(alike["sonicMatch"][0]["entry"]["coverArt"], "mf-t122")  # the server's own entry
        self.assertTrue(all(0.0 <= m["similarity"] <= 1.0 for m in alike["sonicMatch"]))
        path = self.ask("findSonicPath", startSongId="t140", endSongId="t122", count="3")["sonicMatch"]
        self.assertEqual((path[0]["entry"]["id"], path[-1]["entry"]["id"]), ("t140", "t122"))
        # A song's radio is by its sound; an artist's is the server's own.
        self.assertEqual([s["id"] for s in self.ask("getSimilarSongs", id="t140")["similarSongs"]["song"]], ["t122", "t96w"])
        self.assertEqual([s["id"] for s in self.ask("getSimilarSongs2", id="artist-1")["similarSongs2"]["song"]], ["bad"])
        self.assertEqual(self.ask("getSonicSimilarTracks", id="bad")["error"]["code"], 70)
        self.assertEqual(self.ask("getSonicSimilarTracks")["error"]["code"], 10)
        # In XML, as an app that doesn't say f=json gets it.
        response, body = self.ask("getSonicSimilarTracks", raw=True, id="t140", f="xml")
        found = ET.fromstring(body).findall(NS + "sonicMatch")
        self.assertEqual([m.find(NS + "entry").get("id") for m in found], ["t122", "t96w"])

    def test_a_listen_from_any_app_is_kept_and_the_mixes_are_playlists(self):
        self.ready()
        self.assertEqual([p["id"] for p in self.ask("getPlaylists")["playlists"]["playlist"]], ["pl-1"])
        at = int(time.time()) - 600
        self.assertEqual(self.ask("scrobble", id=["t140", "t122"], time=[at * 1000, (at + 200) * 1000])["status"], "ok")
        self.ask("scrobble", id="t96w", submission="false")  # only what's playing now: not a listen
        self.ask("scrobble", id="t96w", c="Siansa")  # the Siansa app tells Siansa Beats itself
        self.assertIn(("/rest/scrobble", "t96w"), [(p, q.get("id")) for p, q in self.fake.requests])
        people = {u["user"]: u for u in self.app.listens.users()}
        self.assertEqual((people[USER]["listens"], people[USER]["sources"]), (2, {"opensubsonic": 2}))

        # The library here is too small for mixes of its own (they need a few songs): the ones the mixes would give.
        made = {"at": at, "shelves": [
            {"key": "now", "mixes": [{"id": "now-1", "name": "Early Trance", "about": "Fast and bright",
                                      "songs": [{"id": "t140"}, {"id": "t96w"}, {"id": "gone"}]}]},
            {"key": "you", "mixes": [{"id": "now-1", "name": "Early Trance", "songs": [{"id": "t140"}]},
                                     {"id": "repeat", "name": "On repeat", "songs": [{"id": "t122"}]}]}]}
        asked = []
        self.app.mixes_for = lambda user, server=None: asked.append((user, server)) or made
        playlists = self.ask("getPlaylists")["playlists"]["playlist"]
        self.assertEqual([p["id"] for p in playlists], ["pl-1", "siansa-beats-now-1", "siansa-beats-repeat"])
        self.assertEqual((playlists[1]["songCount"], playlists[1]["comment"], playlists[1]["duration"]), (2, "Fast and bright", 100))
        self.assertEqual(asked, [(USER, self.app.servers.default_id)])
        mixes = [p for p in playlists if p["id"].startswith(rest.MIX)]
        self.assertTrue(mixes)
        mix = self.ask("getPlaylist", id=mixes[0]["id"])["playlist"]
        self.assertEqual((mix["name"], mix["songCount"], mix["owner"]), (mixes[0]["name"], len(mix["entry"]), USER))
        self.assertTrue(set(e["id"] for e in mix["entry"]) <= {"t140", "t122", "t96w"})
        self.assertEqual(self.ask("getPlaylist", id="pl-1")["playlist"]["name"], "Mine")
        self.fake.pictures.add("mf-" + mix["entry"][0]["id"])
        response, picture = self.ask("getCoverArt", raw=True, id=mix["coverArt"])
        self.assertTrue(picture.endswith(("mf-" + mix["entry"][0]["id"]).encode()))
        self.assertEqual(self.ask("deletePlaylist", id=mixes[0]["id"])["error"]["code"], 50)
        # Someone who hasn't listened through here has the server's playlists only.
        other = self.ask("getPlaylists", user="second", password=SECOND_PASSWORD)["playlists"]["playlist"]
        self.assertEqual([p["id"] for p in other], ["pl-1"])

    def test_switched_off_and_a_server_that_doesnt_speak_it(self):
        self.ready()
        self.app.config.opensubsonic = False
        with self.assertRaises(urllib.error.HTTPError) as no:
            self.ask("ping")
        self.assertEqual(no.exception.code, 404)
        self.app.config.opensubsonic = True
        saved = self.app.store.setting("servers")
        self.app.store.set_setting("servers", [dict(s, kind="emby") for s in saved])
        self.assertIn("isn't an OpenSubsonic server", self.ask("ping")["error"]["message"])


if __name__ == "__main__":
    unittest.main()
