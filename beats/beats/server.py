"""Siansa Beats: Beat This! for the songs of the chosen libraries of your music servers (Navidrome, Emby, Jellyfin),
with a page to watch it, its log and a debug report.

Run with ``python -m beats.server``. The connections are made on the page (Setup): the music servers,
the page's password and the app's key; none of their secrets is kept as plain text or in the container's YAML
(:mod:`beats.vault`). What's left for the container's environment (see the README):

    BEATS_MODEL (final0 | small0), BEATS_DEVICE (auto | cpu | cuda | cuda:N), BEATS_FLOAT16, BEATS_THREADS
    DATA_DIR (/data), MODELS_DIR (/models), PORT (8090)
    STYLE_THREADS (2)                                   the style model's CPU threads
    STYLE_PRECISION (auto | fp16 | fp32)                the style model on a GPU: half precision where the card has tensor cores
    LOG_LEVEL (info | debug)                             how much the log says at start (the page can change it)
    BEATS_SECRET_KEY                                     optional: the key the kept secrets are encrypted with, to keep
                                                         it out of the data folder (else a key file there)
    BEATS_DB_COPIES (3)                                  the daily copies of the database kept in the data folder's
                                                         db-copies (0: none are made)
    BEATS_RESET_ACCESS (yes)                             takes the page's password and the app's key away at the start:
                                                         the way back in when the password is forgotten

    NAVIDROME_URL, NAVIDROME_USER, NAVIDROME_PASSWORD, BEATS_PASSWORD, BEATS_API_KEY
        how it was set up until 0.24: each is taken over once (hashed or encrypted) and not read again, so they can go
        from the YAML; the page says which are still there

The Siansa app's API is :mod:`beats.api_v1` (``/api/v1/…``, described in ``beats/openapi.json``). The rest, for the
page (JSON):

    GET  /api/health                  {"status": "ok", "model", "model_loaded"}
    GET  /api/status                  the queue, what's being done, setup and recent activity
    GET  /api/servers                 the music servers, each with its songs here (never a password)
    POST /api/servers                 {"kind", "name", "url", "user", "password"}: one more (kind: navidrome, emby
                                      or jellyfin), once it answers and takes the login. A Navidrome that offers API
                                      keys takes {"api_key"} in place of the user and password, and nothing else (0.100)
    POST /api/servers/offers          {"kind", "url"}: {"api_key": whether that address signs in with API keys}
    POST /api/servers/test            the same fields: asks the server and says its version and libraries, adds nothing
    POST /api/servers/<id>            {"name", "url", "user", "password", "api_key"}: changes one (an empty field stays)
    POST /api/servers/<id>/default    makes it the default: read first, and meant when a request names no server
    DELETE /api/servers/<id>          takes it away, with the songs only it had
    GET  /api/libraries               the server's libraries, each with "on" (analysed) and its songs here and done
    POST /api/signin                  {"password"}: signs a browser in (a session cookie, 30 days); open to all
    POST /api/signout                 signs it out
    POST /api/access/password         {"password"}: sets the page's password (8 characters or more); only its hash is kept
    DELETE /api/access/password       takes it away
    POST /api/access/key              {"name"}: makes a key for an app, listed with the devices: {"key", "id"}, said this
                                      once (its hash is kept; 0.97, before it was one key for every app)
    DELETE /api/access/key            takes away the one key every app shared, from before 0.97
    GET  /add-tv?code=&pk=&name=&kind=  the page a Siansa TV's QR code or the phone's button opens: Add this TV / phone
                                      (home network only, 0.96, 0.97)
    POST /api/tv/check                {"pk"}: the six digits the device shows for its public key, for the page to show
                                      too (0.99: the key goes in the request's body, as it does to /api/tv/add, so
                                      nothing from the page's address is put into an address; GET ?pk= still answers)
    POST /api/tv/add                  {"code", "pk", "name", "kind"} (signed in, or a phone's own key adding a TV, 0.98):
                                      makes the device a key of its own, encrypted to its
                                      public key "pk", for it to take (home network only; signed in here when the page
                                      has a password)
    GET  /api/tv/claim?code=          the device takes its sealed key: {"epk", "sealed"}, or {"waiting": true} until it's
                                      added (open, as it has no key yet; home network only)
    POST /api/tv/claimed              {"code"}, with the new key as Bearer: the device has it, so it isn't kept waiting
    GET  /api/devices                 the devices with a key: {"devices": [{"id", "name", "kind", "added", "used", "by"}],
                                      "shared": {"used", "by"} or null, the one key from before 0.97} (never a key)
    DELETE /api/devices/<id>          takes one away: its key stops working

What's asked about a server's songs (status, libraries, songs, genres, loudness, the exports) takes ``?server=``, its
id or name: the default server's without it.

    GET  /api/songs                   the songs with their readings and what they say together, with ?find=,
                                      ?show=differ|done|failed and ?limit= (200 when not given, at most 1000)
    GET  /api/songs/<id>              one song, with every beat and downbeat and its tempo along the song
    GET  /api/beats/<id>              just the beat grid (the shape the plugin will read later)
    GET  /api/audio/<id>              the song for the page's player (Navidrome's MP3, passed through)
    GET  /api/export.csv              the table as CSV
    GET  /api/grids?ids=a,b           each song's beat grid at both ends, as the Siansa app reads the plugin's
    GET  /api/export.json             the songs' beats and sound levels, to tune the grid and phrases on (?find=
                                      and ?show= as the table, every song without them; the CSV takes them too)
    POST /api/songs/<id>/marks        {"seconds": 67.4}: a section was heard to start there
    DELETE /api/songs/<id>/marks/<n>  takes a mark away
    POST /api/songs/<id>/analyse      analyse it again
    POST /api/libraries {"ids"}       analyse these libraries (and no others); read them now, and every 6 hours
    POST /api/libraries/read          read the chosen libraries now, for new songs
    DELETE /api/libraries/<id>/songs  forget the songs of a library that's left out, with what was found in them
    POST /api/analyse-all             analyse every song again
    GET  /api/bad-blends              the song changes marked as bad in Siansa Dev, newest first
    GET  /api/bad-blends/export       all of them with both songs' beats, sound levels and results, as a file
    GET  /api/failed/export           the songs that couldn't be analysed, with why, as a file
    GET  /api/genres                  the style model's progress and agreement with the tags, and every style heard
    GET  /api/genres/rules            how songs get the genres the app browses; POST changes any of them (0.103)
    GET  /api/genre?name=&limit=      the songs of a genre, by their sound: {"ids", "styles", "genres", "songs"}
    POST /api/bad-blends              {"from_id", "to_id", "technique", "details"}: one more (from the app, through
                                      the Siansa Beats (dev) plugin)
    POST /api/bad-blends/<n>/analyse  both of its songs analysed again (0.48.0): {"queued": n, "songs": [ids]}
    DELETE /api/bad-blends/<n>        takes one away
    DELETE /api/bad-blends            takes them all away (a fresh start): {"removed": n}
    GET  /api/log?after=&limit=&level= the latest log lines (numbered; ``after`` for only newer ones), oldest first;
                                      ``analysis=1``: only the analysis' own, of the last ten minutes
    GET  /api/log/download            every kept log line, as a text file
    POST /api/log/level {"level"}     "debug" or "info": how much the log says (kept across restarts)
    GET  /api/debug                   the debug report: versions, setup (no secrets), threads with where each one is,
                                      the queue, the database and the log, as a file to send
    POST /api/pause, /api/resume
    DELETE /api/songs/<id>            forget it (nothing changes on Navidrome)
"""
import base64
import json
import os

import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gzip

from . import __version__, api_v1, rest, web
from .devices import check_number, claim_code, home_network, public_key, seal_for
from . import backups as backups_module
from .servers import KINDS, MAIN
from .subsonic import ServerError, SubsonicError
from . import cover as cover_module
from . import genres as genres_module
from . import log
from . import memory as memory_module
from . import traits as traits_module

from .app import SESSION_SECONDS, SIGN_IN_TRIES, SIGN_IN_WITHIN, SURE, App, Config, Kept, _round  # noqa: F401 - every name that could be imported from here before the split still can

_log = log.get("server")

# The pages (0.99: each one's styles and script are files of their own, beats/web.py): "page", "signin" (shown instead
# of the page until signed in, 0.43) and "add_tv" (a Siansa TV's QR code opens it, 0.96).
SITE = web.Site()
# A page's styles, script or icon, by the name the page gave it: "static/" and one plain file name, nothing else.
STATIC_FILE = re.compile(r"(?:^|/)static/([A-Za-z0-9_.-]{1,80})$")
SESSION_COOKIE = "beats_session"
# Said to a request from outside the home network while the page has no password (1.0.1).
NO_PASSWORD_YET = "Siansa Beats has no password yet. Set one on its page from your home network to reach it from elsewhere."
LISTENBRAINZ_PREFIX = "/apis/listenbrainz/"  # other apps' scrobbles, with a listener's token (1.1)
PASSTHROUGH = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")


