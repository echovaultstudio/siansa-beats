"""Siansa Beats as an OpenSubsonic server (0.70): any OpenSubsonic app signs in to Siansa Beats' address instead of the
music server's, with the same user name and password, and gets the whole library with what Siansa Beats adds.

    <beats>/rest/…                    the default music server
    <beats>/server/<id or name>/rest/…   another one

Every call is passed on to the music server as it came, login and all, and its answer comes back untouched: browsing,
searching, playing, playlists, favourites, ``getUser`` and the rest are the music server's own, so this side is as
complete as the server behind it. Siansa Beats checks no password and keeps none for this: the music server does, on
every call. Siansa Beats answers these itself, from the songs' sound:

    getOpenSubsonicExtensions   the server's list, with ``sonicSimilarity`` added
    getSonicSimilarTracks       songs that sound like one, with how alike (``sonicMatch``)
    findSonicPath               a path of songs from one to another
    getSimilarSongs(2)          a song's radio (an album's or artist's is the server's own)
    getPlaylists, getPlaylist   the server's, and the listener's mixes of now as playlists
    getCoverArt                 a mix's cover: drawn here (0.85), else its first song's
    scrobble                    passed on, and kept as a listen here, so the mixes learn from any app

The music server must speak OpenSubsonic itself (Navidrome and the like). The answers made here are in the format
asked for (``f=json``, ``jsonp`` or XML), with the server's own name and version, and song entries exactly as the
server gives them (asked from it with the caller's login, so favourites and ratings are the caller's).
"""

import concurrent.futures
import datetime
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from xml.sax.saxutils import escape, quoteattr

from . import log

_log = log.get("rest")

ROUTE = re.compile(r"(?:/server/([^/]+))?/rest/([A-Za-z0-9]+)(\.view)?")
LOGIN = ("u", "t", "s", "p", "apiKey", "v", "c")  # what a caller signs in with, passed on with each ask made here
EXTENSION = {"name": "sonicSimilarity", "versions": [1]}
MIX = "siansa-beats-"  # before a mix's id: its playlist's id
SIGNED_IN_SECONDS = 300  # how long a login the server took is trusted for the answers made here
ASKS_AT_ONCE = 8  # songs asked of the server at a time
TIMEOUT = 60.0
# Headers passed on each way: seeking, what's kept by the app, and what a browser app needs to read the answer.
ASKED_WITH = ("Range", "If-None-Match", "If-Modified-Since", "If-Range", "Accept", "Content-Type", "User-Agent")
MOST_BODY = 8 << 20  # bytes a posted call may be: a playlist of 100,000 songs' ids is under it
ANSWERED_WITH = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "ETag", "Last-Modified",
                 "Cache-Control", "Expires", "Content-Disposition", "X-Content-Duration", "X-Total-Count")
OPEN = {"Access-Control-Allow-Origin": "*"}

# Subsonic's error codes.
GENERIC, MISSING, NOT_ALLOWED, NOT_FOUND = 0, 10, 50, 70


class Failed(Exception):
    """The music server said no, or couldn't be asked: its own error, to be passed on."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def match(path):
    """The (server asked for, method, whether ``.view`` was said) of an OpenSubsonic address, or None."""
    found = ROUTE.fullmatch(path.split("?", 1)[0])
    return (urllib.parse.unquote(found[1]) if found[1] else None, found[2], bool(found[3])) if found else None


# ---- the formats ----

def _text(value):
    return ("true" if value else "false") if isinstance(value, bool) else str(value)


def _element(name, value):
    """``value`` as Subsonic's XML: plain values are attributes, objects and lists are elements, ``value`` the text."""
    if not isinstance(value, dict):
        return f"<{name}>{escape(_text(value))}</{name}>"
    attributes, inside = [], []
    for key, item in value.items():
        if item is None:
            continue
        if isinstance(item, dict):
            inside.append(_element(key, item))
        elif isinstance(item, list):
            inside.extend(_element(key, each) for each in item if each is not None)
        elif key == "value":
            inside.append(escape(_text(item)))
        else:
            attributes.append(f" {key}={quoteattr(_text(item))}")
    return f"<{name}{''.join(attributes)}>{''.join(inside)}</{name}>" if inside else f"<{name}{''.join(attributes)}/>"


