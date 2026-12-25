"""A request about a listener is about their own server: a listener of the second server got mixes of the default
server's songs, and an empty Portal, when the request named no server (or, on the page, the one the pages show)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from beats.app import App  # noqa: E402
from beats.http_answers import Answers  # noqa: E402
from beats.listens import SONG  # noqa: E402
from beats.servers import Servers  # noqa: E402

TWO = [{"id": "main", "name": "Navidrome", "user": "Max"}, {"id": "second", "name": "Kids", "user": "Kids"}]


class FakeServers(Servers):
    def __init__(self, servers):
        self.servers = servers

    def all(self):
        return self.servers

    default_id = "main"

    def find(self, asked):
        if not str(asked or "").strip():
            return self.default_id
        return next((s["id"] for s in self.servers if asked in (s["id"], s["name"])), None)


class Book:
    def __init__(self, songs):
        self.rows = [tuple(song if n == SONG else 0 for n in range(SONG + 1)) for song in songs]

    def between(self, start, end):
        return self.rows


class FakeListens:
    changes = 0

    def __init__(self, played):
        self.played = played

    def who(self, user):
        user = str(user or "").strip()
        return next((name for name in self.played if name.casefold() == user.casefold()), user)

    def book(self, user):
        return Book(self.played.get(user, []))

    def users(self):
        return [{"user": name} for name in self.played]


class FakeStore:
    library_changes = 0
    has = {"main": {"a", "b"}, "second": {"c"}}

    def server_song_ids(self, server, among=None):
        return {song for song in self.has[server] if among is None or song in among}


def app(servers, played):
    made = App.__new__(App)
    made.servers, made.listens, made.store = FakeServers(servers), FakeListens(played), FakeStore()  # no sound: not loaded yet
    made._listener_servers = {}
    return made


class Handler(Answers):
    def __init__(self, made):
        self.app, self.errors = made, []

    def _error(self, status, message):
        self.errors.append(message)


class ByLogin(unittest.TestCase):
    def test_a_login_of_that_name_whatever_its_capitals(self):
        servers = FakeServers(TWO)
        self.assertEqual(servers.of_listener("kids"), "second")
        self.assertEqual(servers.of_listener(" MAX "), "main")

    def test_no_login_or_two_of_that_name_is_none(self):
        self.assertIsNone(FakeServers(TWO).of_listener("ada"))
        self.assertIsNone(FakeServers(TWO).of_listener(""))
        self.assertIsNone(FakeServers(TWO + [{"id": "third", "name": "Emby", "user": "kids"}]).of_listener("Kids"))


class ByPlays(unittest.TestCase):
    def test_the_server_with_the_songs_they_played_when_no_login_is_theirs(self):
        made = app(TWO, {"ada": ["c", "c", "a"]})
        self.assertEqual(made.server_of_listener("Ada"), "second")

    def test_the_login_comes_before_the_plays(self):
        self.assertEqual(app(TWO, {"kids": ["a", "a"]}).server_of_listener("kids"), "second")

    def test_none_when_the_plays_dont_say(self):
        self.assertIsNone(app(TWO, {"ada": ["a", "c"]}).server_of_listener("ada"))  # as many on each
        self.assertIsNone(app(TWO, {"ada": ["unknown"]}).server_of_listener("ada"))
        self.assertIsNone(app(TWO, {}).server_of_listener("ada"))
        self.assertIsNone(app(TWO, {}).server_of_listener(""))

    def test_one_server_needs_no_counting(self):
        self.assertIsNone(app(TWO[:1], {"ada": ["a"]}).server_of_listener("ada"))

    def test_a_new_listen_is_counted(self):
        made = app(TWO, {"ada": ["a"]})
        self.assertEqual(made.server_of_listener("ada"), "main")
        made.listens.played["ada"] += ["c", "c"]
        self.assertEqual(made.server_of_listener("ada"), "main")  # kept until something changes
        made.listens.changes += 1
        self.assertEqual(made.server_of_listener("ada"), "second")


class WhatARequestIsAbout(unittest.TestCase):
    def setUp(self):
        self.handler = Handler(app(TWO, {}))

    def test_a_listener_without_a_server_named_gets_their_own(self):
        self.assertEqual(self.handler._server({"user": ["kids"]}, "/api/v1/mixes"), "second")
        self.assertEqual(self.handler._server({"user": ["kids"]}, "/api/portal"), "second")
        self.assertEqual(self.handler._server({"user": ["max"]}, "/api/v1/mixes"), "main")

    def test_an_app_that_names_a_server_gets_that_one(self):
        self.assertEqual(self.handler._server({"user": ["kids"], "server": ["main"]}, "/api/v1/mixes"), "main")

    def test_the_page_gets_the_listeners_own_whichever_server_it_shows(self):
        for path in ("/api/portal", "/api/mixes", "/api/on-this-day", "/api/listens"):
            self.assertEqual(self.handler._server({"user": ["kids"], "server": ["main"]}, path), "second")
        self.assertEqual(self.handler._server({"user": ["max"], "server": ["second"]}, "/api/portal"), "main")

    def test_with_no_listener_named_it_is_the_default_listeners(self):
        """A page just opened names no listener: its answer is the default one's, so the server is theirs too."""
        handler = Handler(app(TWO, {"kids": ["c"], "max": ["a"]}))
        self.assertEqual(handler._server({"server": ["main"]}, "/api/portal"), "second")
        self.assertEqual(handler._server({}, "/api/v1/mixes"), "second")
        self.assertEqual(handler._server({"server": ["main"]}, "/api/v1/mixes"), "main")  # an app's named server
        self.assertEqual(handler._server({"server": ["main"]}, "/api/songs"), "main")
        # An app's copy of the listening without a name is the unnamed listener's, not the default one's.
        for path in ("/api/v1/listens/since", "/api/v1/listens/top", "/api/v1/listens/totals"):
            self.assertEqual(handler._server({}, path), "main")
            self.assertEqual(handler._server({"user": ["kids"]}, path), "second")

    def test_without_a_listener_nothing_changes(self):
        self.assertEqual(self.handler._server({}, "/api/portal"), "main")
        self.assertEqual(self.handler._server({"server": ["Kids"]}, "/api/songs"), "second")
        self.assertEqual(self.handler._server({"user": ["kids"]}, "/api/v1/on-this-day"), "second")

    def test_only_what_is_asked_about_a_listener(self):
        """A library's songs, and all that changes something (asked without a path), are the named server's."""
        for path in ("/api/songs", "/api/libraries", "/api/v1/profiles", "/api/backups", ""):
            self.assertEqual(self.handler._server({"user": ["kids"], "server": ["main"]}, path), "main")
            self.assertEqual(self.handler._server({"user": ["kids"]}, path), "main")
        self.assertEqual(self.handler._server({"user": ["ada"], "server": ["second"]}, "/api/portal"), "second")
        self.assertIsNone(self.handler._server({"server": ["nope"]}, "/api/songs"))
        self.assertEqual(len(self.handler.errors), 1)


if __name__ == "__main__":
    unittest.main()
