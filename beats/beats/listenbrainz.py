"""A scrobble address that speaks the ListenBrainz API (1.1, issue #274), so a player or tool that can send its listens
to a ListenBrainz server sends them here instead: Navidrome, Jellyfin's ListenBrainz plugin, Pano Scrobbler on Android
(any app's plays, Spotify and Apple Music included), Web Scrobbler in a browser, multi-scrobbler.

The address is ``/apis/listenbrainz/``; tools ask for ``1/validate-token`` and ``1/submit-listens`` under it, with
``Authorization: Token <token>``. Each listener has tokens of their own, made on the page (Listening › Settings ›
Other apps): the token says whose listen it is. A token is kept as its SHA-256 only and opens nothing else.

A listen is linked to a song here by artist and title, as a file brought in is; one that matches nothing (a song that
isn't in the library) is still kept, so it counts in Listening but not in the mixes, which only use songs here.
"""

import hashlib
import hmac
import secrets
import threading
import time

from . import log
from .listens import key

_log = log.get("listenbrainz")

SETTING = "listenbrainz_tokens"  # [{"id", "hash", "user", "made", "used", "client"}]
SOURCE = "scrobbler"  # how these listens are told apart from the app's and from files

MOST_LISTENS = 1000  # in one request, as ListenBrainz allows
MOST_BYTES = 1 << 20  # one request's body
TRIES, WITHIN = 10, 60.0  # wrong tokens from one address before it must wait, and for how long
SONG_GUESS = 210  # seconds: a song's length when no one says it (3½ minutes), for telling one play said twice