def _length(answer):
    """An answer's ``Content-Length``, or None when it isn't said (sent in chunks)."""
    try:
        return int(answer.headers.get("Content-Length"))
    except (TypeError, ValueError):
        return None


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


# What can be analysed again by itself (0.45), as the page names it.
AGAIN = {"beats": "Beats", "loudness": "Loudness and key", "sound": "Sound", "genres": "Genres", "vocals": "Vocals"}


class Handler(BaseHTTPRequestHandler):
    app = None  # set by make_server
    server_version = "SiansaBeats"
    protocol_version = "HTTP/1.1"

    # The page asks for these every few seconds: logged only when they fail, so the debug log stays readable.

    def log_message(self, fmt, *args):  # http.server's own complaints (a malformed request); requests: log_request
        _log.debug("%s: %s", self.client_address[0], log.redact(fmt % args if args else fmt))


    def parse_request(self):
        self._started = time.monotonic()
        # The request log's, for this request only: a kept-open connection reuses the handler (Gitar, #238).
        self._size, self._kind = None, ""
        return super().parse_request()

    def log_request(self, code="-", size="-"):
        """Each request into the request log (0.95, :mod:`beats.requests`): a line at the level it's worth."""
        code = int(getattr(code, "value", code)) if str(getattr(code, "value", code)).isdigit() else 0
        if self.path.split("?", 1)[0] == "/favicon.ico" or not self.app:
            return
        took = time.monotonic() - getattr(self, "_started", time.monotonic())
        parts = getattr(self.app, "status_parts", None) if self.path.startswith("/api/status") else None
        try:
            self.app.requests.seen(self.command, self.path, code, took, getattr(self, "_size", None),
                                   self.client_address[0] if self.client_address else "",
                                   self.headers.get("User-Agent", "") if self.headers else "",
                                   self.headers.get("X-Request-Id", "") if self.headers else "",
                                   getattr(self, "_kind", ""), parts)
        except Exception:  # noqa: BLE001 - a log line never breaks an answer
            _log.debug("A request wasn't logged", exc_info=True)

    # ---- plumbing ----

    def _authorised(self):
        access, vault = self.app.access(), self.app.vault
        password, api_key = access.get("password"), access.get("api_key")  # hashes: the secrets themselves aren't kept
        if not password and not api_key:
            # No password yet (a new install): open, but only to the home network, so a port left open to the internet
            # never hands out an unguarded page. A password makes it reachable from anywhere it's signed in from.
            return self._from_home()
        if self.app.session_ok(self._session()):
            return True
        header = self.headers.get("Authorization", "")
        # A password said in a request counts towards the same limit as the sign-in page's (self._limited: 429).
        try:
            if header.startswith("Bearer "):
                given = header[7:].strip()
                # A device's own key (0.96) works as the app's key does, and its use is written down (0.97).
                device = self.app.devices.find(given)
                if device:
                    self.app.devices.seen(device, self.headers.get("User-Agent", ""))
                    return True
                if vault.check_key(given, api_key):
                    self.app.shared_key_seen = (int(time.time()), str(self.headers.get("User-Agent", ""))[:120])
                    return True
                return bool(password) and self.app.password_ok(given, self.client_address[0])
            if header.startswith("Basic ") and password:
                try:
                    user, _, given = base64.b64decode(header[6:]).decode().partition(":")
                except (ValueError, UnicodeDecodeError):
                    return False
                return self.app.password_ok(given, self.client_address[0])
        except PermissionError:
            self._limited = True
        return False

    def _from_home(self):
        """Whether this request comes from the home network (0.96): its own address and every address a proxy in
        front says it came through (``X-Forwarded-For``) private, never the internet."""
        hops = [self.client_address[0] if self.client_address else ""]
        hops += [h.strip() for h in (self.headers.get("X-Forwarded-For", "") or "").split(",") if h.strip()]
        real = self.headers.get("X-Real-IP", "").strip()
        return all(home_network(h) for h in hops + ([real] if real else []))

    def _signed_in_here(self):
        """Who may add or remove a device or make a key: a browser signed in on this page, a request saying the page's
        password itself, or anyone on the home network when the page has no password. A device's key or an app's key
        can't (0.96)."""
        if not self.app.access().get("password"):
            return self._from_home()
        if self.app.session_ok(self._session()):
            return True
        header = self.headers.get("Authorization", "")
        if header.startswith("Basic "):
            try:
                given = base64.b64decode(header[6:]).decode().partition(":")[2]
                return self.app.password_ok(given, self.client_address[0])
            except (ValueError, UnicodeDecodeError, PermissionError):
                return False
        return False

    SQUEEZE_FROM = 1024  # bytes: answers this big are sent gzipped to a browser or app that takes it

    def _send(self, status, body=b"", kind="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, separators=(",", ":")).encode()
        elif isinstance(body, str):
            body = body.encode()
        squeezed = (len(body) >= self.SQUEEZE_FROM and "gzip" in self.headers.get("Accept-Encoding", "")
                    and kind.startswith(("application/json", "text/")))
        if squeezed:  # the songs' table is a megabyte of JSON: a tenth of it over a phone's Wi-Fi
            body = gzip.compress(body, 5)
        self._size, self._kind = len(body), kind  # for the request log
        self.send_response(status)
        # A header's value never carries a line break, whoever it came from (a music server's picture type, say):
        # one would start a header of its own.
        kind = str(kind).replace("\r", " ").replace("\n", " ")
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")  # a browser never takes JSON or a picture for a page
        if "Cache-Control" not in (headers or {}):  # a picture says how long it may be kept; nothing else is
            self.send_header("Cache-Control", "no-store")
        if squeezed:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        for k, v in (headers or {}).items():
            self.send_header(k, str(v).replace("\r", " ").replace("\n", " "))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _tv_check(self, pk):
        """The six digits a device shows for its public key (0.97), or 400 when ``pk`` isn't one."""
        raw = public_key(pk if isinstance(pk, str) else "")
        if not raw:
            return self._error(HTTPStatus.BAD_REQUEST, "This isn't a Siansa device's code")
        return self._json({"check": check_number(raw)})

    def _page(self, name, headers=None):
        """One of the pages, with what a browser may do with it (web.HEADERS). Always sent fresh: it names its styles
        and script by what's in them, so those are the part a browser keeps."""
        return self._send(HTTPStatus.OK, SITE.page(name), "text/html; charset=utf-8", {**web.HEADERS, **(headers or {})})

    def _static(self, name):
        """A page's styles, script or icon (0.99). Open without signing in, as the sign-in page needs its own and
        there's nothing in them that isn't in the public source; found only by an exact name beats/web.py made."""
        found = SITE.file(name)
        if not found:
            return self._send(HTTPStatus.NOT_FOUND, b"", "text/plain", {"Cross-Origin-Resource-Policy": "same-origin"})
        return self._send(HTTPStatus.OK, found[0], found[1], web.FILE_HEADERS)

    def _stream(self, chunks, kind, headers=None):
        """An answer sent as it's made, in chunks (HTTP/1.1 chunked), so the first bytes go at once however long the
        whole takes: a proxy in front (nginx's 60 s) never waits for it, and nothing big is held in memory. Not gzipped:
        a phone's download manager saves what it's sent. A failure part-way is logged; the file then ends short."""
        self._kind = kind  # for the request log: its size isn't known until it's sent
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")  # nginx: pass it on as it comes
        for k, v in (headers or {}).items():
            self.send_header(k, str(v).replace("\r", " ").replace("\n", " "))
        if self.command == "HEAD":
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        sent = 0
        try:
            buffer = []
            size = 0
            last = 0.0  # the first piece goes at once; then every 256 KB, or every 2 s while it's slow to come
            for chunk in chunks:
                buffer.append(chunk)
                size += len(chunk)
                if size >= 256 * 1024 or time.monotonic() - last >= 2.0:
                    self._chunk(b"".join(buffer))
                    sent += size
                    buffer, size, last = [], 0, time.monotonic()
            if buffer:
                self._chunk(b"".join(buffer))
                sent += size
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
            _log.info("Sent %s as it was made: %.1f MB", self.path.split("?", 1)[0], sent / 1e6)
        except (BrokenPipeError, ConnectionResetError):
            _log.info("%s: the download stopped after %.1f MB (closed at the other end)", self.path.split("?", 1)[0], sent / 1e6)
            self.close_connection = True
        except Exception as e:  # noqa: BLE001 - the answer has begun: it can only end short, and say why in the log
            _log.error("%s failed after %.1f MB: %s", self.path.split("?", 1)[0], sent / 1e6, e)
            self.close_connection = True
        return None

    def _chunk(self, data):
        self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
        self.wfile.flush()

    def _json(self, value, status=HTTPStatus.OK):
        self._send(status, value)

    def _error(self, status, message):
        self._json({"error": message}, status)

    IMPORT_MOST = 2 * 1024 ** 3  # bytes: no export of a listening history comes near

    def _import_listens(self):
        """Takes an export file as the request's body (``?user=`` whose it is, ``?name=`` its name) and brings it in
        in the background."""
        import tempfile

        app, query = self.app, self._query()
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return self._error(HTTPStatus.BAD_REQUEST, "Choose a file: an export of Koito, Last.fm or ListenBrainz")
        if length > self.IMPORT_MOST:
            return self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "That file is too big")
        if app.listens.importing.get("running"):
            return self._error(HTTPStatus.CONFLICT, "A file is being brought in already")
        folder = os.path.join(app.config.data_dir, "tmp")
        os.makedirs(folder, exist_ok=True)
        handle, path = tempfile.mkstemp(prefix="listens-", dir=folder)
        try:
            with os.fdopen(handle, "wb") as out:
                left = length
                while left:
                    piece = self.rfile.read(min(left, 1 << 20))
                    if not piece:
                        break
                    out.write(piece)
                    left -= len(piece)
            if left:
                raise OSError("the file didn't arrive whole")
        except OSError as e:
            _remove(path)
            return self._error(HTTPStatus.BAD_REQUEST, f"The file couldn't be taken: {e}")
        user = (query.get("user") or [""])[0].strip()
        name = (query.get("name") or ["the file"])[0][:120]
        if not app.listens.start_import(path, user, name, done=lambda: _remove(path)):
            _remove(path)
            return self._error(HTTPStatus.CONFLICT, "A file is being brought in already")
        return self._json({"started": True, "importing": dict(app.listens.importing)})

    def _take_backup(self):
        """Keeps the request's body as a backup of an app (``?user=`` whose, ``?device=`` its id, ``?kind=`` phone or
        tv, ``?name=`` the device's name, ``?app=`` the app's version). Only a locked one: see :mod:`beats.backups`."""
        import tempfile

        app, query = self.app, self._query()

        def arg(name):
            return (query.get(name) or [""])[0].strip()
        length = int(self.headers.get("Content-Length") or 0)
        try:  # before any of it is read: a file that's too big, not locked or no device's isn't written here at all
            app.backups.check_whose(arg("device"), arg("kind") or "phone")
            head = self.rfile.read(len(backups_module.MAGIC)) if 0 < length <= backups_module.MOST else b""
            app.backups.check(head, length)
        except backups_module.BackupError as e:
            status = HTTPStatus.REQUEST_ENTITY_TOO_LARGE if length > backups_module.MOST else HTTPStatus.BAD_REQUEST
            self.close_connection = True  # the rest of what was sent is left unread
            return self._error(status, str(e))
        folder = os.path.join(app.config.data_dir, "tmp")
        os.makedirs(folder, exist_ok=True)
        handle, path = tempfile.mkstemp(prefix="backup-", dir=folder)
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(head)
                left = length - len(head)
                while left:
                    piece = self.rfile.read(min(left, 1 << 20))
                    if not piece:
                        break
                    out.write(piece)
                    left -= len(piece)
            if left:
                raise OSError("the backup didn't arrive whole")
            user = app.listens.who(arg("user") or app.default_listener())
            kept = app.backups.add(user, arg("device"), arg("kind") or "phone", arg("name"), arg("app"), path)
        except backups_module.BackupError as e:
            _remove(path)
            return self._error(HTTPStatus.BAD_REQUEST, str(e))
        except OSError as e:
            _remove(path)
            return self._error(HTTPStatus.BAD_REQUEST, f"The backup couldn't be kept: {e}")
        return self._json({"schema_version": api_v1.SCHEMA_VERSION, "backup": kept, "keep": backups_module.KEEP})

    def _body(self):
        """What a request sent, as a dict: empty when it sent nothing, something that isn't JSON, or JSON that isn't an
        object (a list, a word, a number), so every reader's ``.get`` holds and answers as it does for a missing value."""
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            body = json.loads(self.rfile.read(min(length, 1 << 20)) or b"{}")
        except ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    def _server(self, query):
        """The id of the server a request is about (``?server=``, its id or name; the default without it), or None
        after answering that there's no such server."""
        asked = (query.get("server") or [""])[0]
        found = self.app.servers.find(asked)
        if found is None:
            names = ", ".join(s["name"] for s in self.app.servers.all()) or "none"
            self._error(HTTPStatus.BAD_REQUEST, f"No server {asked} here (the servers: {names})")
        return found

    def _query(self):
        return urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}

    def _session(self):
        """The session token in this request's cookie, or None."""
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == SESSION_COOKIE:
                return value
        return None

    def _cookie(self, token):
        """The header that keeps (or with None forgets) the session in the browser: never read by scripts, never sent
        to another site."""
        return {"Set-Cookie": f"{SESSION_COOKIE}={token or ''}; Path=/; HttpOnly; SameSite=Strict; "
                              f"Max-Age={SESSION_SECONDS if token else 0}"}

    def _listenbrainz(self, method):
        """The ListenBrainz address (1.1, issue #274): ``1/validate-token`` and ``1/submit-listens``, answered in
        ListenBrainz's own shapes, with a listener's token instead of the page's password."""
        from .listenbrainz import MOST_BYTES, Failed

        call = self.path.split("?", 1)[0][len(LISTENBRAINZ_PREFIX):].strip("/")
        header, address = self.headers.get("Authorization", ""), self.client_address[0] if self.client_address else ""
        lb = self.app.listenbrainz
        try:
            if call in ("1/validate-token", "1/validate-token/") and method == "GET":
                return self._json(lb.validate(header, address))
            if call == "1/submit-listens" and method == "POST":
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                if length < 0 or length > MOST_BYTES:
                    # Its body isn't read, so the connection is closed after the answer: what's left of it would be
                    # read as the next request.
                    self.close_connection = True
                if length < 0:
                    raise Failed(400, "Content-Length must be a number")
                if length > MOST_BYTES:
                    raise Failed(413, f"The request is too big: {MOST_BYTES // 1024} KB at most")
                try:
                    body = json.loads(self.rfile.read(length) or b"null") if length else None
                except ValueError:
                    body = None
                return self._json(lb.submit(header, address, body, self.headers.get("User-Agent", "")))
            if call == "" and method == "GET":  # someone opening the address: what it is
                return self._json({"code": 200, "message": "Siansa Beats' ListenBrainz address: "
                                   "1/validate-token and 1/submit-listens, with Authorization: Token <token>."})
            raise Failed(404, f"Siansa Beats doesn't answer {call or 'this'}: only 1/validate-token and 1/submit-listens")
        except Failed as e:
            closing = {"Connection": "close"} if self.close_connection else None  # the client is told as well
            return self._send(HTTPStatus(e.code), {"code": e.code, "error": e.message}, headers=closing)
        except Exception:  # noqa: BLE001 - a tool gets ListenBrainz's shape, the log the reason
            _log.exception("A ListenBrainz call went wrong")
            return self._json({"code": 500, "error": "Something went wrong: see Siansa Beats' log"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _guard(self):
        if self._authorised():
            return True
        path = self.path.split("?", 1)[0]
        access = self.app.access()
        if not access.get("password") and not access.get("api_key"):
            through = self.headers.get("X-Forwarded-For", "").strip()
            _log.warning("Refused a request from outside the home network: Siansa Beats has no password yet (%s%s)",
                         self.client_address[0] if self.client_address else "?", f", for {through}" if through else "")
            if path.startswith("/api/"):
                self._send(HTTPStatus.FORBIDDEN, {"error": NO_PASSWORD_YET})
            else:
                self._send(HTTPStatus.FORBIDDEN, NO_PASSWORD_YET, "text/plain; charset=utf-8")
            return False
        if self.command in ("GET", "HEAD") and not path.startswith("/api/"):
            # A browser opening the page: the sign-in page (0.43), not the browser's own password box.
            self._page("signin")
            return False
        if getattr(self, "_limited", False):
            self._limited = False
            self._send(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Too many tries: wait a minute"})
        else:
            self._send(HTTPStatus.UNAUTHORIZED, {"error": "password or API key needed"})
        return False

    # ---- routes ----

    def do_HEAD(self):
        self.do_GET()

    def do_OPTIONS(self):  # a browser app asking whether it may call the OpenSubsonic side
        if rest.match(self.path):
            return self._send(HTTPStatus.NO_CONTENT, b"", "text/plain", {
                "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, POST, HEAD, OPTIONS",
                "Access-Control-Allow-Headers": self.headers.get("Access-Control-Request-Headers") or "*",
                "Access-Control-Max-Age": "86400"})
        return self._send(HTTPStatus.METHOD_NOT_ALLOWED, b"", "text/plain")

    def do_GET(self):
        # The OpenSubsonic side (0.70): the music server checks the login on every call, not this page's password.
        route = rest.match(self.path)
        if route:
            return self.app.rest.answer(self, route)
        if self.path == "/api/health":  # always open, for Docker's health check
            return self._json({"status": "ok", "version": __version__, "model": self.app.config.model,
                               "model_loaded": self.app.tracker_loaded()})
        static = STATIC_FILE.search(self.path.split("?", 1)[0])
        if static:
            return self._static(static.group(1))
        if self.path.split("?", 1)[0] == "/add-tv" and not self._from_home():
            return self._send(HTTPStatus.FORBIDDEN, "A TV is added only from your home network.", "text/plain; charset=utf-8")
        if self.path.split("?", 1)[0] == "/api/tv/claim":  # open: the TV has no key until it takes this one (0.96)
            return self._claim_tv()
        if self.path.startswith(LISTENBRAINZ_PREFIX):  # its own token, not the page's password (1.1)
            return self._listenbrainz("GET")
        if not self._guard():
            return
        path = self.path.split("?", 1)[0]
        query = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
        app = self.app
        try:
            if path == "/add-tv":  # a Siansa TV's QR code (0.96), once signed in
                return self._page("add_tv", {"Referrer-Policy": "no-referrer"})  # its address holds the TV's code
            if path == "/api/devices":
                used, by = getattr(app, "shared_key_seen", (None, ""))
                return self._json({"devices": app.devices.listed(),
                                   "shared": {"used": used, "by": by} if app.access().get("api_key") else None})
            if path == "/api/tv/check":  # as the POST below; kept for anything that still asks this way
                return self._tv_check((query.get("pk") or [""])[0])
            if path in ("/", "/index.html"):
                return self._page("page")
            if path == "/api/backups":  # the page's list (0.102): every listener's, so only for who's signed in here
                if not self._signed_in_here():
                    return self._error(HTTPStatus.FORBIDDEN, "Sign in on Siansa Beats' page to see every listener's backups")
                return self._json({"backups": app.backups.everyone(), "keep": backups_module.KEEP})
            if path == "/api/servers":
                return self._json({"servers": app.server_list(), "default": app.servers.default_id,
                                   "kinds": [{"id": k, "name": v} for k, v in KINDS.items()]})
            # Similar music: the server is named as the app names it.
            server = app.servers.find((query.get("server") or [""])[0]) or app.servers.default_id \
                if path.startswith("/api/v1/similar/") else self._server(query)
            if server is None:
                return None
            if path.startswith("/api/v1/") and api_v1.get(self, path, query, server):
                return None
            if path == "/api/listens":
                def number(name):
                    value = (query.get(name) or [""])[0]
                    return int(value) if value.isdigit() and int(value) else None
                user = (query.get("user") or [None])[0]
                month = number("month")
                if month is not None and not 1 <= month <= 12:
                    return self._error(HTTPStatus.BAD_REQUEST, "month is 1 to 12")
                return self._json(app.listening(user, number("year"), month, (query.get("tz") or [None])[0]))
            if path == "/api/ai":  # the AI service's settings, without its key
                return self._json(app.ai.settings())
            if path == "/api/mixes/settings":  # what goes into a listener's mixes (0.56): ?user=
                return self._json(app.mix_settings_of((query.get("user") or [None])[0]))
            if path == "/api/portal":  # the page's Portal (1.3): ?user=&tz=&range=
                from . import portal as portal_module

                stretch = (query.get("range") or [None])[0]
                if stretch and stretch not in portal_module.RANGES:
                    return self._error(HTTPStatus.BAD_REQUEST, "range: " + ", ".join(portal_module.RANGES))
                return self._json(app.portal_for((query.get("user") or [None])[0], (query.get("tz") or [None])[0], None, server, stretch))
            if path == "/api/mixes":  # the page's Mixes (0.53): ?user=&tz=&part=&days=
                return self._json(app.mixes_for((query.get("user") or [None])[0], (query.get("tz") or [None])[0], None, server,
                                                part=(query.get("part") or [None])[0], days=(query.get("days") or [None])[0]))
            if path == "/api/mixes/cover-samples":  # each cover style shown small, for the page to choose from (0.89)
                return self._json({"samples": {style: "data:image/jpeg;base64," + base64.b64encode(drawn).decode()
                                               for style, drawn in cover_module.samples().items() if drawn}})
            m = re.fullmatch(r"/api/mixes/cover/([^/]+)", path)
            if m:  # a kept mix's cover, drawn here (0.85): ?user=&size=&name=0 (without its name); v= only tells one look from the next
                size = (query.get("size") or ["300"])[0]
                drawn = app.mixes.cover((query.get("user") or [None])[0] or app.default_listener(), urllib.parse.unquote(m[1]),
                                        int(size) if size.isdigit() else 300, named=(query.get("name") or ["1"])[0] != "0")
                if drawn is None:
                    return self._send(HTTPStatus.NOT_FOUND, b"", "text/plain", {"Cache-Control": "private, max-age=600"})
                return self._send(HTTPStatus.OK, drawn, "image/jpeg", {"Cache-Control": "private, max-age=604800"})
            if path == "/api/listens/tokens":  # Listening › Settings › Other apps: the ListenBrainz tokens (1.1)
                if not self._signed_in_here():
                    return self._error(HTTPStatus.FORBIDDEN, "Sign in on Siansa Beats' page to see the tokens")
                return self._json({"tokens": app.listenbrainz.tokens(), "address": LISTENBRAINZ_PREFIX})
            if path == "/api/listens/import":
                return self._json(dict(app.listens.importing))
            if path == "/api/discover":  # Listening › Discover (0.91): ?user=&tz=
                return self._json(app.discover.answer((query.get("user") or [None])[0] or app.default_listener(),
                                                      (query.get("tz") or [None])[0] or app._listening_zone))
            if path == "/api/listens/profile":  # how a listener listens, all time (0.59): ?user=&tz=
                return self._json(app.listening_profile((query.get("user") or [None])[0], (query.get("tz") or [None])[0]))
            if path == "/api/listens/artist":  # one artist in a listener's history: its own page
                name = (query.get("name") or [""])[0].strip()
                if not name:
                    return self._error(HTTPStatus.BAD_REQUEST, "name needed: the artist")
                found = app.listening_artist((query.get("user") or [None])[0], name, (query.get("tz") or [None])[0])
                return self._json(found) if found else self._error(HTTPStatus.NOT_FOUND, f"No listens of {name}")
            m = re.fullmatch(r"/api/art/(cover|artist)/([^/]+)", path)
            if m:  # a song's cover, or its artist's picture, from the music server (kept here once fetched)
                size = (query.get("size") or ["300"])[0]
                found = app.art.get(m[1], _id(m[2]), int(size) if size.isdigit() else 300)
                if found is None:
                    return self._send(HTTPStatus.NOT_FOUND, b"", "text/plain", {"Cache-Control": "private, max-age=600"})
                return self._send(HTTPStatus.OK, found[0], found[1], {"Cache-Control": "private, max-age=604800"})
            if path == "/api/genres":
                return self._json({"styles": app.styles_status(server), "genres": app.genre_list(server),
                                   "about": app.about.status(), "rules": app.genre_rules()})
            if path == "/api/genres/rules":  # how songs get the genres the app browses (0.103)
                return self._json({"rules": app.genre_rules(), "defaults": genres_module.DEFAULT_RULES})
            if path == "/api/style/models":  # the style models to choose from, and the one in use (0.39)
                return self._json(app.style_models())
            if path == "/api/genre/about":
                name = (query.get("name") or [""])[0].strip()
                if not name:
                    return self._error(HTTPStatus.BAD_REQUEST, "name needed: the genre, as a tag (Trance)")
                return self._json(app.genre_about(name))
            if path == "/api/genre":
                name = (query.get("name") or [""])[0].strip()
                if not name:
                    return self._error(HTTPStatus.BAD_REQUEST, "name needed: the genre, as a tag (Trance)")
                try:
                    limit = max(1, min(2000, int((query.get("limit") or ["300"])[0])))
                except ValueError:
                    return self._error(HTTPStatus.BAD_REQUEST, "limit is a number")
                return self._json(app.genre_songs(name, limit, server))
            if path == "/api/loudness":
                return self._json(app.loudness_report(server))
            if path == "/api/beats/follow":  # Follow tempo changes (0.75, beats.casm): {"on"}
                return self._json({"on": app.follows_tempo()})
            if path == "/api/vocals":  # where the vocals are, for DJ blends (0.60): the finder's numbers and its setting
                return self._json(app.vocals.status(counts=app.vocal_counts()))
            if path == "/api/voice":  # the Voice and mood page (0.52)
                return self._json(app.voice(server))
            if path == "/api/voice/songs":  # the songs of one of its lines: ?line=&order=&limit=&offset=
                line, order = (query.get("line") or [""])[0], (query.get("order") or ["most"])[0]
                if line not in traits_module.LINES or order not in traits_module.ORDERS:
                    return self._error(HTTPStatus.BAD_REQUEST, "line: one of the page's lines (female, happy, ...); order: most, least or unsure")
                try:
                    limit = max(1, min(500, int((query.get("limit") or ["50"])[0])))
                    offset = max(0, int((query.get("offset") or ["0"])[0]))
                except ValueError:
                    return self._error(HTTPStatus.BAD_REQUEST, "limit and offset are numbers")
                return self._json(app.voice_songs(line, order, limit, offset, server))
            if path == "/api/status":
                return self._json(app.status(server))
            if path == "/api/log":
                def number(key, default):
                    try:
                        return max(0, int((query.get(key) or [default])[0]))
                    except ValueError:
                        return default
                least = (query.get("level") or ["debug"])[0]
                return self._json({"level": log.level(), "lines": log.lines(number("after", 0), min(number("limit", 300), 5000), least,
                                                                              analysis=query.get("analysis") == ["1"])})
            if path == "/api/log/download":
                stamp = time.strftime("%Y%m%d-%H%M")
                return self._send(HTTPStatus.OK, log.text(), "text/plain; charset=utf-8",
                                  {"Content-Disposition": f'attachment; filename="siansa-beats-{stamp}.log"'})
            if path == "/api/debug":
                stamp = time.strftime("%Y%m%d-%H%M")
                return self._send(HTTPStatus.OK, json.dumps(app.debug_report(), indent=1, default=str), "application/json",
                                  {"Content-Disposition": f'attachment; filename="siansa-beats-debug-{stamp}.json"'})
            if path == "/api/libraries":
                return self._json(app.libraries(server))
            if path == "/api/clean/preview":  # what could go (0.40): nothing is removed by looking
                try:
                    return self._json(app.cleaner.preview(server))
                except ServerError as e:
                    return self._error(HTTPStatus.BAD_GATEWAY, str(e))
            if path == "/api/analysis/checks":  # the last report (0.40)
                return self._json(app.store.setting("last_checks") or {"checks": [], "ok": None})
            if path == "/api/bad-blends":
                return self._json(app.store.bad_blends())
            if path == "/api/failed/export":
                body = json.dumps(app.failed_export(server), indent=1).encode()
                return self._send(HTTPStatus.OK, body, "application/json",
                                  {"Content-Disposition": 'attachment; filename="siansa-beats-failed.json"'})
            if path == "/api/bad-blends/export":
                body = json.dumps(app.bad_blends_export()).encode()
                return self._send(HTTPStatus.OK, body, "application/json",
                                  {"Content-Disposition": 'attachment; filename="siansa-bad-blends.json"'})
            find, show = (query.get("find") or [""])[0], (query.get("show") or ["all"])[0]
            if path == "/api/songs":
                try:
                    limit = int((query.get("limit") or ["0"])[0] or 0)
                except ValueError:
                    return self._error(HTTPStatus.BAD_REQUEST, "limit is a number")
                one = lambda name: (query.get(name) or [None])[0]  # noqa: E731
                return self._json(app.songs(find, show, limit or None, server, one("letter"), one("artist"), one("album")))
            if path == "/api/browse":  # the artists or albums, a page at a time (0.84)
                one = lambda name: (query.get(name) or [None])[0]  # noqa: E731
                try:
                    limit, offset = int(one("limit") or 25), int(one("offset") or 0)
                except ValueError:
                    return self._error(HTTPStatus.BAD_REQUEST, "limit and offset are numbers")
                if one("kind") not in ("artists", "albums"):
                    return self._error(HTTPStatus.BAD_REQUEST, "kind is artists or albums")
                return self._json(app.browse(one("kind"), one("letter"), find, one("look") == "1", one("artist"),
                                             server, max(1, min(limit, 200)), max(0, offset)))
            if path == "/api/grids":
                ids = [i for i in dict.fromkeys(p.strip() for p in (query.get("ids") or [""])[0].split(",")) if i]
                if len(ids) > 2000:
                    return self._error(HTTPStatus.BAD_REQUEST, "at most 2000 ids at a time")
                here = app.store.resolve(ids, server)
                found = app.store.ends(here.values(), app.config.model)
                return self._json({"version": __version__,
                                   "grids": [{"track_id": i, **found[here[i]]} for i in ids if here.get(i) in found],
                                   "missing": [i for i in ids if here.get(i) not in found]})
            if path == "/api/export.json":
                # Streamed, a song at a time (0.50.2: a download through a proxy failed):
                # every song's beats and levels came to a file too big to make before the first byte, so
                # a proxy in front gave up waiting (a small error page, saved as "export.html").
                return self._stream(app.export_chunks(find, show, server), "application/json",
                                    {"Content-Disposition": 'attachment; filename="siansa-beats-data.json"'})
            if path == "/api/export.csv":
                return self._send(HTTPStatus.OK, app.csv(find, show, server), "text/csv; charset=utf-8",
                                  {"Content-Disposition": 'attachment; filename="siansa-beats.csv"'})
            m = re.fullmatch(r"/api/songs/([^/]+)", path)
            if m:
                song = app.song(_id(m[1]))
                return self._json(song) if song else self._error(HTTPStatus.NOT_FOUND, "no such song")
            m = re.fullmatch(r"/api/beats/([^/]+)", path)
            if m:
                beats = app.beats(_id(m[1]))
                return self._json(beats) if beats else self._error(HTTPStatus.NOT_FOUND, "not analysed")
            m = re.fullmatch(r"/api/audio/([^/]+)", path)
            if m:
                return self._audio(_id(m[1]))
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        except SubsonicError as e:
            return self._error(HTTPStatus.BAD_GATEWAY, str(e))

    def do_POST(self):
        route = rest.match(self.path)
        if route:
            return self.app.rest.answer(self, route)
        path = self.path.split("?", 1)[0]
        if path == "/api/signin":  # open: it's how a browser gets in
            if not self.app.access().get("password"):
                return self._json({"signed_in": True})
            try:
                token = self.app.sign_in(self._body().get("password"), self.client_address[0])
            except PermissionError as e:
                return self._error(HTTPStatus.TOO_MANY_REQUESTS, str(e))
            if not token:
                return self._error(HTTPStatus.UNAUTHORIZED, "That's not the password")
            return self._send(HTTPStatus.OK, {"signed_in": True}, headers=self._cookie(token))
        if path == "/api/tv/claimed":  # open: the TV saying it has its key (0.96)
            return self._tv_claimed()
        if path.startswith(LISTENBRAINZ_PREFIX):  # its own token, not the page's password (1.1)
            return self._listenbrainz("POST")
        if path == "/api/signout":
            self.app.end_session(self._session() or "none")
            return self._send(HTTPStatus.OK, {"signed_in": False}, headers=self._cookie(None))
        if not self._guard():
            return
        if path == "/api/listens/import":  # a file, as it is: it can be far bigger than any other request
            return self._import_listens()
        if path == "/api/v1/backups":  # an app's backup, locked on the device (0.102): a file too, kept as it comes
            return self._take_backup()
        app, body = self.app, self._body()
        try:
            if path.startswith("/api/servers"):
                return self._servers_post(path, body)
            if path == "/api/style/model":  # the style model to hear genres with (0.39): {"model": "effnet" | "maest"}
                try:
                    doubted = app.choose_style_model(str(body.get("model") or ""))
                except ValueError as e:
                    return self._error(HTTPStatus.BAD_REQUEST, str(e))
                return self._json({"doubted": doubted, **app.style_models()})
            if path == "/api/genres/rules":  # {"top", "other", "tag": 0..1, "tags": bool}, any of them (0.103)
                return self._json({"rules": app.set_genre_rules(body), "defaults": genres_module.DEFAULT_RULES})
            if path == "/api/beats/follow":  # {"on": bool}: Follow tempo changes (0.75, beats.casm)
                app.set_follow_tempo(bool(body.get("on")))
                return self._json({"on": app.follows_tempo()})
            if path == "/api/vocals":  # {"only_sung": bool}: separate only the songs the voice model calls sung (0.60)
                if "on" in body:  # {"on": bool}: find vocals at all (0.61; off until switched on, as it's slow)
                    if body["on"] and not app.vocals.available:
                        return self._error(HTTPStatus.CONFLICT, "This image has no vocal separation model.")
                    app.vocals.set_on(bool(body["on"]))
                    app.store.event("Vocals for DJ blends: " + ("switched on: vocals are found when nothing else is analysed"
                                                              if body["on"] else "switched off: the vocals found stay in use"))
                if "alone" in body:  # {"alone": true}: Only vocals (0.60.2): the rest pauses until every song's vocals are found
                    if body["alone"] and not app.vocals.available:
                        return self._error(HTTPStatus.CONFLICT, "This image has no vocal separation model.")
                    if body["alone"] and not app.vocals.on():
                        return self._error(HTTPStatus.CONFLICT, "Switch on Find vocals first, under Settings › Analysis.")
                    if body["alone"]:
                        app.worker.pause(True)
                        app.store.event("Only vocals: the rest of the analysis waits until every song's vocals are found")
                    app.vocals.run_alone(bool(body["alone"]))
                    if not body["alone"]:
                        app.worker.pause(False)
                if "only_sung" in body:
                    app.vocals.set_only_sung(bool(body.get("only_sung")))
                    app.store.event("Vocals for DJ blends: " + ("only songs with vocals are separated" if body.get("only_sung")
                                                              else "every song is separated"))
                return self._json(app.vocals.status(fresh=True))
            if path == "/api/ai":  # the AI service that names the mixes (0.54): {on, provider, address, model, key}
                from .ai import AiError
                try:
                    return self._json(app.ai.save(body.get("on"), body.get("provider"), body.get("address"), body.get("model"), body.get("key")))
                except AiError as e:
                    return self._error(HTTPStatus.BAD_REQUEST, str(e))
            if path == "/api/mixes/settings":  # {"user", "settings": {…}}: changes what goes into their mixes (0.56)
                try:
                    return self._json(app.set_mix_settings(body.get("user"), body.get("settings")))
                except ValueError as e:
                    return self._error(HTTPStatus.BAD_REQUEST, str(e))
            if path == "/api/discover/again":  # {"user"}: Discover worked out again now (0.91)
                user = app.discover.asked(body.get("user") or app.default_listener())
                return self._json({"user": user, "started": app.discover.start(user)})
            if path == "/api/discover/hide":  # {"user", "name"}: an artist that isn't for them (0.91)
                app.discover.hide(body.get("user") or app.default_listener(), str(body.get("name") or "").strip())
                return self._json({"ok": True})
            if path == "/api/mixes/again":  # {"user"}: their mixes made again now, picked anew (0.60.4)
                return self._json(app.mixes_again(body.get("user"), body.get("tz")))
            if path == "/api/mixes/keep":  # {"days"}: how long the mixes given out are kept (0.55)
                try:
                    return self._json({"keep_days": app.mixes.set_keep_days(body.get("days"))})
                except (TypeError, ValueError):
                    return self._error(HTTPStatus.BAD_REQUEST, "days is a number: 1 to 90")
            if path == "/api/ai/test":  # a short call with what's typed, before it's saved
                return self._json(app.ai.test(**{k: body.get(k) for k in ("provider", "address", "model", "key")}))
            if path == "/api/listens/lastfm":  # on to Last.fm, with the listener's own API account
                from .listens import LastFmError
                user = str(body.get("user") or "")
                try:
                    if body.get("disconnect"):
                        app.listens.disconnect_lastfm(user)
                        return self._json(app.listens.lastfm_status(user))
                    if "paused" in body:  # switched off or on again, still connected (0.92)
                        app.listens.pause_lastfm(user, bool(body.get("paused")))
                        return self._json(app.listens.lastfm_status(app.listens.who(user)))
                    return self._json(app.listens.connect_lastfm(user, body.get("api_key"), body.get("secret"),
                                                                 body.get("name"), body.get("password")))
                except ValueError as e:
                    return self._error(HTTPStatus.BAD_REQUEST, str(e))
                except LastFmError as e:
                    return self._error(HTTPStatus.BAD_GATEWAY, str(e))
            if path == "/api/listens/memory":  # {"minutes"}: how long listens stay in memory after they were asked for
                if not app.listens.set_memory(body.get("minutes")):
                    return self._error(HTTPStatus.BAD_REQUEST, "minutes needed: 0 (not kept), 30, 240 or -1 (always)")
                return self._json(app.listens.memory())
            if path == "/api/listens/rename":  # {"from", "to"}: one listener's listens become another's
                if "from" not in body or not str(body.get("to") or "").strip():
                    return self._error(HTTPStatus.BAD_REQUEST, "from and to needed: whose listens, and whose they become")
                moved = app.listens.rename(body["from"], body["to"])
                app.listenbrainz.rename(body["from"], app.listens.who(body["to"]))  # their tokens go with them
                return self._json({"moved": moved})
            if path == "/api/listens/tokens":  # {"user"}: a new ListenBrainz token for a listener, shown once (1.1)
                if not self._signed_in_here():
                    return self._error(HTTPStatus.FORBIDDEN, "Sign in on Siansa Beats' page to make a token")
                if not isinstance(body.get("user"), str):
                    return self._error(HTTPStatus.BAD_REQUEST, "user needed: whose listens the token sends")
                return self._json(app.listenbrainz.make(body["user"]))
            if path == "/api/listens/remove":  # a listener's listens from one source (a file brought in by mistake)
                if "user" not in body or body.get("source") not in ("koito", "lastfm", "listenbrainz", "siansa", "opensubsonic", "scrobbler", "all"):
                    return self._error(HTTPStatus.BAD_REQUEST, "user and source needed: koito, lastfm, listenbrainz, siansa, opensubsonic, scrobbler or all")
                gone = app.listens.remove(str(body["user"]), None if body["source"] == "all" else body["source"])
                app.store.event(f"Removed {gone} listens of {body['user'] or 'the listener'} ({body['source']})")
                return self._json({"removed": gone})
            if path == "/api/access/password":
                try:
                    app.set_password(body.get("password"))
                except ValueError as e:
                    return self._error(HTTPStatus.BAD_REQUEST, str(e))
                # This browser stays signed in with the new password; every other one signs in again. With the
                # password taken away there's nothing to be signed in to: no session is made.
                has = bool(app.access().get("password"))
                return self._send(HTTPStatus.OK, {"password": has}, headers=self._cookie(app.new_session() if has else None))
            if path == "/api/access/key":  # a named key for an app, listed with the devices (0.97); said this once
                if not app.access().get("password"):
                    return self._error(HTTPStatus.BAD_REQUEST, "Set the page's password first: a key is for a page that asks for one")
                if not self._signed_in_here():
                    return self._error(HTTPStatus.FORBIDDEN, "Sign in on Siansa Beats' page to make a key")
                device_id, key = app.devices.add(str(body.get("name") or ""), "app")
                return self._json({"key": key, "id": device_id})
            if path == "/api/tv/add":  # a Siansa TV from its QR code (0.96)
                return self._add_tv(body)
            if path == "/api/tv/check":  # the six digits the device shows, for the page to show beside them (0.97)
                return self._tv_check(body.get("pk"))
            server = self._server(self._query())
            if server is None:
                return None
            if path == "/api/libraries":
                ids = body.get("ids")
                if not isinstance(ids, list):
                    return self._error(HTTPStatus.BAD_REQUEST, 'ids needed: a list of library ids ([] for none)')
                try:
                    # The page's: chosen now, read in a thread whose progress the status shows (0.24.1).
                    return self._json(app.worker.choose(ids, server, background=bool(body.get("background")),
                                                        skips=body.get("skips")))
                except ValueError as e:
                    return self._error(HTTPStatus.BAD_REQUEST, str(e))
            if path.startswith("/api/v1/") and api_v1.post(self, path, body, server):
                return None
            if path == "/api/bad-blends":
                answer, problem = api_v1.add_bad_blend(app, body, server)
                return self._error(HTTPStatus.BAD_REQUEST, problem) if problem else self._json(answer)
            if path == "/api/genres/about/fetch":
                return self._json(app.about.fetch_all())
            if path == "/api/analysis/start":
                ids = body.get("ids")
                if not isinstance(ids, list):
                    return self._error(HTTPStatus.BAD_REQUEST, 'ids needed: a list of library ids ([] for none)')
                return self._json(app.start_analysis(ids, server, body.get("skips")))
            if path == "/api/clean":
                try:
                    return self._json(app.cleaner.apply(server, body.get("token"), body.get("groups"), body.get("without_copy") is True))
                except ValueError as e:
                    return self._error(HTTPStatus.CONFLICT, str(e))
            if path == "/api/libraries/read":
                if body.get("background"):
                    return self._json(app.worker.read_in_background(every=True))
                return self._json(app.worker.read_libraries())
            if path == "/api/analyse-all":
                queued = sum(app.store.queue(song_id, force=True) for song_id in app.store.song_ids())
                app.store.event(f"Analysing every song again: {queued} queued", analysis=True)
                app.worker.wake()
                return self._json({"queued": queued})
            if path == "/api/analyse-again":  # one kind of analysis again, for every song (0.45): {"what"}
                what = str(body.get("what") or "")
                if what not in AGAIN:
                    return self._error(HTTPStatus.BAD_REQUEST, "what needed: " + ", ".join(AGAIN))
                if what == "beats":
                    songs = sum(app.store.queue(song_id, force=True) for song_id in app.store.song_ids())
                elif what == "vocals":
                    songs = app.store.vocals_again()
                    app.vocals.wake()
                else:
                    songs = {"loudness": app.store.measure_again, "sound": app.store.sound_again, "genres": app.store.styles_again}[what]()
                app.store.event(f"{AGAIN[what]} again for every song: {songs} songs", analysis=True)
                if app.worker.paused:
                    app.worker.pause(False)  # asked for now: a paused service would leave it waiting unseen
                app.worker.wake()
                return self._json({"what": what, "songs": songs})
            if path == "/api/log/level":
                if str(body.get("level") or "").lower() not in ("debug", "info"):
                    return self._error(HTTPStatus.BAD_REQUEST, 'level needed: "debug" or "info"')
                name = log.set_level(body["level"])
                app.store.set_setting("log_level", name)
                app.store.event("Debug details on: the log says every step" if name == "debug" else "Debug details off")
                return self._json({"level": name})
            if path in ("/api/pause", "/api/resume"):
                app.vocals.run_alone(False)  # Pause stops Only vocals too; Carry on brings the rest back
                app.worker.pause(path == "/api/pause")
                return self._json({"paused": app.worker.paused})
            m = re.fullmatch(r"/api/songs/([^/]+)/marks", path)
            if m:
                song_id = _id(m[1])
                if not app.store.song(song_id):
                    return self._error(HTTPStatus.NOT_FOUND, "no such song")
                try:
                    seconds = float(body.get("seconds"))
                except (TypeError, ValueError):
                    return self._error(HTTPStatus.BAD_REQUEST, "seconds needed")
                if not 0 <= seconds < 24 * 3600:
                    return self._error(HTTPStatus.BAD_REQUEST, "seconds out of range")
                return self._json({"id": app.store.add_mark(song_id, seconds), "marks": app.store.marks(song_id)})
            m = re.fullmatch(r"/api/bad-blends/(\d+)/analyse", path)
            if m:  # both songs of a bad blend analysed again (0.48.0), for a grid the app heard off its kicks
                blend = app.store.bad_blend(int(m[1]))
                if not blend:
                    return self._error(HTTPStatus.NOT_FOUND, "no such bad blend")
                songs = [i for i in dict.fromkeys((blend["from_id"], blend["to_id"])) if app.store.song(i)]
                queued = sum(app.store.queue(i, force=True) for i in songs)
                app.store.event(f"Bad blend {blend['id']}: its {len(songs)} songs analysed again ({queued} queued)")
                if app.worker.paused:
                    app.worker.pause(False)  # asked for now: a paused service would leave it waiting unseen
                app.worker.wake()
                return self._json({"queued": queued, "songs": songs})
            m = re.fullmatch(r"/api/songs/([^/]+)/analyse", path)
            if m:
                song_id = _id(m[1])
                if not app.store.song(song_id):
                    return self._error(HTTPStatus.NOT_FOUND, "no such song")
                queued = app.store.queue(song_id, force=True)
                app.worker.wake()
                return self._json({"queued": queued})
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        except SubsonicError as e:
            return self._error(HTTPStatus.BAD_GATEWAY, str(e))

    def _servers_post(self, path, body):
        """Adds, tests or changes a music server, or makes one the default. A server is only kept once it answers and
        takes the login; what went wrong is said in plain words, never with the password."""
        app = self.app
        fields = {k: body.get(k) for k in ("name", "url", "user", "password", "api_key")}
        try:
            if path == "/api/servers/offers":  # whether the address signs in with API keys: the form asks, to show the right boxes
                kind, url = app.servers._place(body.get("kind"), fields["url"])
                return self._json({"api_key": kind == "navidrome" and bool(app.servers.offers(url, wait=True))})
            if path == "/api/servers/test":
                return self._json(app.servers.test(str(body.get("kind") or "").lower(), str(fields["url"] or "").strip().rstrip("/"),
                                                   str(fields["user"] or "").strip(), fields["password"] or "",
                                                   api_key=fields["api_key"] or ""))
            if path == "/api/servers":
                added = app.servers.add(body.get("kind"), **fields)
                app.store.event(f"Music server added: {added['name']} ({KINDS[added['kind']]}, user {added['user']})")
                return self._json(added)
            m = re.fullmatch(r"/api/servers/([^/]+)(/default)?", path)
            if not m:
                return self._error(HTTPStatus.NOT_FOUND, "not found")
            server_id = _id(m[1])
            if m[2]:
                app.servers.set_default(server_id)
                app.store.event(f"The default music server is now {app.servers.get(server_id)['name']}")
                return self._json({"default": server_id})
            changed = app.servers.update(server_id, **fields)
            app.store.event(f"Music server changed: {changed['name']}")
            return self._json(changed)
        except KeyError:
            return self._error(HTTPStatus.NOT_FOUND, "no such server")
        except ValueError as e:
            _log.warning("%s: %s", "Testing a server" if path.endswith("/test") else "A server change", e)
            return self._error(HTTPStatus.BAD_REQUEST, str(e))
        except ServerError as e:
            # Said in the log too (0.24.1: a failed test said only "-> 502"); never with the password.
            _log.warning("%s %s at %s as %s: %s", "Testing" if path.endswith("/test") else "Signing in to",
                         KINDS.get(str(body.get("kind") or "").lower(), "the server"), body.get("url") or "its address",
                         body.get("user") or "its user", e)
            return self._error(HTTPStatus.BAD_GATEWAY, str(e))

    def _add_tv(self, body):
        """Adds a Siansa device from its code (0.96, 0.97): a key of its own, encrypted to the device's public key, kept
        for it to take (:meth:`_claim_tv`). Only from the home network and only signed in on this page. Siansa Beats
        connects to nothing: the device comes for it."""
        if not self._from_home():
            return self._error(HTTPStatus.FORBIDDEN, "A device is added only from your home network")
        kind = "phone" if body.get("kind") == "phone" else "tv"
        signed_in = self._signed_in_here()
        phone = None if signed_in else self._phone_adding(kind)
        if not signed_in and phone is None:
            return self._error(HTTPStatus.FORBIDDEN, "Sign in on Siansa Beats' page first")
        code, raw = claim_code(body.get("code")), public_key(body.get("pk"))
        if not code or not raw:
            return self._error(HTTPStatus.BAD_REQUEST, "This isn't a Siansa device's code: open it again from the device")
        if self.app.devices.waiting(code):  # added already: a second key would never be taken (Gitar's review of #240)
            return self._error(HTTPStatus.CONFLICT, "It's added already: it picks up its key in a few seconds")
        device_id, key = self.app.devices.add(str(body.get("name") or ""), kind, added_by=phone)
        name = next(d["name"] for d in self.app.devices.listed() if d["id"] == device_id)
        self.app.devices.offer(code, seal_for(raw, {"id": device_id, "key": key, "name": name}), device_id)
        _log.info("A %s was added from its code (%s)%s; it takes its key next", kind, device_id,
                  f" by the phone {phone}" if phone else "")
        return self._json({"added": device_id, "name": name})

    def _phone_adding(self, kind):
        """The id of the phone whose own key this request carries, when it may add a device (0.98): a phone adding a
        TV it was set up from. None for anything else: an app's key, a TV's key, the shared key, or a phone adding a
        phone."""
        header = self.headers.get("Authorization", "")
        if kind != "tv" or not header.startswith("Bearer "):
            return None
        device = self.app.devices.find(header[7:].strip())
        return device if device and self.app.devices.kind_of(device) == "phone" else None

    def _claim_tv(self):
        """The device taking its key (0.96): encrypted to its public key, so no good to anyone else."""
        if not self._from_home():
            return self._error(HTTPStatus.FORBIDDEN, "Only from your home network")
        query = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
        code = claim_code((query.get("code") or [""])[0])
        if not code:
            return self._error(HTTPStatus.BAD_REQUEST, "code needed")
        sealed = self.app.devices.claim(code)
        return self._json(sealed if sealed else {"waiting": True})

    def _tv_claimed(self):
        """The device saying it has its key, with that key (0.97): only it can, so it isn't removed after ten minutes."""
        if not self._from_home():
            return self._error(HTTPStatus.FORBIDDEN, "Only from your home network")
        code = claim_code(self._body().get("code"))
        header = self.headers.get("Authorization", "")
        given = header[7:].strip() if header.startswith("Bearer ") else ""
        if not code:
            return self._error(HTTPStatus.BAD_REQUEST, "code needed")
        if not self.app.devices.confirm(code, given):
            return self._error(HTTPStatus.NOT_FOUND, "No key of this device's is waiting: add it again")
        _log.info("A device took its key")
        return self._json({"claimed": True})

    def do_DELETE(self):
        if not self._guard():
            return
        path = self.path.split("?", 1)[0]
        if path == "/api/access/password":
            self.app.set_password("")
            return self._json({"password": False})
        if path == "/api/access/key":
            self.app.remove_api_key()
            return self._json({"api_key": False})
        if path == "/api/v1/backups":  # ?user=&id=: one of a listener's backups let go (0.102)
            query = self._query()
            user = self.app.listens.who((query.get("user") or [""])[0].strip() or self.app.default_listener())
            if not self.app.backups.remove(user, (query.get("id") or [""])[0].strip()):
                return self._error(HTTPStatus.NOT_FOUND, "No such backup")
            return self._json({"schema_version": api_v1.SCHEMA_VERSION, "backups": self.app.backups.list(user)})
        m = re.fullmatch(r"/api/listens/tokens/([0-9a-f]{1,24})", path)
        if m:  # a ListenBrainz token taken back (1.1): the tool using it can't send any more
            if not self._signed_in_here():
                return self._error(HTTPStatus.FORBIDDEN, "Sign in on Siansa Beats' page to remove a token")
            if not self.app.listenbrainz.remove(m[1]):
                return self._error(HTTPStatus.NOT_FOUND, "No such token")
            return self._json({"tokens": self.app.listenbrainz.tokens()})
        m = re.fullmatch(r"/api/backups/([0-9a-f-]{1,24})", path)
        if m:  # the page's Remove (0.102): ?user= as the list said it, the empty name too, never read as someone else
            if not self._signed_in_here():
                return self._error(HTTPStatus.FORBIDDEN, "Sign in on Siansa Beats' page to remove a listener's backup")
            if not self.app.backups.remove((self._query().get("user") or [""])[0], m[1]):
                return self._error(HTTPStatus.NOT_FOUND, "No such backup")
            return self._json({"removed": m[1]})
        m = re.fullmatch(r"/api/devices/([0-9a-f]{1,16})", path)
        if m:  # a TV taken away (0.96): its key stops working
            if not self._signed_in_here():
                return self._error(HTTPStatus.FORBIDDEN, "Sign in on Siansa Beats' page to remove a TV")
            if not self.app.devices.remove(m[1]):
                return self._error(HTTPStatus.NOT_FOUND, "No such TV")
            return self._json({"removed": m[1]})
        m = re.fullmatch(r"/api/servers/([^/]+)", path)
        if m:
            server_id = _id(m[1])
            try:
                name = (self.app.servers.get(server_id) or {}).get("name")
                removed = self.app.servers.remove(server_id)
            except KeyError:
                return self._error(HTTPStatus.NOT_FOUND, "no such server")
            except ValueError as e:
                return self._error(HTTPStatus.CONFLICT, str(e))
            self.app.store.event(f"Music server removed: {name} (and the {removed} songs' links to it)")
            return self._json({"removed": removed})
        server = self._server(self._query())
        if server is None:
            return None
        if path == "/api/bad-blends":
            removed = self.app.store.clear_bad_blends()
            _log.info("Bad blends cleared: %d taken away", removed)
            return self._json({"removed": removed})
        m = re.fullmatch(r"/api/bad-blends/(\d+)", path)
        if m:
            if not self.app.store.remove_bad_blend(int(m[1])):
                return self._error(HTTPStatus.NOT_FOUND, "no such bad blend")
            return self._json({"removed": True})
        m = re.fullmatch(r"/api/libraries/([^/]+)/songs", path)
        if m:
            try:
                return self._json({"removed": self.app.worker.remove_library(_id(m[1]), server)})
            except ValueError as e:
                return self._error(HTTPStatus.CONFLICT, str(e))
            except SubsonicError as e:
                return self._error(HTTPStatus.BAD_GATEWAY, str(e))
        m = re.fullmatch(r"/api/songs/([^/]+)/marks/(\d+)", path)
        if m:
            removed = self.app.store.remove_mark(_id(m[1]), int(m[2]))
            return self._json({"removed": removed, "marks": self.app.store.marks(_id(m[1]))})
        m = re.fullmatch(r"/api/songs/([^/]+)", path)
        if not m:
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        self.app.store.remove(_id(m[1]))
        return self._json({"removed": True})

    def _audio(self, song_id):
        """The song for the page's player, from a server that has it (Navidrome's MP3, which every browser plays; Emby's
        and Jellyfin's own file), passed through with seeking (Range) kept."""
        if not self.app.store.song(song_id):
            return self._error(HTTPStatus.NOT_FOUND, "no such song")
        upstream, problem = None, None
        for server, item_id in self.app.store.where(song_id) or [(MAIN, song_id)]:
            client = self.app.servers.client(server)
            try:
                upstream = client.audio(item_id, self.headers.get("Range"))
                break
            except urllib.error.HTTPError as e:
                problem = problem or (e.code, f"{client.label} didn't send the song")
            except (urllib.error.URLError, OSError) as e:
                problem = problem or (HTTPStatus.BAD_GATEWAY, f"{client.label}: {getattr(e, 'reason', e)}")
        if upstream is None:
            return self._error(*problem)
        with upstream:
            self._size, self._kind = _length(upstream), upstream.headers.get("Content-Type", "")  # the request log
            self.send_response(upstream.status)
            for name in PASSTHROUGH:
                if upstream.headers.get(name):
                    self.send_header(name, upstream.headers[name])
            if not upstream.headers.get("Content-Length"):
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                while chunk := upstream.read(1 << 16):
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the listener moved on (seeking)


def _id(text):
    import urllib.parse

    return urllib.parse.unquote(text)


class _Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):  # a request that broke: the traceback goes to the log
        import sys

        who = client_address[0] if client_address else "?"
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, TimeoutError)):
            # The other end stopped listening (a health check that gave up, a page closed): nothing broke here.
            _log.debug("%s left before its answer was sent: %s", who, sys.exc_info()[1])
            return
        _log.exception("A request from %s went wrong", who)


