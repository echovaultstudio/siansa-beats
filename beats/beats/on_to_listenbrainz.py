"""On to ListenBrainz (1.9): a listener's new listens are sent on to their account on ListenBrainz, or on any server
that takes listens the same way (Koito, Maloja), as :mod:`beats.listens` sends them on to Last.fm.

- **Which listens:** the Siansa app's and those of the apps that send to the ListenBrainz address here
  (:mod:`beats.listenbrainz`), played since it was connected or switched on again. Never a file's, nor OpenSubsonic's.
- **Never twice:** the Siansa app, or another scrobbler, may send the same play to the same account itself. So the
  account's own listens are asked for first, and a play that's there already isn't sent. A listen waits a moment before
  it goes (:data:`SETTLE`), so the others have sent theirs by then. A server that can't be asked is just sent them.
- **Never round in a circle:** a token made here is turned down, and a song said to be playing twice in a moment (two
  Siansa Beats sending to each other) is said on once.
- The token is kept encrypted (:mod:`beats.vault`) and never logged or shown.
"""

import contextlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, log
from .checks import is_private
from .listens import RELAYED, TYPICAL_SECONDS, key

_log = log.get("listenbrainz")

SETTING = "listenbrainz_relay"  # {listener: {"token" (sealed), "address", "name", "since", "paused"}}
HOME = "https://api.listenbrainz.org/1"
SETTLE = 20  # seconds since the last new listen before any are sent on
SETTLE_MOST = 60  # but no longer than this since the first of them, however many more come
SAME_PLAYING = 30  # seconds in which the same song said to be playing again isn't said on again
APART = 1.0  # seconds between two calls: ListenBrainz asks for no more than one a second
WAITING, SENT, TURNED_AWAY = 0, 1, 2