def _hash(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


class Failed(Exception):
    """An answer in ListenBrainz's own shape: ``{"code", "error"}``."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def _text(value, most=512):
    return str(value or "").strip()[:most] if isinstance(value, (str, int, float)) else ""


def rows(payload):
    """ListenBrainz's ``payload`` as listens (``{"at", "artist", "title", "album", "duration", "client"}``); a
    :class:`Failed` (400) for anything that isn't a list of listens."""
    if not isinstance(payload, list):
        raise Failed(400, "payload must be a list of listens")
    if len(payload) > MOST_LISTENS:
        raise Failed(400, f"Too many listens in one request: {MOST_LISTENS} at most")
    out = []
    for item in payload:
        if not isinstance(item, dict) or not isinstance(item.get("track_metadata"), dict):
            raise Failed(400, "Each listen needs track_metadata")
        meta = item["track_metadata"]
        extra = meta.get("additional_info") if isinstance(meta.get("additional_info"), dict) else {}
        artist, title = _text(meta.get("artist_name")), _text(meta.get("track_name"))
        if not artist or not title:
            raise Failed(400, "Each listen needs artist_name and track_name")
        duration = None
        for name, scale in (("duration_ms", 1000), ("duration", 1)):
            value = extra.get(name)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                duration = int(value / scale)
                break
        out.append({"at": item.get("listened_at"), "artist": artist, "title": title,
                    "album": _text(meta.get("release_name")) or None, "duration": duration,
                    "album_artist": _text(extra.get("release_artist_name") or extra.get("albumartist")) or None,
                    "client": _text(extra.get("media_player") or extra.get("submission_client"), 80) or None})
    return out


class ListenBrainz:
    """The tokens, and the two calls a tool makes."""

    def __init__(self, store, listens, now=time.time):
        self.store, self.listens, self.now = store, listens, now
        self._tries, self._lock = {}, threading.Lock()
        self._edit = threading.Lock()  # one change to the token list at a time: requests run on threads of their own

    # ---- tokens ----

    def _tokens(self):
        kept = self.store.setting(SETTING)
        return [dict(t) for t in kept] if isinstance(kept, list) else []

    def tokens(self, user=None):
        """The tokens, newest first, without the tokens themselves: ``[{"id", "user", "made", "used", "client"}]``."""
        listed = [{k: t.get(k) for k in ("id", "user", "made", "used", "client")} for t in self._tokens()]
        if user is not None:
            listed = [t for t in listed if t["user"] == user]
        return sorted(listed, key=lambda t: -(t["made"] or 0))

    def make(self, user):
        """A new token for ``user``: ``{"id", "token", "user"}``. The token is shown this once; only its hash is kept."""
        user = self.listens.who(_text(user, 120))
        token = secrets.token_hex(20)  # 40 hex characters: the shape ListenBrainz's own tokens have, which tools check
        made = {"id": secrets.token_hex(6), "hash": _hash(token), "user": user, "made": int(self.now()), "used": None,
                "client": None}
        with self._edit:
            self.store.set_setting(SETTING, self._tokens() + [made])
        self.store.event(f"A ListenBrainz token was made for {user or 'the listener with no name'}")
        return {"id": made["id"], "token": token, "user": user}

    def remove(self, token_id):
        with self._edit:
            kept = self._tokens()
            left = [t for t in kept if t.get("id") != token_id]
            if len(left) == len(kept):
                return False
            self.store.set_setting(SETTING, left)
        return True

    def rename(self, old, new):
        """A listener's listens became another's (Listening › Join): their tokens go with them."""
        with self._edit:
            kept = self._tokens()
            if any(t.get("user") == old for t in kept):
                self.store.set_setting(SETTING, [{**t, "user": new} if t.get("user") == old else t for t in kept])

    def owns(self, token):
        """Whether ``token`` was made here: sending on with it would only come back."""
        wanted = _hash(str(token or "").strip())
        return any(hmac.compare_digest(str(t.get("hash") or ""), wanted) for t in self._tokens())

    def find(self, header, address):
        """The token of an ``Authorization: Token …`` header (``Bearer`` too, as some tools send it), or a
        :class:`Failed`: 401 without one or for a wrong one, 429 after too many wrong ones from one address."""
        given = ""
        for kind in ("Token ", "token ", "Bearer ", "bearer "):
            if str(header or "").startswith(kind):
                given = header[len(kind):].strip()
        if not given:
            raise Failed(401, "You need to provide an Authorization header.")
        now = self.now()
        wanted = _hash(given)
        found = next((t for t in self._tokens() if hmac.compare_digest(str(t.get("hash") or ""), wanted)), None)
        if found is not None:
            # A good token always gets in: the wait is only for wrong ones, so a tool with a stale token can't lock
            # out the others behind the same address (a reverse proxy, a home router).
            return found
        with self._lock:
            recent = [t for t in self._tries.get(address, []) if now - t < WITHIN]
            if len(recent) >= TRIES:
                raise Failed(429, "Too many tries with a wrong token: wait a minute")
            self._tries[address] = recent + [now]
            if len(self._tries) > 10000:  # addresses that tried once long ago
                self._tries = {a: t for a, t in self._tries.items() if t and now - t[-1] < WITHIN}
        _log.warning("A wrong ListenBrainz token was tried (from %s)", address)
        raise Failed(401, "Invalid authorization token.")

    def _seen(self, found, client):
        """When the token was last used, and by what: only a token still in the list (one just removed stays gone)."""
        with self._edit:
            kept = self._tokens()
            mine = next((t for t in kept if t.get("id") == found.get("id")), None)
            if mine is None:
                raise Failed(401, "Invalid authorization token.")
            mine["used"] = int(self.now())
            mine["client"] = _text(client, 120) or mine.get("client")
            self.store.set_setting(SETTING, kept)

    # ---- the calls ----

    def validate(self, header, address):
        """``GET 1/validate-token``: always 200, saying whether the token is good, as ListenBrainz does."""
        try:
            found = self.find(header, address)
        except Failed as e:
            if e.code == 429:
                raise
            return {"code": 200, "message": "Token invalid.", "valid": False}
        return {"code": 200, "message": "Token valid.", "valid": True, "user_name": found.get("user") or "listener"}

    def submit(self, header, address, body, client=""):
        """``POST 1/submit-listens``: ``{"status": "ok"}``, after keeping the listens. ``playing_now`` isn't a listen:
        it shows as what's playing, as the app's does, and isn't kept. ``body``: the request's JSON."""
        found = self.find(header, address)
        if not isinstance(body, dict):
            raise Failed(400, "Invalid JSON document submitted.")
        kind = body.get("listen_type")
        if kind not in ("single", "import", "playing_now"):
            raise Failed(400, "listen_type must be single, import or playing_now")
        listens = rows(body.get("payload"))
        if kind == "single" and len(listens) != 1:
            raise Failed(400, "A single listen needs exactly one listen in payload")
        self._seen(found, client)
        user = found.get("user") or ""
        if kind == "playing_now":
            for r in listens[:1]:
                self.listens.set_playing(user, r, self.listens.song_named(r["artist"], r["title"]))
            return {"status": "ok"}
        for r in listens:
            at = r["at"]
            if not isinstance(at, (int, float)) or isinstance(at, bool):
                raise Failed(400, "Each listen needs listened_at, as seconds since 1970")
        # The check and the keeping as one write, so the same play sent twice at once (a tool trying again after a slow
        # answer, two sources together) is kept once.
        with self.store._write():
            fresh = self._not_heard_yet(user, listens)
            kept = self.listens.add(user, fresh, source=SOURCE) if fresh else {"kept": 0, "known": 0, "skipped": 0}
        _log.info("%s: %d listens from %s (%d kept, %d already here)", user or "listener", len(listens),
                  _text(client, 80) or "an app", kept["kept"], len(listens) - kept["kept"])
        return {"status": "ok"}

    def _not_heard_yet(self, user, listens):
        """``listens`` without the ones kept here already from another place: the same listener, artist and title
        within the song's length of each other (the Siansa app and a scrobbler on the phone both telling one play)."""
        user = self.listens.who(user)
        out = []
        for r in listens:
            near = r["duration"] or SONG_GUESS
            akey, tkey = key(r["artist"]) or r["artist"].casefold(), key(r["title"]) or r["title"].casefold()
            same = self.store._rows(
                "SELECT 1 FROM listens WHERE user=? AND akey=? AND tkey=? AND at>? AND at<? LIMIT 1",
                (user, akey, tkey, int(r["at"]) - near, int(r["at"]) + near))
            if not same and not any(o["artist"] == r["artist"] and o["title"] == r["title"]
                                    and abs(o["at"] - r["at"]) < near for o in out):
                out.append(r)
        return out