def make_server(app, host="0.0.0.0", port=None):
    handler = type("BoundHandler", (Handler,), {"app": app})
    server = _Server((host, app.config.port if port is None else port), handler)
    server.daemon_threads = True
    return server


def main():
    config = Config()
    log.setup(config.log_level)
    # A thread that dies says why in the log, not only on a console nobody reads.
    threading.excepthook = lambda a: _log.error("The thread %s stopped", a.thread.name if a.thread else "?",
                                                exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    _log.info("Siansa Beats %s starting: model %s, device %s, data in %s", __version__, config.model, config.device,
              config.data_dir)
    app = App(config)
    chosen = app.store.setting("log_level")  # the page's switch wins over LOG_LEVEL
    if chosen:
        log.set_level(chosen)
    _log.info("Log level %s (%s)", log.level(), "chosen on the page" if chosen else "LOG_LEVEL")
    app.worker.start()
    app.vocals.start()
    app.about.start()
    app.mind_memory_every_minute()
    app.relay_now_and_then()
    app.store.event(f"Started: model {config.model}, device {config.device}"
                    f"{' (half precision on a GPU)' if config.float16 else ''}")
    if not app.servers.all():
        app.store.event("No music server is set up: set NAVIDROME_URL, NAVIDROME_USER and NAVIDROME_PASSWORD, or add "
                        "one on the page (Settings › Servers)", "error")
    for server in app.servers.all():
        try:
            info = app.servers.client(server["id"]).ping()
            app.store.event(f"{server['name']} answers ({info.get('type') or 'server'} {info.get('version') or ''})".strip())
        except SubsonicError as e:
            app.store.event(f"{server['name']} doesn't answer: {e}", "error")
    def background():  # after the page is up: a big library takes minutes
        try:
            app.worker.regrid()
        except Exception:
            _log.exception("Working out older results again went wrong")
        try:  # the page's first numbers, ready before anyone opens it (0.35.1)
            started = time.monotonic()
            app.status()
            app.genre_list()
            # And what else the page asks for as it opens (0.101.2: the artist list 2.2 s, the style
            # models 1.0 s, the cover samples 1.1 s at the first look).
            app.browse("artists")
            app.browse("albums")
            app.style_models()
            cover_module.samples()
            app.libraries()
            _log.info("The page's numbers are ready (%.1fs)", time.monotonic() - started)
        except Exception:
            _log.exception("Getting the page's numbers ready went wrong")
        try:  # how energetic each song is (0.35): the whole library, once, from the sound already kept
            scored = app.arousal.catch_up()
            if scored:
                app.store.event(f"Worked out how energetic {scored} songs are, from the sound kept for each (no song was read again)")
        except Exception:
            _log.exception("Working out how energetic the songs are went wrong")
        try:  # sung or not, whose voice, moods, danceable (0.51): the whole library, once, from the sound already kept
            scored = app.traits.catch_up()
            if scored:
                c = app.traits.count()
                app.store.event(f"Worked out the voice, moods and danceability of {scored} songs from the sound kept for each "
                                f"(no song was read again): {c['sung']} sung ({c['female']} by a woman, {c['male']} by a man), "
                                f"{c['danceable']} danceable, {c['happy']} happy, {c['sad']} sad, {c['relaxed']} relaxed, "
                                f"{c['party']} party, {c['aggressive']} aggressive, {c['acoustic']} acoustic")
        except Exception:
            _log.exception("Working out the songs' voices and moods went wrong")
        try:  # genres are the sound's alone from 0.28: the ones voted with the tags go
            gone = app.store.drop_votes()
            if gone:
                app.store.event(f"Genres now come from each song's sound alone: removed {gone} genres voted with the tags")
            compared = app.worker.compare_with_tags()
            report = app.worker.genre_report or {}
            if compared and report.get("family") is not None:
                app.store.event(f"The sound agrees with the tags' genre on {report['family'] * 100:.0f} % of "
                                f"{report['songs']} songs with both")
        except Exception:
            _log.exception("Tidying the genres went wrong")

    threading.Thread(target=background, name="start", daemon=True).start()
    server = make_server(app)
    _log.info("Siansa Beats %s on port %s", __version__, config.port)
    limit = memory_module.limit_mb()
    _log.info("Memory at the start: %s%s", memory_module.said(memory_module.rss_mb()),
              f" (the container may hold {memory_module.said(limit)})" if limit else "")
    if limit and limit < memory_module.ENOUGH_MB:
        app.store.event(f"The container may hold {memory_module.said(limit)} of memory: Siansa Beats needs about "
                        f"{memory_module.said(memory_module.ENOUGH_MB)} with every model loaded, and is stopped by the "
                        "system when it goes over. Give it more if it keeps restarting.", "warn")
    for song_id in getattr(app.store, "stopped_on", ()):
        song = app.store.song(song_id) or {}
        app.store.event(f"{song.get('artist') or '?'} – {song.get('title') or song_id}: left out, Siansa Beats stopped "
                        "twice while working on it (most often it takes more memory than the container has)", "error")
    try:
        server.serve_forever()
    finally:
        app.worker.stop()


if __name__ == "__main__":
    main()