class ListenBrainzError(Exception):
    """The server said no, or couldn't be reached: ``code`` is its HTTP status (None when it didn't answer)."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class _Stay(urllib.request.HTTPRedirectHandler):
    """Follows no redirect: the token would go along to wherever it points."""

    def redirect_request(self, *args, **kwargs):
        return None


def api_root(address):
    """The address the calls go under, from what was typed: nothing (ListenBrainz itself), a server's own address
    (Koito's) or the API's, as the Siansa app takes it too. ``ValueError`` for what isn't a web address, and for a plain
    http one outside the home: the token would cross the internet unencrypted."""
    text = str(address or "").strip()
    if not text:
        return HOME
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urllib.parse.urlsplit(text)
        host, _ = parts.hostname, parts.port
    except ValueError:
        host = None
    if not host or parts.scheme not in ("http", "https") or parts.username or parts.query or parts.fragment:
        raise ValueError("The address is a web address, such as https://koito.example")
    if host == "listenbrainz.org" or host.endswith(".listenbrainz.org"):
        return HOME
    if parts.scheme == "http" and not is_private(text):
        raise ValueError("That address needs https://: over http:// the token would cross the internet unencrypted")
    text = text.rstrip("/")
    if text.endswith("/1"):
        return text
    return text + ("/1" if text.endswith("/apis/listenbrainz") else "/apis/listenbrainz/1")


class NoLonger(Exception):
    """Sending on was switched off, or changed, before these listens went."""


def place(address):
    """What the server is called on the page: "ListenBrainz", or another server's host."""
    return "ListenBrainz" if address == HOME else urllib.parse.urlsplit(address).netloc


class Client:
    """The calls to a server that speaks the ListenBrainz API. ``keys``: ``{"token", "address", "name"}``."""

    MOST = 50  # listens in one request
    LISTED = 500  # listens asked for when looking for the ones that are there already

    def __init__(self, opener=None, wait=time.sleep):
        self.open = opener or urllib.request.build_opener(_Stay).open
        self.wait = wait
        self._last, self._lock = None, threading.Lock()

    def call(self, keys, path, body=None, still=None):
        """One request; the answer as JSON. Never logs or says the token. ``still``: asked right before it goes, after the
        wait for its turn; :class:`NoLonger` when it says no."""
        with self._lock:
            now = time.monotonic()
            if self._last is not None and now - self._last < APART:
                self.wait(APART - (now - self._last))
            self._last = time.monotonic()
        if still is not None and not still():
            raise NoLonger
        name = place(keys["address"])
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(keys["address"] + path, data=data, headers={
            "Authorization": "Token " + keys["token"], "Content-Type": "application/json",
            "User-Agent": f"SiansaBeats/{__version__} (https://siansa.app)"})
        try:
            with self.open(request, timeout=20) as response:
                raw = response.read()
        except urllib.error.HTTPError as e:
            with e:
                said = self._said(e)
            raise ListenBrainzError(f"{name}: {said or 'HTTP ' + str(e.code)}", e.code) from None
        except OSError as e:  # URLError and a time-out are ones too
            raise ListenBrainzError(f"{name} couldn't be reached: {getattr(e, 'reason', e)}") from None
        try:
            answer = json.loads(raw)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise ListenBrainzError(f"{name}'s answer isn't JSON: is the address right?")
        return answer

    @staticmethod
    def _said(error):
        try:
            return str(json.loads(error.read())["error"])[:200]
        except (OSError, ValueError, KeyError, TypeError):
            return ""

    def user(self, keys):
        """The name of the account the token is for; a :class:`ListenBrainzError` (401) when it isn't taken."""
        answer = self.call(keys, "/validate-token")
        if answer.get("valid") is False:
            raise ListenBrainzError(f"{place(keys['address'])} didn't take the token", 401)
        if answer.get("valid") is not True:
            raise ListenBrainzError(f"{place(keys['address'])} doesn't say if the token is right: is the address right?")
        return str(answer.get("user_name") or "").strip()

    def listens(self, keys, before):
        """The account's last listens from before the second ``before``: ``[(at, artist, title)]``."""
        name = urllib.parse.quote(keys["name"], safe="")
        answer = self.call(keys, f"/user/{name}/listens?max_ts={int(before)}&count={self.LISTED}")
        payload = answer.get("payload")
        found = payload.get("listens", False) if isinstance(payload, dict) else False
        if not isinstance(found, list) and found is not None:  # null: a list with nothing in it, as some servers write it
            raise ListenBrainzError(f"{place(keys['address'])} answered with no list of listens")
        out = []
        for r in found or []:
            meta = r.get("track_metadata") if isinstance(r, dict) else None
            if isinstance(meta, dict) and isinstance(r.get("listened_at"), (int, float)):
                out.append((r["listened_at"], str(meta.get("artist_name") or ""), str(meta.get("track_name") or "")))
        return out

    def submit(self, keys, rows, still=None):
        """Sends up to :attr:`MOST` listens, if ``still`` (:meth:`call`)."""
        return self.call(keys, "/submit-listens", {"listen_type": "single" if len(rows) == 1 else "import",
                                                   "payload": [{"listened_at": r["at"], **self._track(r)} for r in rows]}, still)

    def now_playing(self, keys, row, still=None):
        return self.call(keys, "/submit-listens", {"listen_type": "playing_now", "payload": [self._track(row)]}, still)

    @staticmethod
    def _track(row):
        extra = {"submission_client": "Siansa Beats", "submission_client_version": __version__}
        if row.get("source") == "siansa":
            extra["media_player"] = "Siansa"
        elif row.get("client"):
            extra["media_player"] = row["client"]
        if row.get("duration"):
            extra["duration_ms"] = int(row["duration"]) * 1000
        if row.get("album_artist"):
            extra["release_artist_name"] = row["album_artist"]
        meta = {"artist_name": row["artist"], "track_name": row["title"], "additional_info": extra}
        if row.get("album"):
            meta["release_name"] = row["album"]
        return {"track_metadata": meta}


class OnToListenBrainz:
    """Who sends on, and the listens that wait (``listens.lb_relayed``: NULL not to be sent, 0 waiting, 1 sent or there
    already, 2 turned away). ``listens``: the :class:`beats.listens.Listens` it belongs to."""

    def __init__(self, listens, client=None):
        self.listens, self.store, self.vault = listens, listens.store, listens.vault
        self.client = client or Client()
        self.trouble = {}  # listener -> {"error", "playing"}: the last trouble sending on
        self._edit, self._sending = threading.RLock(), threading.Lock()
        self._came = {}  # listener -> when the first and the last new listen of theirs came since any were sent
        self._said = {}  # listener -> (the song last said to be playing, when)
        self._next, self._saying = {}, set()  # listener -> (their account, what to say is playing next); who has a thread at it
        self._marked, self._counts = 0, None
        with self.store._write():
            if "lb_relayed" not in {r[1] for r in self.store.db.execute("PRAGMA table_info(listens)")}:
                self.store.db.execute("ALTER TABLE listens ADD COLUMN lb_relayed INTEGER")
            self.store.db.execute("CREATE INDEX IF NOT EXISTS listens_waiting_lb ON listens (lb_relayed, user) "
                                  "WHERE lb_relayed = 0")

    # ---- who ----

    def relays(self):
        saved = self.store.setting(SETTING) or {}
        return saved if isinstance(saved, dict) else {}

    @contextlib.contextmanager
    def changing(self):
        """While who sends on is being changed. Taken before the store's own lock, never inside a change of it."""
        with self._edit:
            yield

    def _save(self, saved):
        self.store.set_setting(SETTING, saved)

    @staticmethod
    def _safe(address):
        """Whether a token may go to ``address``: one kept before plain http was refused (:func:`api_root`) may not be."""
        return urllib.parse.urlsplit(address).scheme == "https" or is_private(address)

    def _keys(self, user):
        saved = self.relays().get(user)
        if not saved or saved.get("paused") or self.vault is None:
            return None
        address = saved.get("address") or HOME
        return {"token": self.vault.open(saved.get("token")) if self._safe(address) else None, "address": address,
                "name": saved.get("name") or "", "since": saved.get("since")}  # since: another one once connected again

    def status(self, user):
        """``{"connected", "name", "place", "paused", "waiting", "sent", "turned_away", "error"}``; never the token."""
        saved = self.relays().get(user)
        stamp = (self.listens.changes, self._marked)
        kept = self._counts
        if kept is None or kept[0] != stamp:
            found = {}
            for r in self.store._rows("SELECT user, lb_relayed, COUNT(*) AS n FROM listens WHERE lb_relayed IS NOT NULL "
                                      "GROUP BY user, lb_relayed"):
                found.setdefault(r["user"], {})[r["lb_relayed"]] = r["n"]
            kept = self._counts = (stamp, found)
        counts, saved = kept[1].get(user, {}), saved or {}
        return {"connected": bool(saved), "name": saved.get("name"), "paused": bool(saved.get("paused")),
                "place": place(saved.get("address") or HOME), "waiting": counts.get(WAITING, 0),
                "sent": counts.get(SENT, 0), "turned_away": counts.get(TURNED_AWAY, 0),
                "error": (self.trouble.get(user) or {}).get("error")}

    def connect(self, user, token, address=""):
        """Keeps ``user``'s token once the server took it. Listens from now on are sent on. :class:`ListenBrainzError`
        says why not."""
        user, token = self.listens.who(user), str(token or "").strip()
        if not token or not token.isascii() or not token.isprintable():
            raise ValueError("The user token is needed: it's on ListenBrainz's settings page")
        if self.vault is None:
            raise ValueError("Secrets can't be kept here")
        address = api_root(address)
        name = self.client.user({"token": token, "address": address})
        with self._edit, self.store._write():
            self._save({**self.relays(), user: {"token": self.vault.seal(token), "address": address, "name": name,
                                                "since": int(self.listens.now())}})
            self._let_go(user)  # what waited for another account doesn't go to this one
        self._event(user, f"are sent on to {place(address)}{f' ({name})' if name else ''} from now on")
        return self.status(user)

    def pause(self, user, paused):
        """Switches sending on off (``paused``) or on again, keeping the token. Listens while it's off are never sent.
        False when they aren't connected."""
        user = self.listens.who(user)
        with self._edit, self.store._write():
            saved = self.relays()
            if user not in saved:
                return False
            mine = {k: v for k, v in saved[user].items() if k != "paused"}
            self._save({**saved, user: {**mine, "paused": True} if paused else {**mine, "since": int(self.listens.now())}})
            if paused:
                self._let_go(user)
        self.trouble.pop(user, None)
        self._event(user, f"are {'no longer' if paused else 'again'} sent on to {place(mine.get('address') or HOME)}"
                    + (" (switched off, still connected)" if paused else ""))
        return True

    def disconnect(self, user):
        user = self.listens.who(user)
        with self._edit, self.store._write():
            saved = dict(self.relays())
            mine = saved.pop(user, None)
            if mine is None:
                return False
            self._save(saved)
            self._let_go(user)
        self._event(user, f"are no longer sent on to {place(mine.get('address') or HOME)}")
        return True

    def renamed(self, old, new):
        """``old``'s listens became ``new``'s: sending on moves too, unless ``new`` has its own, and so do the listens
        since it was connected. Only those: what waited for ``old``'s account from before then isn't for ``new``'s. Called
        inside the change that moves the listens (:meth:`changing`)."""
        with self._edit, self.store._write():
            saved = dict(self.relays())
            if old in saved:
                mine = saved.pop(old)
                saved.setdefault(new, mine)
                self._save(saved)
            mine = saved.get(new) or {}
            if mine and not mine.get("paused"):
                since = mine.get("since") or 0
                self.store.db.execute("UPDATE listens SET lb_relayed=0 WHERE user=? AND source IN (?, ?) AND "
                                      "lb_relayed IS NULL AND at>=?", (new, *RELAYED, since))
                self.store.db.execute("UPDATE listens SET lb_relayed=NULL WHERE user=? AND lb_relayed=0 AND at<?", (new, since))
            else:
                self.store.db.execute("UPDATE listens SET lb_relayed=NULL WHERE user=? AND lb_relayed=0", (new,))
            self._marked += 1

    def _let_go(self, user):
        """What was waiting stays here."""
        with self.store._write():
            self.store.db.execute("UPDATE listens SET lb_relayed=NULL WHERE user=? AND lb_relayed=0", (user,))
        self._marked += 1
        self._came.pop(user, None)
        self._said.pop(user, None)  # another account hasn't heard what's playing
        self.trouble.pop(user, None)

    def _event(self, user, what):
        self.store.event(f"Listens{' of ' + user if user else ''} {what}")

    # ---- listens ----

    def since(self, user, source):
        """From when ``user``'s listens from ``source`` are sent on; None when they aren't."""
        mine = self.relays().get(user)
        if source not in RELAYED or not mine or mine.get("paused"):
            return None
        return mine.get("since") or 0

    def came(self, user):
        """New listens of ``user``'s were kept: sending waits a moment (:data:`SETTLE`)."""
        now = self.listens.now()
        self._came[user] = (self._came.get(user, (now,))[0], now)

    def _settled(self, user):
        """Whether ``user``'s new listens have waited long enough. A clock set back doesn't hold them up."""
        now = self.listens.now()
        first, last = self._came.get(user, (0, 0))
        return not (0 <= now - last < SETTLE and 0 <= now - first < SETTLE_MOST)

    def playing(self, user, playing):
        """Says on what's playing, in the background."""
        now, song = self.listens.now(), (key(playing["artist"]), key(playing["title"]))
        with self._edit:  # the account too: another one has been told nothing yet
            keys = self._keys(user)
            if not keys or not keys["token"]:
                return
            before = self._said.get(user)
            if before and before[0] == song and 0 <= now - before[1] < SAME_PLAYING:
                return
            self._said[user] = (song, now)
            self._next[user] = (keys, playing)  # in place of one that still waits: only the latest is playing
            if user in self._saying:
                return
            self._saying.add(user)
        threading.Thread(target=self._say_the_next, args=(user,), name="listenbrainz-now", daemon=True).start()

    def _say_the_next(self, user):
        """Says on what ``user`` is playing until there's nothing newer: one at a time, however fast the songs change."""
        while True:
            with self._edit:
                if user not in self._next:
                    self._saying.discard(user)
                    return
                keys, playing = self._next.pop(user)
            try:
                self._say_playing(user, keys, playing)
            except Exception:  # the next song is said all the same
                _log.exception("What %s is playing wasn't said on", user or "the listener")

    def _say_playing(self, user, keys, playing):
        try:
            self.client.now_playing(keys, playing, lambda: self._keys(user) == keys and user not in self._next)
            if (self.trouble.get(user) or {}).get("playing"):
                self.trouble.pop(user, None)
        except NoLonger:
            pass
        except ListenBrainzError as e:
            self.trouble[user] = {"error": f"{place(keys['address'])} wasn't told what's playing: {e}", "playing": True}
            _log.warning("What %s is playing wasn't said on: %s", user or "the listener", e)

    def relay(self):
        """Sends the waiting listens on, oldest first: ``{listener: sent}``. What can't be taken now stays waiting."""
        sent = {}
        with self._sending:
            for user in list(self.relays()):
                keys = self._keys(user)
                if keys and not keys["token"]:
                    self.trouble[user] = {"error": "The token can't be read any more: connect again" if self._safe(keys["address"]) else
                                          "That address needs https:// now: connect again"}
                elif keys and self._settled(user):
                    self._came.pop(user, None)
                    sent[user] = self._relay_user(user, keys)
        return sent

    def _relay_user(self, user, keys):
        sent = []  # how many at a time: those of a batch that went before the rest failed count too
        while self._keys(user) == keys:  # disconnected, or another account, meanwhile: the rest isn't this one's
            rows = self.store._rows("SELECT id, at, artist, title, album, album_artist, duration, source, client FROM listens "
                                    "WHERE user=? AND lb_relayed=0 ORDER BY at LIMIT ?", (user, Client.MOST))
            if not rows:
                break
            try:
                there = self._there_already(keys, rows)
                self._mark(user, keys, [r for r in rows if r["id"] in there], SENT)
                left = [r for r in rows if r["id"] not in there]
                if left:
                    self._send(user, keys, left, sent)
                else:
                    self.trouble.pop(user, None)  # it answered, and has them all
            except ListenBrainzError as e:
                self.trouble[user] = {"error": f"{e}: connect again" if e.code in (401, 403) else f"{e} (tried again later)"}
                _log.warning("Sending listens on for %s: %s", user or "the listener", e)
                break
        if sent:
            _log.info("Sent %d listens on to %s for %s", sum(sent), place(keys["address"]), user or "the listener")
        return sum(sent)

    def _there_already(self, keys, rows):
        """The ids of the ``rows`` the account has already: the same song, within half its length. A server lists so many at
        once, so it's asked on until they reach back to the oldest of the ``rows``."""
        if not keys["name"]:
            return set()
        try:
            kept, before, oldest = set(), rows[-1]["at"] + TYPICAL_SECONDS, None
            while True:
                more = set(self.client.listens(keys, before)) - kept
                if more:
                    kept |= more
                    oldest = int(min(at for at, _, _ in more))
                    if oldest <= rows[0]["at"] - TYPICAL_SECONDS:
                        break
                    before = oldest + 1  # the others of that second are asked for too
                elif oldest is not None and before > oldest:
                    before = oldest  # that second may fill all it lists at once: on to what's before it
                else:  # no older ones, or a server that always lists the same
                    break
        except ListenBrainzError as e:
            if e.code in (None, 429) or e.code >= 500:
                raise  # not now: tried again later, rather than sent without looking
            _log.debug("%s can't be asked for its listens: %s", place(keys["address"]), e)
            return set()
        theirs = {}
        for at, artist, title in kept:
            theirs.setdefault((key(artist) or artist, key(title) or title), []).append(at)
        found = set()
        for r in rows:
            near = min(r["duration"] or TYPICAL_SECONDS, TYPICAL_SECONDS) / 2
            names = {r["artist"], self.listens.first_artist(r["artist"])}  # others may name the first artist only
            if any(abs(at - r["at"]) < near for name in names
                   for at in theirs.get((key(name) or name, key(r["title"]) or r["title"]), ())):
                found.add(r["id"])
        return found

    def _send(self, user, keys, rows, sent):
        """Sends ``rows``, and adds how many were taken to ``sent``. One listen the server won't have turns the whole request down, so then
        each half is tried by itself, until only that one is left out."""
        try:
            self.client.submit(keys, rows, lambda: self._keys(user) == keys)
        except NoLonger:  # none of these; what an earlier half sent still counts
            return
        except ListenBrainzError as e:
            if e.code not in (400, 413):
                raise
            if len(rows) > 1:
                half = len(rows) // 2
                self._send(user, keys, rows[:half], sent)
                self._send(user, keys, rows[half:], sent)
                return
            self._mark(user, keys, rows, TURNED_AWAY)
            self.trouble[user] = {"error": str(e)}
            _log.warning("A listen of %s wasn't taken: %s", user or "the listener", e)
            return
        self._mark(user, keys, rows, SENT)
        self.trouble.pop(user, None)
        sent.append(len(rows))

    def _mark(self, user, keys, rows, state):
        """Keeps what became of ``rows`` at ``user``'s account (``keys``). Not for one that's another listener's by now, or
        when another account was connected: it still waits for that one. Nor for a new listen that got a removed one's id."""
        with self._edit, self.store._write():
            if rows and self._keys(user) == keys:
                self.store.db.executemany("UPDATE listens SET lb_relayed=? WHERE id=? AND user=? AND at=? AND artist=? AND title=? AND "
                                          "lb_relayed=0", [(state, r["id"], user, r["at"], r["artist"], r["title"]) for r in rows])
                self._marked += 1