def render(answer, params):
    """``answer`` (what's inside ``subsonic-response``) in the format the caller asked for: (body, content type)."""
    wanted = (params.get("f") or "xml").lower()
    if wanted in ("json", "jsonp"):
        body = json.dumps({"subsonic-response": answer}, separators=(",", ":"))
        callback = params.get("callback") or ""
        if wanted == "jsonp" and re.fullmatch(r"[A-Za-z_$][\w$.]*", callback):
            return f"{callback}({body});", "application/javascript; charset=utf-8"
        return body, "application/json; charset=utf-8"
    xml = _element("subsonic-response", {"xmlns": "http://subsonic.org/restapi", **answer})  # NOSONAR: a name, as the Subsonic API spells it; nothing is fetched from it
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + xml, "application/xml; charset=utf-8"


class Rest:
    """The OpenSubsonic side of one running Siansa Beats."""

    def __init__(self, app):
        self.app = app
        self._signed_in = {}
        self._lock = threading.Lock()

    # ---- asking the music server ----

    def _ask(self, server, method, params, **extra):
        """The server's answer to ``method`` (what's inside ``subsonic-response``), asked with the caller's login."""
        asked = {k: params[k] for k in LOGIN if params.get(k) is not None}
        asked.update({k: v for k, v in extra.items() if v is not None}, f="json")
        address = f"{server['url'].rstrip('/')}/rest/{method}?{urllib.parse.urlencode(asked)}"
        try:
            with urllib.request.urlopen(address, timeout=TIMEOUT) as response:
                answer = (json.load(response) or {}).get("subsonic-response") or {}
        except urllib.error.HTTPError as e:
            raise Failed(GENERIC, f"{server['name']}: HTTP {e.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise Failed(GENERIC, f"{server['name']} can't be reached: {getattr(e, 'reason', e)}") from None
        if answer.get("status") != "ok":
            error = answer.get("error") or {}
            raise Failed(error.get("code", GENERIC), error.get("message") or f"{server['name']} said no")
        return answer

    def _base(self, server, params):
        """What every answer starts with (the server's own status, version, name), once the server took the caller's
        login; trusted for a few minutes after, so an answer made here costs the server one ask, not two."""
        mark = hashlib.sha256("\0".join([server["id"]] + [str(params.get(k)) for k in LOGIN[:5]]).encode()).hexdigest()
        now = time.monotonic()
        with self._lock:
            kept = self._signed_in.get(mark)
            if kept and kept[0] > now:
                return dict(kept[1])
        answer = self._ask(server, "ping", params)
        base = {k: answer[k] for k in ("status", "version", "type", "serverVersion", "openSubsonic") if k in answer}
        with self._lock:
            if len(self._signed_in) > 256:
                self._signed_in.clear()
            self._signed_in[mark] = (now + SIGNED_IN_SECONDS, base)
        return dict(base)

    def _entries(self, server, params, item_ids):
        """Each song as the server gives it to this caller (``{item id: entry}``), a few at a time."""
        def one(item_id):
            try:
                return item_id, self._ask(server, "getSong", params, id=item_id).get("song")
            except Failed:
                return item_id, None

        ids = list(dict.fromkeys(item_ids))
        if not ids:
            return {}
        with concurrent.futures.ThreadPoolExecutor(min(ASKS_AT_ONCE, len(ids))) as pool:
            return {item_id: entry for item_id, entry in pool.map(one, ids) if entry}

    # ---- answering ----

    def answer(self, handler, route):
        """Answers an OpenSubsonic call: passed on, or made here."""
        asked, method, view = route
        query = handler.path.split("?", 1)[1] if "?" in handler.path else ""
        params = {k: v[-1] for k, v in urllib.parse.parse_qs(query, keep_blank_values=True).items()}
        body, pairs = None, urllib.parse.parse_qsl(query, keep_blank_values=True)
        if handler.command == "POST":
            length = int(handler.headers.get("Content-Length") or 0)
            if not 0 <= length <= MOST_BODY:  # before the login is looked at: never read into memory whole
                handler.close_connection = True
                return handler._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "That request is too big"})
            body = handler.rfile.read(length) if length else b""
            if "urlencoded" in handler.headers.get("Content-Type", ""):  # OpenSubsonic's formPost
                posted = urllib.parse.parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
                params = {**{k: v[-1] for k, v in posted.items()}, **params}
                pairs += [(k, v) for k, values in posted.items() for v in values]
        handler.rest_pairs = pairs  # every parameter as said, the repeated ones too (a scrobble's ids and times)
        if not self.app.config.opensubsonic:
            return handler._send(HTTPStatus.NOT_FOUND, {"error": "The OpenSubsonic side is switched off"})
        server_id = self.app.servers.find(asked)
        server = self.app.servers.get(server_id) if server_id else None
        if server is None:
            names = ", ".join(s["name"] for s in self.app.servers.all())
            return self._fail(handler, params, GENERIC, f"No music server {asked} here (the servers: {names})" if asked and names
                              else "No music server is set up in Siansa Beats yet")
        if server["kind"] != "navidrome":
            return self._fail(handler, params, GENERIC, f"{server['name']} isn't an OpenSubsonic server: sign in to "
                              "Siansa Beats with an OpenSubsonic app only for a server that speaks it")
        made = getattr(self, "_" + method, None) if method in OURS else None
        try:
            if made is not None and made(handler, server, params):
                return None
        except Failed as e:
            return self._fail(handler, params, e.code, e.message)
        return self._pass_on(handler, server, method + (".view" if view else ""), query, body)

    def _send(self, handler, params, base, **inside):
        body, kind = render({**base, **inside}, params)
        handler._send(HTTPStatus.OK, body, kind, OPEN)
        return True

    def _fail(self, handler, params, code, message):
        """Subsonic's way of saying no: an answer that says ``failed``, with the code and the reason."""
        answer = {"status": "failed", "version": "1.16.1", "type": "siansa-beats", "openSubsonic": True,
                  "error": {"code": code, "message": message}}
        body, kind = render(answer, params)
        handler._send(HTTPStatus.OK, body, kind, OPEN)
        return None

    def _pass_on(self, handler, server, method, query, body=None, swap=None):
        """The call as it came, asked of the music server, and its answer as it comes: status, headers and all, with
        seeking kept. ``swap``: parameters to say differently (a mix's cover is its first song's)."""
        if swap:
            pairs = [(k, v) for k, v in urllib.parse.parse_qsl(query, keep_blank_values=True) if k not in swap]
            query = urllib.parse.urlencode(pairs + list(swap.items()))
        address = f"{server['url'].rstrip('/')}/rest/{method}" + (f"?{query}" if query else "")
        request = urllib.request.Request(address, data=body, method="GET" if handler.command == "HEAD" else handler.command)
        for name in ASKED_WITH:
            if handler.headers.get(name):
                request.add_header(name, handler.headers[name])
        try:
            upstream = urllib.request.urlopen(request, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:  # the server's own no (a 304, a 404, a 416): passed on like any answer
            upstream = e
        except (urllib.error.URLError, OSError) as e:
            _log.warning("%s: %s can't be reached: %s", method, server["name"], getattr(e, "reason", e))
            return handler._send(HTTPStatus.BAD_GATEWAY, {"error": f"{server['name']} can't be reached"}, headers=OPEN)
        with upstream:
            status = getattr(upstream, "status", None) or upstream.code
            try:  # for the request log (0.95)
                handler._size = int(upstream.headers.get("Content-Length"))
            except (TypeError, ValueError):
                handler._size = None
            handler._kind = upstream.headers.get("Content-Type", "")
            handler.send_response(status)
            for name in ANSWERED_WITH:
                if upstream.headers.get(name):
                    handler.send_header(name, str(upstream.headers[name]).replace("\r", " ").replace("\n", " "))
            handler.send_header("Access-Control-Allow-Origin", "*")
            bodiless = handler.command == "HEAD" or status in (204, 304)
            if not upstream.headers.get("Content-Length") and not bodiless:
                handler.send_header("Connection", "close")  # made as it's sent (transcoding): it ends when it's done
                handler.close_connection = True
            handler.end_headers()
            if bodiless:
                return None
            try:
                while chunk := upstream.read(1 << 16):
                    handler.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                handler.close_connection = True  # the listener moved on (seeking, the next song)
        return None

    # ---- the answers made here ----

    def _only(self, server):
        return self.app.only(server["id"])

    def _song(self, server, item_id):
        """This service's id for a song the caller names by the server's, or None."""
        return self.app.store.resolve([item_id], server["id"]).get(item_id) if item_id else None

    def _matches(self, server, params, found):
        """Songs found by their sound (``[{"item_id": this service's, "distance"}]``) as ``sonicMatch`` entries: the
        server's own entries, with how alike (1: the same song)."""
        ids = self.app.store.item_ids([s["item_id"] for s in found], server["id"])
        entries = self._entries(server, params, [ids[s["item_id"]] for s in found if s["item_id"] in ids])
        return [{"entry": entries[ids[s["item_id"]]], "similarity": round(max(0.0, min(1.0, 1.0 - s["distance"])), 4)}
                for s in found if ids.get(s["item_id"]) in entries]

    @staticmethod
    def _count(params, default):
        try:
            return max(1, min(200, int(params.get("count") or default)))
        except ValueError:
            return default

    def _getOpenSubsonicExtensions(self, handler, server, params):
        # Open to anyone, as OpenSubsonic says: the server's own list, and what's answered here.
        answer = self._ask(server, "getOpenSubsonicExtensions", params)
        extensions = [e for e in answer.get("openSubsonicExtensions") or [] if e.get("name") != EXTENSION["name"]]
        if self.app.sound.count():
            extensions.append(EXTENSION)
        base = {k: answer[k] for k in ("status", "version", "type", "serverVersion", "openSubsonic") if k in answer}
        return self._send(handler, params, base, openSubsonicExtensions=extensions)

    def _getSonicSimilarTracks(self, handler, server, params):
        from .sound import Unknown

        base = self._base(server, params)
        if not params.get("id"):
            raise Failed(MISSING, "Required parameter is missing: id")
        song = self._song(server, params["id"])
        try:
            found = self.app.sound.similar(song, self._count(params, 10), False, self._only(server)) if song else None
        except Unknown:
            found = None
        if found is None:
            raise Failed(NOT_FOUND, "Siansa Beats doesn't know this song's sound yet")
        return self._send(handler, params, base, sonicMatch=self._matches(server, params, found))

    def _findSonicPath(self, handler, server, params):
        from .sound import Unknown

        base = self._base(server, params)
        for name in ("startSongId", "endSongId"):
            if not params.get(name):
                raise Failed(MISSING, f"Required parameter is missing: {name}")
        start, end = self._song(server, params["startSongId"]), self._song(server, params["endSongId"])
        try:
            found = self.app.sound.path(start, end, max(2, self._count(params, 25)), self._only(server)) if start and end else None
        except Unknown:
            found = None
        if found is None:
            raise Failed(NOT_FOUND, "Siansa Beats doesn't know these songs' sound yet")
        return self._send(handler, params, base, sonicMatch=self._matches(server, params, found))

    def _similar_songs(self, handler, server, params, name):
        """A song's radio by its sound; False (the server's own answer) for an album or artist, or a song not heard."""
        from .sound import Unknown

        song = self._song(server, params.get("id"))
        if not song:
            return False
        try:
            found = self.app.sound.similar(song, self._count(params, 50), False, self._only(server))
        except Unknown:
            return False
        base = self._base(server, params)
        return self._send(handler, params, base, **{name: {"song": [m["entry"] for m in self._matches(server, params, found)]}})

    def _getSimilarSongs(self, handler, server, params):
        return self._similar_songs(handler, server, params, "similarSongs")

    def _getSimilarSongs2(self, handler, server, params):
        return self._similar_songs(handler, server, params, "similarSongs2")

    # ---- the mixes, as playlists ----

    def _mixes(self, server, user):
        """The mixes of now for ``user`` (a listener here), each once, as ``(mixes, made at)``; none for anyone else."""
        app = self.app
        who = app.listens.who(user)
        if not who or who not in app.mixes.listeners():
            return [], 0
        try:
            answer = app.mixes_for(who, server=server["id"])
        except Exception:  # noqa: BLE001 - the server's own playlists are still answered
            _log.exception("The mixes for %s couldn't be made for the playlists", who)
            return [], 0
        seen, mixes = set(), []
        for shelf in answer.get("shelves") or []:
            for mix in shelf.get("mixes") or []:
                if mix.get("id") and mix["id"] not in seen and mix.get("songs"):
                    seen.add(mix["id"])
                    mixes.append(mix)
        return mixes, answer.get("at") or 0

    def _playlist(self, server, mix, at, user):
        """A mix as a playlist, and its songs' ids on the server, in order."""
        ids = self.app.store.item_ids([s["id"] for s in mix["songs"]], server["id"])
        items = [ids[s["id"]] for s in mix["songs"] if s["id"] in ids]
        seconds = {r["id"]: r["duration"] or 0 for r in (self.app.store.song(s["id"]) for s in mix["songs"] if s["id"] in ids) if r}
        when = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"id": MIX + mix["id"], "name": mix["name"], "comment": mix.get("about") or mix.get("why") or "Made by Siansa Beats",
                "owner": user, "public": False, "readonly": True, "songCount": len(items), "duration": int(sum(seconds.values())),
                "created": when, "changed": when, "coverArt": MIX + mix["id"]}, items

    def _getPlaylists(self, handler, server, params):
        answer = self._ask(server, "getPlaylists", params, username=params.get("username"))
        base = {k: answer[k] for k in ("status", "version", "type", "serverVersion", "openSubsonic") if k in answer}
        user = params.get("username") or params.get("u") or ""
        mixes, at = self._mixes(server, user)
        made = [p for p, items in (self._playlist(server, m, at, user) for m in mixes) if items]
        own = (answer.get("playlists") or {}).get("playlist") or []
        return self._send(handler, params, base, playlists={"playlist": own + made})

    def _mix(self, server, params, playlist_id):
        mixes, at = self._mixes(server, params.get("u") or "")
        mix = next((m for m in mixes if MIX + m["id"] == playlist_id), None)
        if mix is None:
            raise Failed(NOT_FOUND, "This mix isn't made now: the mixes change with the time of day")
        return mix, at

    def _getPlaylist(self, handler, server, params):
        if not (params.get("id") or "").startswith(MIX):
            return False
        base = self._base(server, params)
        mix, at = self._mix(server, params, params["id"])
        playlist, items = self._playlist(server, mix, at, params.get("u") or "")
        entries = self._entries(server, params, items)
        return self._send(handler, params, base, playlist={**playlist, "entry": [entries[i] for i in items if i in entries]})

    def _getCoverArt(self, handler, server, params):
        if not (params.get("id") or "").startswith(MIX):
            return False
        self._base(server, params)
        mix, at = self._mix(server, params, params["id"])
        # Its own cover, drawn here (0.85); its first song's, as before, when that can't be made.
        size = params.get("size") or ""
        drawn = self.app.mixes.cover(params.get("u") or "", mix["key"], int(size) if size.isdigit() else 640) if mix.get("key") else None
        if drawn:
            handler._send(HTTPStatus.OK, drawn, "image/jpeg", {"Cache-Control": "private, max-age=86400"})
            return True
        _, items = self._playlist(server, mix, at, params.get("u") or "")
        entry = self._ask(server, "getSong", params, id=items[0]).get("song") if items else None
        if not entry or not entry.get("coverArt"):
            raise Failed(NOT_FOUND, "This mix has no cover")
        query = handler.path.split("?", 1)[1] if "?" in handler.path else ""
        self._pass_on(handler, server, "getCoverArt", query, swap={"id": entry["coverArt"]})
        return True

    def _unchangeable(self, handler, server, params):
        named = params.get("playlistId") or params.get("id") or ""
        if named.startswith(MIX):
            self._base(server, params)
            raise Failed(NOT_ALLOWED, "A Siansa Beats mix is made anew each time: save its songs to a playlist of your own to keep them")
        return False

    _updatePlaylist = _deletePlaylist = _unchangeable

    def _createPlaylist(self, handler, server, params):
        return self._unchangeable(handler, server, {"id": params.get("playlistId") or ""})

    # ---- listens ----

    def _scrobble(self, handler, server, params):
        """Passed on to the server; and kept here as the caller's listen, so the mixes learn from any app. Not from
        the Siansa app, which tells Siansa Beats what it played itself."""
        if (params.get("submission") or "true").lower() == "false" or (params.get("c") or "").lower().startswith("siansa"):
            return
        try:
            self._base(server, params)  # only a listener the server knows
            pairs = handler.rest_pairs
            ids = [v for k, v in pairs if k == "id"]
            times = [v for k, v in pairs if k == "time"]
            known = self.app.store.resolve(ids, server["id"])
            rows = []
            for n, item_id in enumerate(ids):
                song = self.app.store.song(known[item_id]) if item_id in known else None
                if song is None:
                    continue
                at = int(times[n]) / 1000 if n < len(times) and times[n].isdigit() else time.time()
                rows.append({"id": item_id, "at": at, "artist": song["artist"], "title": song["title"], "album": song["album"],
                             "duration": song["duration"], "client": params.get("c")})
            if rows and params.get("u"):
                kept = self.app.listens.add(params["u"], rows, source="opensubsonic", server=server["id"])
                _log.debug("scrobble from %s (%s): %s", params["u"], params.get("c"), kept)
        except Failed:
            pass  # the server says why itself, below
        except Exception:  # noqa: BLE001 - the listen still reaches the server
            _log.exception("A scrobble couldn't be kept as a listen")


OURS = ("getOpenSubsonicExtensions", "getSonicSimilarTracks", "findSonicPath", "getSimilarSongs", "getSimilarSongs2",
        "getPlaylists", "getPlaylist", "getCoverArt", "updatePlaylist", "deletePlaylist", "createPlaylist", "scrobble")
