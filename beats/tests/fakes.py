"""Stand-ins for the music servers, for the tests and the end-to-end check.

``FakeServer(folder)`` serves the songs listed in ``folder/catalog.json`` (made by make_test_songs.py) as a Navidrome
with two libraries, "Music" (every song, unless a song's ``library`` says "2") and "Compilations". It checks the login
(user ``test``, password ``test``) the way the real one does.

``FakeServer`` also answers Navidrome's own API (``/auth/login``, ``/api/song``) with where each file really is
(``/music/<artist>/<album>/<file>``), while its Subsonic ``path`` is made up from the tags, as Navidrome's is; a
second user, ``second``, sees the same songs. ``FakeMediaServer(folder)`` is an Emby (or, with ``jellyfin=True``, a
Jellyfin) with the same files under its own folder (``/mnt/media/music/…``) and its own ids (``e-`` or ``j-`` before
the catalogue's): each takes only its own way of logging in and its own addresses, as the real ones do.

Run on its own for the end-to-end check or to try the page: ``python3 tests/fakes.py <folder> [port]``; add
``--emby <port>`` and ``--jellyfin <port>`` for those two with the same songs.
"""

import hashlib
import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER, PASSWORD, TOKEN = "test", "test", "token"
SECOND_PASSWORD = "second-pass-9431"
USERS = {USER: PASSWORD, "second": SECOND_PASSWORD}  # Navidrome's users: both see every song


def uses_written():
    """Waits until when the devices' keys were last used is written down: the service does it behind its answer."""
    for thread in threading.enumerate():
        if thread.name == "device-seen":
            thread.join(5)


def file_path(song):
    """Where a song's file is under the music folder, the same on every server: artist/album/file."""
    return f"{song['artist']}/{song.get('album', 'Test')}/{song['file']}"


PICTURE = b"\x89PNG\r\n\x1a\n"  # how a picture starts: the tests' pictures are this and the id they're of


def entry(song):
    e = {"id": song["id"], "title": song["title"], "artist": song["artist"], "album": song.get("album", "Test"),
         "duration": int(song.get("duration", 60)), "suffix": os.path.splitext(song["file"])[1].lstrip(".")}
    if song.get("bpm"):
        e["bpm"] = song["bpm"]
    if song.get("genre"):
        e["genre"] = song["genre"]
        e["genres"] = [{"name": g.strip()} for g in song["genre"].split("/")]
    e["coverArt"], e["artistId"] = "mf-" + song["id"], "artist-of-" + song["id"]
    # Made up from the tags, as Navidrome's Subsonic path is unless the player reports real paths.
    e["path"] = f"{song['artist']}/{e['album']}/01 - {song['title']}.{e['suffix']}"
    return e


