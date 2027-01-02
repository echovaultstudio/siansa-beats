"""How the handler reads a request and sends its answer: JSON, pages, static files, streams and errors.

Moved out of beats/server.py (1.2.2): nothing here changed in the move.
"""
import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus

from . import log, web

_log = log.get("server")

# The pages (0.99: each one's styles and script are files of their own, beats/web.py): "page", "signin" (shown instead
# of the page until signed in, 0.43) and "add_tv" (a Siansa TV's QR code opens it, 0.96).
SITE = web.Site()

MOST_JSON = 1 << 20  # bytes of JSON a request may send; files have paths and bounds of their own


# What is asked about a listener: their mixes, their sound, their days and their listening.
LISTENERS = ("/api/mixes", "/api/portal", "/api/on-this-day", "/api/listens")


class Answers:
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

    def _page(self, name, headers=None):
        """One of the pages, with what a browser may do with it (web.HEADERS). Always sent fresh: it names its styles
        and script by what's in them, so those are the part a browser keeps."""
        return self._send(HTTPStatus.OK, SITE.page(name), "text/html; charset=utf-8", {**web.HEADERS, **(headers or {})})

    def _static(self, name):
        """A page's styles, script, icon or font (0.99). Open without signing in, as the sign-in page needs its own and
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

    def _too_big(self):
        """Whether a request sends more JSON than is read, after answering so: not as if nothing had been asked."""
        if int(self.headers.get("Content-Length") or 0) <= MOST_JSON:
            return False
        self.close_connection = True
        self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "The request is too big: 1 MB at most")
        return True

    def _body(self):
        """What a request sent, as a dict: empty when it sent nothing, something that isn't JSON, or JSON that isn't an
        object (a list, a word, a number), so every reader's ``.get`` holds and answers as it does for a missing value."""
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            return {}
        if not 0 < length <= MOST_JSON:  # left unread: it would be taken for the next request
            self.close_connection = True
            return {}
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    def _server(self, query, path=""):
        """The id of the server a request is about (``?server=``, its id or name; the default without it), or None
        after answering that there's no such server. A question about a listener (``?user=`` on one of
        :data:`LISTENERS`' paths, given as ``path``) whose own server is known
        (:meth:`beats.app.App.server_of_listener`) is about that server: when it names none, and on the page's own
        paths whichever it names (there the server is the one the library pages show, and a listener's sound and
        mixes are found among their own songs). Anything else, and all that changes something, is about the server
        it names."""
        asked = (query.get("server") or [""])[0]
        own = None
        app = path.startswith("/api/v1/")  # the app's path of the same thing: /api/v1/mixes
        if ("/api" + path[len("/api/v1"):] if app else path).startswith(LISTENERS) and not (app and asked.strip()):
            # With no listener named the answer is the default one's (mixes_for, portal_for), so theirs is the server:
            # but not for an app's copy of the listening, which without a name is the unnamed listener's own.
            user = (query.get("user") or [""])[0].strip()
            own = self.app.server_of_listener(user or ("" if path.startswith("/api/v1/listens") else self.app.default_listener()))
        found = own or self.app.servers.find(asked)
        if found is None:
            names = ", ".join(s["name"] for s in self.app.servers.all()) or "none"
            self._error(HTTPStatus.BAD_REQUEST, f"No server {asked} here (the servers: {names})")
        return found

    def _query(self):
        return urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
