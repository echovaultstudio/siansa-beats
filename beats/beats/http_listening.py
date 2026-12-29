"""The listening side of the handler: importing listens, taking a backup, other apps' scrobbles and a song's audio.

Moved out of beats/server.py (1.2.2): nothing here changed in the move.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus

from . import api_v1, log
from . import backups as backups_module
from .servers import MAIN

_log = log.get("server")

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


class Listening:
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

    def _listenbrainz(self, method):
        """The ListenBrainz address (1.1, issue #274): ``1/validate-token`` and ``1/submit-listens``, answered in
        ListenBrainz's own shapes, with a listener's token instead of the page's password."""
        from .listenbrainz import MOST_BYTES, Failed

        call = self.path.split("?", 1)[0][len(LISTENBRAINZ_PREFIX):].strip("/")
        header, address = self.headers.get("Authorization", ""), self.client_address[0] if self.client_address else ""
        lb = self.app.listenbrainz
        try:
            submitting = call == "1/submit-listens" and method == "POST"
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MOST_BYTES:
                # Its body isn't read, so the connection is closed after the answer: what's left of it would be
                # read as the next request.
                self.close_connection = True
            elif length and not submitting:
                self.rfile.read(length)  # Navidrome sends a body with its token check too: left there, it spoils its next call
            if call == "1/validate-token" and method == "GET":
                return self._json(lb.validate(header, address))
            if submitting:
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

    def _to_listenbrainz(self, body):
        """Sending a listener's listens on to ListenBrainz (1.9): ``{"user", "token", "address"}`` connects,
        ``{"user", "paused"}`` switches it off or on, ``{"user", "disconnect": true}`` ends it."""
        from .on_to_listenbrainz import ListenBrainzError

        app, user = self.app, str(body.get("user") or "")
        if not self._signed_in_here():  # it says where a listener's listens are sent: not for an app's or a device's key
            return self._error(HTTPStatus.FORBIDDEN, "Sign in on Siansa Beats' page to send listens on")
        onward = app.listens.onward
        try:
            if body.get("disconnect"):
                onward.disconnect(user)
            elif "paused" in body:
                onward.pause(user, bool(body["paused"]))
            elif app.listenbrainz.owns(body.get("token")):
                raise ValueError("That token was made here, for other apps to send to Siansa Beats. Use the one from your ListenBrainz account's settings.")
            else:
                onward.connect(user, body.get("token"), body.get("address"))
        except ValueError as e:
            return self._error(HTTPStatus.BAD_REQUEST, str(e))
        except ListenBrainzError as e:
            return self._error(HTTPStatus.BAD_GATEWAY, str(e))
        return self._json(onward.status(app.listens.who(user)))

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