class FakeServer:
    def __init__(self, folder, port=0):
        self.folder = folder
        with open(os.path.join(folder, "catalog.json")) as f:
            self.songs = json.load(f)
        self.requests = []
        self.search_all = True  # whether search3 finds every song for an empty query (else: album by album)
        self.native = True  # whether Navidrome's own API answers (else only Subsonic's made-up paths)
        self.native_one = True  # whether it answers for one song by its id (else only its list)
        self.played = {}  # song id -> plays, for Navidrome's own API's play counts
        # API keys (0.100), as Navidrome has them from 0.65: {key: its user}. With any, the server says it offers them.
        self.keys = {}
        # What to answer the list of extensions with, in place of the list: an HTTP status, "page" (a web page, as
        # a proxy's sign-in is) or ("failed", a Subsonic error's code).
        self.extensions_status = None
        # Pictures (0.30): the cover ids ("mf-<song>") and artist ids ("ar-artist-of-<song>") that have one; any other
        # is answered with the stand-in, as Navidrome does: an ordinary picture marked "don't keep", with no version.
        self.pictures = set()
        self.sent = {}  # a real picture's id -> how many of its bytes went out before the app had enough
        # Artist photos Navidrome's agents find, only once the artist is asked about (getArtistInfo2): until then the
        # artist's picture is the stand-in. {artist id: the photo's own address, or None to give it as a picture}.
        self.artist_photos, self.looked_up = {}, set()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def reply(self, status, body, kind="application/json", headers=None):
                data = json.dumps(body).encode() if not isinstance(body, bytes) else body
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def subsonic(self, body=None, error=None, code=40):
                answer = {"status": "failed", "version": "1.16.1", "error": {"code": code, "message": error}} if error \
                    else {"status": "ok", "version": "1.16.1", "type": "navidrome", "serverVersion": "0.0-fake",
                          **(body or {})}
                self.reply(200, {"subsonic-response": answer})

            def do_GET(self):
                url = urllib.parse.urlparse(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query, keep_blank_values=True).items()}
                fake.requests.append((url.path, dict(q)))  # as asked: q is added to below
                if url.path == "/api/song" and fake.native:
                    if self.headers.get("X-ND-Authorization") not in [f"Bearer nd-{u}" for u in USERS]:
                        return self.reply(401, {"error": "login needed"})
                    rows = [s for s in fake.songs if "library_id" not in q or str(s.get("library", "1")) == q["library_id"]]
                    if q.get("_sort") == "play_count":
                        rows = sorted(rows, key=lambda s: -fake.played.get(s["id"], 0))
                    rows = rows[int(q.get("_start", 0)):int(q.get("_end", len(rows)))]
                    return self.reply(200, [{"id": s["id"], "libraryId": int(s.get("library", "1")),
                                             "libraryPath": "/music", "path": file_path(s),
                                             "playCount": fake.played.get(s["id"], 0)} for s in rows])
                if url.path.startswith("/api/song/") and fake.native:  # one song, by its id
                    if self.headers.get("X-ND-Authorization") not in [f"Bearer nd-{u}" for u in USERS]:
                        return self.reply(401, {"error": "login needed"})
                    found = [s for s in fake.songs if s["id"] == urllib.parse.unquote(url.path[len("/api/song/"):])]
                    if not found or not fake.native_one:
                        return self.reply(404, {"error": "not found"})
                    return self.reply(200, {"id": found[0]["id"], "libraryId": int(found[0].get("library", "1")),
                                            "libraryPath": "/music", "path": file_path(found[0])})
                if url.path == "/agents/photo.view":  # a photo an agent found, at its own address
                    return self.reply(200, PICTURE + b"photo-" + q.get("of", "").encode(), "image/jpeg")
                if not url.path.startswith("/rest/"):
                    return self.reply(404, {"error": "not found"})
                method = url.path[len("/rest/"):].removesuffix(".view")
                # What an OpenSubsonic app asks of the server itself (0.70: passed on by Siansa Beats' own /rest). Open,
                # as it is on Navidrome: it's how an app learns the ways to sign in before it does.
                if method == "getOpenSubsonicExtensions":
                    if fake.extensions_status == "page":
                        return self.reply(200, b"<!doctype html><title>Sign in</title>", "text/html")
                    if isinstance(fake.extensions_status, tuple):
                        return self.subsonic(error="no", code=fake.extensions_status[1])
                    if fake.extensions_status:
                        return self.reply(fake.extensions_status, {"error": "not now"})
                    return self.subsonic({"openSubsonicExtensions": [{"name": "formPost", "versions": [1]}] + (
                        [{"name": "apiKeyAuthentication", "versions": [1]}] if fake.keys else [])})
                if "apiKey" in q:  # a key comes alone, and is one the server made
                    if any(k in q for k in ("u", "p", "t", "s")):
                        return self.subsonic(error="Multiple conflicting authentication mechanisms provided", code=43)
                    if q["apiKey"] not in fake.keys:
                        return self.subsonic(error="Invalid API key", code=44)
                    q["u"] = fake.keys[q["apiKey"]]
                elif q.get("t") != hashlib.md5((USERS.get(q.get("u"), "\0") + q.get("s", "")).encode()).hexdigest() \
                        or "p" in q:
                    return self.subsonic(error="Wrong username or password")
                by_id = {s["id"]: s for s in fake.songs}
                if method == "ping":
                    return self.subsonic()
                if method == "tokenInfo":
                    return self.subsonic({"tokenInfo": {"username": q["u"]}})
                if method == "getUser":
                    return self.subsonic({"user": {"username": q.get("username"), "scrobblingEnabled": True,
                                                   "adminRole": False, "streamRole": True, "playlistRole": True}})
                if method == "getPlaylists":
                    return self.subsonic({"playlists": {"playlist": [{"id": "pl-1", "name": "Mine", "owner": q.get("u"),
                                                                      "songCount": 1}]}})
                if method == "getPlaylist":
                    return self.subsonic({"playlist": {"id": q.get("id"), "name": "Mine", "entry": [entry(fake.songs[0])]}})
                if method in ("getSimilarSongs", "getSimilarSongs2"):
                    return self.subsonic({method[3].lower() + method[4:]: {"song": [entry(fake.songs[-1])]}})
                if method == "scrobble":
                    return self.subsonic()
                if method == "getMusicFolders":
                    return self.subsonic({"musicFolders": {"musicFolder": [{"id": 1, "name": "Music"},
                                                                           {"id": 2, "name": "Compilations"}]}})
                songs = [s for s in fake.songs if "musicFolderId" not in q
                         or str(s.get("library", "1")) == q["musicFolderId"]]
                if method == "search3":
                    found = songs if q.get("query") == "" and fake.search_all else []
                    start, count = int(q.get("songOffset", 0)), int(q.get("songCount", 20))
                    return self.subsonic({"searchResult3": {"song": [entry(s) for s in found[start:start + count]]}})
                # An album is in one library, as on Navidrome: its id says which.
                albums = sorted({(str(s.get("library", "1")), s.get("album", "Test")) for s in songs})
                if method == "getAlbumList2":
                    start, size = int(q.get("offset", 0)), int(q.get("size", 10))
                    if q.get("type") == "frequent":  # the albums with plays, the most played first
                        plays = {a: sum(fake.played.get(s["id"], 0) for s in songs
                                        if (str(s.get("library", "1")), s.get("album", "Test")) == a) for a in albums}
                        albums = sorted((a for a in albums if plays[a]), key=lambda a: -plays[a])
                    return self.subsonic({"albumList2": {"album": [{"id": f"al-{lib}-{a}", "name": a}
                                                                   for lib, a in albums[start:start + size]]}})
                if method == "getAlbum":
                    lib, _, name = q.get("id", "").removeprefix("al-").partition("-")
                    return self.subsonic({"album": {"id": q.get("id"), "song": [
                        {**entry(s), **({"playCount": fake.played[s["id"]]} if s["id"] in fake.played else {})}
                        for s in fake.songs
                        if s.get("album", "Test") == name and str(s.get("library", "1")) == lib]}})
                if method == "getSong":
                    if q.get("id") not in by_id:
                        return self.subsonic(error="Song not found")
                    return self.subsonic({"song": entry(by_id[q["id"]])})
                if method == "getArtistInfo2":
                    fake.looked_up.add(q.get("id"))
                    photo = fake.artist_photos.get(q.get("id"))
                    return self.subsonic({"artistInfo2": {"largeImageUrl": photo} if photo else {}})
                if method == "photo":  # an agent's photo, at an address of its own (here: the same fake)
                    return self.reply(200, PICTURE + b"photo-" + q.get("of", "").encode(), "image/jpeg")
                if method == "getCoverArt":
                    artist = (q.get("id") or "").removeprefix("ar-")
                    if artist in fake.artist_photos and artist in fake.looked_up and fake.artist_photos[artist] is None:
                        return self.reply(200, PICTURE + q["id"].encode(), "image/jpeg", {"ETag": '"a1"'})
                    if q.get("id") in getattr(fake, "real_pictures", {}):  # {id: (bytes, type)}: a real file, as it is
                        data, kind = fake.real_pictures[q["id"]]
                        if q.get("size") and q["id"] in getattr(fake, "cant_resize", ()):
                            return self.reply(500, b"can't resize", "text/plain")
                        # Sent a piece at a time, and how much went out is kept (fake.sent): an app that has what it
                        # needs may hang up, as Siansa Beats does once an animated picture's first frame is in.
                        self.send_response(200)
                        for k, v in {"Content-Type": kind, "Content-Length": str(len(data)), "ETag": '"v1"',
                                     "Cache-Control": "public, max-age=315360000"}.items():
                            self.send_header(k, v)
                        self.end_headers()
                        fake.sent[q["id"]] = 0
                        try:
                            for at in range(0, len(data), 1 << 16):
                                self.wfile.write(data[at:at + (1 << 16)])
                                fake.sent[q["id"]] = at + (1 << 16)
                        except OSError:
                            self.close_connection = True
                        return None
                    if q.get("id") in fake.pictures:
                        return self.reply(200, PICTURE + q["id"].encode(), "image/png",
                                          {"ETag": '"v1"', "Cache-Control": "public, max-age=315360000"})
                    return self.reply(200, PICTURE + b"stand-in", "image/webp", {"Cache-Control": "no-store"})
                if method == "stream":
                    song = by_id.get(q.get("id"))
                    if not song:
                        return self.reply(404, b"", "text/plain")
                    with open(os.path.join(fake.folder, song["file"]), "rb") as f:
                        data = f.read()
                    kind = "audio/flac" if song["file"].endswith(".flac") else "audio/wav"
                    rng = self.headers.get("Range")
                    if rng and rng.startswith("bytes="):
                        start = int(rng[6:].split("-")[0] or 0)
                        part = data[start:]
                        return self.reply(206, part, kind, {"Content-Range": f"bytes {start}-{len(data) - 1}/{len(data)}",
                                                            "Accept-Ranges": "bytes"})
                    return self.reply(200, data, kind, {"Accept-Ranges": "bytes"})
                return self.subsonic(error=f"Unknown method {method}")

            def do_POST(self):
                if self.path.startswith("/rest/") and "urlencoded" in self.headers.get("Content-Type", ""):
                    # OpenSubsonic's formPost: the parameters in the body, answered as if they were in the address.
                    said = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                    self.path += ("&" if "?" in self.path else "?") + said
                    return self.do_GET()
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                fake.requests.append((self.path, {}))
                if self.path == "/auth/login" and fake.native:
                    if USERS.get(body.get("username")) != body.get("password"):
                        return self.reply(401, {"error": "Invalid username or password"})
                    return self.reply(200, {"token": f"nd-{body['username']}", "name": body["username"]})
                return self.reply(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1" if port == 0 else "0.0.0.0", port), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class FakeMediaServer:
    """An Emby or Jellyfin with the catalogue's songs: ``only`` (ids) for some of them, ``extra`` for songs only it
    has (as the catalogue's entries), ``paths=False`` for one that doesn't say where its files are."""

    def __init__(self, folder, jellyfin=False, port=0, only=None, extra=(), paths=True, root="/mnt/media/music",
                 under_emby=False):
        self.folder, self.jellyfin, self.paths, self.root = folder, jellyfin, paths, root
        self.under_emby = under_emby  # an Emby set up to answer under /emby only (a reverse proxy's way)
        self.pictures = set()  # the item ids (an album's, an artist's) that have a primary picture; the rest: HTTP 404
        self.forbids = False  # whether it turns every request away (HTTP 403), as Emby does a caller it takes for remote
        self.prefix = "j-" if jellyfin else "e-"
        with open(os.path.join(folder, "catalog.json")) as f:
            self.songs = [s for s in json.load(f) if only is None or s["id"] in only] + list(extra)
        self.requests, self.token, self.logins = [], "tok-1", 0
        self.password = PASSWORD  # a test may give it one that's told apart from the user name
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def reply(self, status, body, kind="application/json", headers=None):
                data = json.dumps(body).encode() if not isinstance(body, bytes) else body
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def said(self):
                """The login header as this server takes it: Jellyfin's standard one, Emby's own."""
                return self.headers.get("Authorization" if fake.jellyfin else "X-Emby-Authorization") or ""

            def logged_in(self):
                if not self.said().startswith("MediaBrowser " if fake.jellyfin else "Emby "):
                    return False
                if fake.jellyfin:
                    return f'Token="{fake.token}"' in self.said()
                return self.headers.get("X-Emby-Token") == fake.token

            def unprefixed(self):
                """The path as Emby takes it: with or without /emby (only with it, ``under_emby``); None for neither."""
                if self.path.startswith("/emby/"):
                    self.path = self.path[5:]
                    return True
                return not fake.under_emby

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not self.unprefixed():
                    return self.reply(404, b"<html>Not found</html>", "text/html")
                fake.requests.append((self.path, {}))
                if self.path == "/Users/AuthenticateByName":
                    if not self.said().startswith("MediaBrowser " if fake.jellyfin else "Emby "):
                        return self.reply(400, {"error": "no client named"})
                    if body.get("Username") != USER or body.get("Pw") != fake.password:
                        return self.reply(401, b"", "text/plain")
                    fake.logins += 1
                    return self.reply(200, {"AccessToken": fake.token, "User": {"Id": "u1", "Name": USER}})
                return self.reply(404, {"error": "not found"})

            def item(self, song):
                e = {"Id": fake.prefix + song["id"], "Name": song["title"], "Album": song.get("album", "Test"),
                     "AlbumArtist": song["artist"], "Artists": [song["artist"]], "Type": "Audio",
                     "RunTimeTicks": int(song.get("duration", 60)) * 10_000_000 + 4_000_000,  # to the tick, not the second
                     "Container": os.path.splitext(song["file"])[1].lstrip("."),
                     "Genres": [g.strip() for g in (song.get("genre") or "").split("/") if g.strip()]}
                if fake.paths:
                    e["Path"] = f"{fake.root}/{file_path(song)}"
                e["AlbumId"], e["ArtistItems"] = "album-of-" + song["id"], [{"Id": "artist-of-" + song["id"], "Name": song["artist"]}]
                if e["AlbumId"] in fake.pictures:
                    e["AlbumPrimaryImageTag"] = "tag1"
                return e

            def do_GET(self):
                if fake.forbids:  # an Emby that lets in local addresses only, asked from elsewhere
                    return self.reply(403, b"Forbidden", "text/plain", {"Server": "UPnP/1.0 DLNADOC/1.50"})
                if not self.unprefixed():
                    return self.reply(404, b"<html>Not found</html>", "text/html")
                url = urllib.parse.urlparse(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query, keep_blank_values=True).items()}
                fake.requests.append((url.path, q))
                if url.path == "/System/Info/Public":
                    return self.reply(200, {"Version": "10.10.7" if fake.jellyfin else "4.8.10.0",
                                            "ProductName": "Jellyfin Server" if fake.jellyfin else "Emby Server"})
                if not self.logged_in():
                    return self.reply(401, b"", "text/plain")
                views = "/UserViews" if fake.jellyfin else "/Users/u1/Views"
                items = "/Items" if fake.jellyfin else "/Users/u1/Items"
                if fake.jellyfin and url.path in (views, items) and q.get("userId") != "u1":
                    return self.reply(400, {"error": "userId needed"})
                if url.path == views:
                    return self.reply(200, {"Items": [{"Id": "lib1", "Name": "Music", "CollectionType": "music"},
                                                      {"Id": "lib9", "Name": "Films", "CollectionType": "movies"}]})
                if url.path == items:
                    if q.get("IncludeItemTypes") != "Audio" or q.get("Recursive") != "true" or q.get("ParentId") != "lib1":
                        return self.reply(200, {"Items": [], "TotalRecordCount": 0})
                    start, count = int(q.get("StartIndex", 0)), int(q.get("Limit", 100))
                    return self.reply(200, {"Items": [self.item(s) for s in fake.songs[start:start + count]],
                                            "TotalRecordCount": len(fake.songs)})
                parts = url.path.strip("/").split("/")
                if len(parts) == 4 and parts[0] == "Items" and parts[2:] == ["Images", "Primary"]:
                    if parts[1] in fake.pictures:
                        return self.reply(200, PICTURE + parts[1].encode(), "image/jpeg")
                    return self.reply(404, b"", "text/plain")
                one = parts[-1] if (parts[:1] == ["Items"] and len(parts) == 2) or (parts[:3] == ["Users", "u1", "Items"] and len(parts) == 4) else None
                if one:
                    song = next((s for s in fake.songs if fake.prefix + s["id"] == one), None)
                    return self.reply(200, self.item(song)) if song else self.reply(404, b"", "text/plain")
                if len(parts) == 3 and parts[0] == "Audio" and parts[2] == "stream" and q.get("Static") == "true":
                    song = next((s for s in fake.songs if fake.prefix + s["id"] == parts[1]), None)
                    if not song:
                        return self.reply(404, b"", "text/plain")
                    with open(os.path.join(fake.folder, song["file"]), "rb") as f:
                        data = f.read()
                    kind = "audio/flac" if song["file"].endswith(".flac") else "audio/wav"
                    rng = self.headers.get("Range")
                    if rng and rng.startswith("bytes="):
                        start = int(rng[6:].split("-")[0] or 0)
                        return self.reply(206, data[start:], kind, {"Content-Range": f"bytes {start}-{len(data) - 1}/{len(data)}",
                                                                   "Accept-Ranges": "bytes"})
                    return self.reply(200, data, kind, {"Accept-Ranges": "bytes"})
                return self.reply(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1" if port == 0 else "0.0.0.0", port), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    args = sys.argv[1:]
    others = {}
    for flag in ("--emby", "--jellyfin"):
        if flag in args:
            at = args.index(flag)
            others[flag] = int(args[at + 1])
            del args[at:at + 2]
    for flag, port in others.items():
        media = FakeMediaServer(args[0], jellyfin=flag == "--jellyfin", port=port).start()
        print(f"Fake {'Jellyfin' if media.jellyfin else 'Emby'} on port {port}, {len(media.songs)} songs", flush=True)
    server = FakeServer(args[0], int(args[1]) if len(args) > 1 else 4533)
    print(f"Fake Navidrome on port {server.server.server_address[1]}, {len(server.songs)} songs",
          flush=True)
    server.server.serve_forever()
