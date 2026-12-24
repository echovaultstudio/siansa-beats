"""The music servers Siansa Beats reads (0.23.0): Navidrome, Emby and Jellyfin, several of them,
and several users of one (each sees the libraries that user may).

All are added on the page (Setup › Music servers) and kept in the data folder. No password is kept as plain text
(0.24.0, :mod:`beats.vault`): Navidrome's is encrypted (it has to be said to Navidrome each time); Emby's and
Jellyfin's aren't kept at all, only the encrypted sign-in token the server gave. None is ever sent back, logged or put
in a report.

A Navidrome that offers API keys (0.65 and newer; any OpenSubsonic server that says ``apiKeyAuthentication``) is
signed in to with a key and with nothing else (0.100): a
password typed for it is refused with where to make the key. The key is kept encrypted, as the password was. A
server added by password before, and still on it, goes on working, and says on the page that it could change.

Until 0.24 the first server was the container's settings (``NAVIDROME_URL``, ``NAVIDROME_USER``,
``NAVIDROME_PASSWORD``). They're taken over once, as the server ``main`` (:meth:`Servers.take_from_container`), and
not read again: they can go from the YAML.

One of them is the default: asked first when the libraries are read, and the one a request means when it names none
(``?server=``), so an app that knows nothing of this keeps working.

Every server's songs share one catalogue: a song two of them have is analysed once (:mod:`beats.match`), and each
keeps its own id for it (:meth:`beats.store.Store.link_songs`).
"""

import json
import re
import threading
import time
import urllib.parse

from .mediabrowser import MediaBrowser
from .subsonic import ServerError, Subsonic

MAIN = "main"
KINDS = {"navidrome": "Navidrome", "emby": "Emby", "jellyfin": "Jellyfin"}
MOST = 12  # servers and users: more is a mistake
KEY_ONLY = ("This server signs in with an API key, which is safer than a password. In Navidrome, open your user's "
            "menu › Players & API keys, make a key for Siansa Beats, switch on Report Real Path for it, and paste "
            "the key here.")
ASK_AGAIN = 3600.0  # how long what a server said about API keys is believed (seconds)
ASK_SOON = 60.0  # and how soon it's asked again when it couldn't be asked


def make_client(kind, url, user, password, login=None, empty_password=False, api_key=""):
    """A server's client. ``login``: Emby's or Jellyfin's kept sign-in, ``(user id, token)``, in place of a password;
    ``empty_password``: its user has none; ``api_key``: Navidrome's, in place of its password."""
    if kind == "navidrome":
        return Subsonic(url, user, password, api_key=api_key)
    if kind in ("emby", "jellyfin"):
        return MediaBrowser(url, user, password, jellyfin=kind == "jellyfin",
                            empty_password=empty_password).signed_in(*(login or (None, None)))
    raise ValueError(f"kind is one of: {', '.join(KINDS)}")


def same_place(a, b):
    """Whether two addresses are the same server (``http://nas:4533/`` and ``http://NAS:4533``)."""
    def parts(url):
        u = urllib.parse.urlsplit(url if "//" in (url or "") else "//" + (url or ""))
        return (u.hostname or "").lower(), u.port or (443 if u.scheme == "https" else 80), u.path.rstrip("/")

    return parts(a) == parts(b)


class Servers:
    def __init__(self, store, config, vault):
        self.store, self.config, self.vault = store, config, vault
        self._clients = {}
        self._offers = {}  # an address -> (when asked, whether it offers API keys)
        self._lock = threading.RLock()
        self.take_from_container()

    # ---- which there are ----

    def _saved(self):
        return [s for s in self.store.setting("servers") or [] if isinstance(s, dict) and s.get("id")]

    def take_from_container(self):
        """Once: the container's ``NAVIDROME_…`` settings become the server ``main``, its password encrypted, and a
        password kept as plain text by 0.23 is encrypted. True when the container's settings were taken."""
        saved, changed = self._saved(), False
        for s in saved:  # 0.23 kept the page's servers' passwords as they were typed
            if "password" in s:
                s["secret"] = self.vault.seal(s.pop("password"))
                changed = True
        c, taken = self.config, False
        if c.navidrome_url and not self.store.setting("container_taken") and not any(s["id"] == MAIN for s in saved):
            saved.insert(0, {"id": MAIN, "kind": "navidrome", "name": self.store.setting("main_name") or "Navidrome",
                             "url": c.navidrome_url.rstrip("/"), "user": c.navidrome_user,
                             "secret": self.vault.seal(c.navidrome_password)})
            changed = taken = True
        if changed:
            self.store.set_setting("servers", saved)
        if c.navidrome_url:
            self.store.set_setting("container_taken", True)
        return taken

    def all(self):
        """Every server: ``[{"id", "kind", "name", "url", "user", "password", "api_key", "login"}]``, the password or
        the API key (Navidrome's, one or the other) and the sign-in (Emby's and Jellyfin's ``(user id, token)``) as
        they're needed, never to be shown."""
        out = []
        for s in self._saved():
            login = None
            if s.get("login"):
                try:
                    kept = json.loads(self.vault.open(s["login"]) or "null") or {}
                    login = (kept.get("user_id"), kept.get("token")) if kept.get("token") else None
                except ValueError:
                    login = None
            secret, by_key = self.vault.open(s.get("secret")), s.get("auth") == "key"
            out.append({"id": s["id"], "kind": s["kind"], "name": s["name"], "url": s["url"], "user": s["user"],
                        "password": "" if by_key else secret, "api_key": secret if by_key else "", "by_key": by_key,
                        "login": login, "empty_password": bool(s.get("empty_password"))})
        return out

    def get(self, server_id):
        return next((s for s in self.all() if s["id"] == server_id), None)

    @property
    def default_id(self):
        ids = [s["id"] for s in self.all()]
        chosen = self.store.setting("default_server")
        return chosen if chosen in ids else (ids[0] if ids else MAIN)

    def of_listener(self, user):
        """The id of the one server whose login is listener ``user`` (any case: the phone's "kids" is the server's
        "Kids"); None when no server's is, or more than one's. A request about a listener that names no server is about
        this one: their mixes and their sound are found among their own songs, not the default server's."""
        name = str(user or "").strip().casefold()
        mine = [s["id"] for s in self.all() if name and str(s.get("user") or "").strip().casefold() == name]
        return mine[0] if len(mine) == 1 else None

    def find(self, asked):
        """The id of the server a request names (its id or its name, any case), the default's for none; None when
        there's no such server."""
        if asked is None or not str(asked).strip():
            return self.default_id
        asked = str(asked).strip()
        servers = self.all()
        for s in servers:
            if s["id"] == asked:
                return s["id"]
        named = [s["id"] for s in servers if s["name"].casefold() == asked.casefold()]
        return named[0] if len(named) == 1 else None

    def several(self):
        return len(self.all()) > 1

    def public(self, server):
        """A server as the page and the app see it: never its password or its key."""
        by_password = server["kind"] == "navidrome" and not server.get("by_key")
        return {"id": server["id"], "kind": server["kind"], "name": server["name"], "url": server["url"],
                "user": server["user"], "default": server["id"] == self.default_id,
                # Whether it can still sign in: False when its secret was encrypted with a key that's gone.
                "signed_in": bool(server.get("password") or server.get("login") or server.get("api_key")),
                # How (0.100): "key" (an API key), "password", or "sign-in" (the token Emby or Jellyfin gave).
                "auth": "key" if server.get("by_key") else "password" if by_password else "sign-in",
                # A Navidrome still on its password that would take a key: the page says it could change.
                "offers_keys": bool(by_password and self.offers(server["url"]))}

    def offers(self, url, wait=False):
        """Whether the Navidrome at ``url`` signs in with API keys: True, False, or None when it couldn't be asked.

        Only an answer the server gave is believed, for an hour. With ``wait`` (a sign-in, where the answer decides
        whether a password is taken) the server is asked now unless it said yes within the hour: an old no isn't
        enough to say a password to it (it may have been updated since), and one that can't be asked gives None
        rather than a guess (Gitar's review of #247). Without ``wait`` (the page's list, drawn every few seconds) the
        last answer is given at once, and the asking is done on the side, a minute apart at most."""
        with self._lock:
            known = self._offers.setdefault(url, {"at": None, "said": None, "asking": False})
            age = None if known["at"] is None else time.monotonic() - known["at"]
            if age is not None and age < ASK_AGAIN and (known["said"] is True or (known["said"] is False and not wait)):
                return known["said"]
            if not wait:
                if not known["asking"] and (age is None or known["said"] is not None or age >= ASK_SOON):
                    known["asking"] = True
                    threading.Thread(target=self._ask_offers, args=(url,), name="beats-server-keys", daemon=True).start()
                return known["said"]
        return self._ask_offers(url)

    def _ask_offers(self, url):
        said = Subsonic(url, "", "", timeout=8.0).offers_keys()
        with self._lock:
            self._offers[url] = {"at": time.monotonic(), "said": said, "asking": False}
        return said

    def client(self, server_id=None):
        """The server's client (kept: it holds its login). A stand-in that says so for one that isn't there."""
        server_id = server_id or self.default_id
        with self._lock:
            server = self.get(server_id)
            if server is None:
                return Subsonic("", "", "")
            key = (server["kind"], server["url"], server["user"], server["password"], server["login"],
                   server["empty_password"], server["api_key"])
            kept = self._clients.get(server_id)
            if kept is None or kept[0] != key:
                kept = (key, make_client(*key))
                self._clients[server_id] = kept
            return kept[1]

    def twins(self, server_id):
        """The other users of the same server (same kind and address): its songs have the same ids for all of them."""
        me = self.get(server_id)
        if me is None:
            return []
        return [s["id"] for s in self.all() if s["id"] != server_id and s["kind"] == me["kind"]
                and same_place(s["url"], me["url"])]

    # ---- changing them (from the page) ----

    @staticmethod
    def _place(kind, url):
        """The kind and the address, checked and cleaned."""
        kind = str(kind or "").strip().lower()
        if kind not in KINDS:
            raise ValueError(f"kind is one of: {', '.join(KINDS)}")
        url = clean_url(url)
        if not re.match(r"^https?://[^\s/]+", url):
            raise ValueError("The address starts with http:// or https://")
        return kind, url

    def _check(self, kind, name, url, user, password, but=None):
        (kind, url), user = self._place(kind, url), str(user or "").strip()
        if not user:
            raise ValueError("A user name is needed")
        if not password and kind == "navidrome":
            raise ValueError("Its password is needed")
        name = " ".join(str(name or "").split())[:60] or f"{KINDS[kind]} ({user})"
        for s in self.all():
            if s["id"] == but:
                continue
            if s["kind"] == kind and same_place(s["url"], url) and s["user"].casefold() == user.casefold():
                raise ValueError(f"{s['user']} of that {KINDS[kind]} is already here, as {s['name']}")
        for s in self.all():
            if s["id"] != but and s["name"].casefold() == name.casefold():
                raise ValueError(f"There's already a server named {s['name']}")
        return kind, name, url, user

    def test(self, kind, url, user, password, api_key=""):
        """Asks the server and logs in: ``{"version", "type", "libraries", "url"}`` (``url``: the address that answered,
        which may have ``/emby`` added), with ``"user"`` for an API key (whose it is). :class:`ServerError` says why
        not."""
        kind, url = self._place(kind, url)
        api_key = str(api_key or "").strip() if kind == "navidrome" else ""
        if not api_key:
            if not str(user or "").strip():
                raise ValueError("A user name is needed")
            if not password and kind == "navidrome":
                raise ValueError("Its password is needed")
        return self._signed_in(kind, url, str(user or "").strip(), password or "", device="siansa-beats-test",
                               api_key=api_key)[0]

    def _signed_in(self, kind, url, user, password, device=None, api_key=""):
        """Signs in to check a server: ``(what it is and has, what to keep for it)``. What's kept is never the password
        or the key as it was typed: Navidrome's encrypted, or the encrypted token Emby or Jellyfin gave for it.

        A Navidrome that offers API keys is signed in to with one and nothing else (0.100): a password for it is
        refused (:data:`KEY_ONLY`), and the user is whoever the key belongs to."""
        if kind == "navidrome" and api_key:
            client = make_client(kind, url, "", "", api_key=api_key)
            info, user = client.ping(), client.whose_key()
            if not user:
                raise ServerError("The server took the key but didn't say whose it is")
            info = {**info, "libraries": client.libraries(), "url": client.url, "user": user}
            return info, {"secret": self.vault.seal(api_key), "auth": "key", "user": user, "url": client.url}
        if kind == "navidrome":
            offers = self.offers(url, wait=True)
            if offers is None:  # not a no: its password isn't said to it until it has answered
                raise ServerError("The server didn't answer whether it signs in with API keys: try again when it's up")
            if offers:
                raise ValueError(KEY_ONLY)
        client = make_client(kind, url, user, password, empty_password=not password)
        if device and hasattr(client, "device"):
            client.device = device  # a check: as another device, so the kept sign-in goes on working
        got = []
        if kind != "navidrome":
            client.on_login = lambda user_id, token: got.append({"user_id": user_id, "token": token})
        info = client.ping()
        info = {**info, "libraries": client.libraries(), "url": client.url}
        if kind == "navidrome":
            return info, {"secret": self.vault.seal(password), "url": client.url}
        if not got:
            raise ServerError(f"{KINDS[kind]} refused the login")
        return info, {"login": self.vault.seal(json.dumps(got[-1])), "url": client.url,
                      **({"empty_password": True} if not password else {})}

    def add(self, kind, name, url, user, password, api_key=""):
        """Adds a server (or another user of one) once it answers and takes the login: its public form. With an
        ``api_key`` (Navidrome's) no user or password is needed: the key says whose it is."""
        with self._lock:
            kind, url = self._place(kind, url)
            api_key = str(api_key or "").strip() if kind == "navidrome" else ""
            saved = self._saved()
            if len(saved) >= MOST:
                raise ValueError(f"At most {MOST} servers")
            if api_key:  # signed in first: only then is its user known, to see it isn't here already
                _, keep = self._signed_in(kind, url, "", "", api_key=api_key)
                kind, name, url, user = self._check(kind, name, url, keep.pop("user"), "its key")
            else:
                kind, name, url, user = self._check(kind, name, url, user, password)
                _, keep = self._signed_in(kind, url, user, password)
            url = keep.pop("url")
            taken = {s["id"] for s in saved}
            server_id = next(i for i in (kind if n == 1 else f"{kind}-{n}" for n in range(1, MOST * 2)) if i not in taken)
            self.store.set_setting("servers", saved + [{"id": server_id, "kind": kind, "name": name, "url": url,
                                                        "user": user, **keep}])
            return self.public(self.get(server_id))

    def update(self, server_id, name=None, url=None, user=None, password=None, api_key=""):
        """Changes a server: its name alone, or its address or login too. A new address or user needs the password
        (or Navidrome's API key) again: what's kept isn't said to another address unasked. The password or the key
        alone signs in again, for a server that stopped taking the kept sign-in, and a key is how a Navidrome still on
        its password changes to one."""
        with self._lock:
            server = self.get(server_id)
            if server is None:
                raise KeyError(server_id)
            url = str(url or "").strip().rstrip("/") or server["url"]
            api_key = str(api_key or "").strip() if server["kind"] == "navidrome" else ""
            user = server["user"] if api_key else str(user or "").strip() or server["user"]
            moved = url != server["url"] or user != server["user"]
            if moved and not password and not api_key:
                raise ValueError("Its API key is needed to change its address" if server.get("by_key")
                                 else "Its password is needed to change its address or user")
            keep = {}
            if api_key:  # the key says whose it is: that user, at that address, mustn't be here already
                _, keep = self._signed_in(server["kind"], self._place(server["kind"], url)[1], "", "", api_key=api_key)
                user = keep.pop("user")
            kind, name, url, user = self._check(server["kind"], name or server["name"], url, user,
                                                password or "kept", but=server_id)
            if password and not api_key:
                _, keep = self._signed_in(kind, url, user, password)
            if keep:
                url = keep.pop("url")
            self.store.set_setting("servers", [
                {**{k: v for k, v in s.items() if k not in (("secret", "login", "auth", "empty_password") if keep else ())},
                 "name": name, "url": url, "user": user, **keep} if s["id"] == server_id else s
                for s in self._saved()])
            self._clients.pop(server_id, None)
            return self.public(self.get(server_id))

    def remove(self, server_id):
        """Takes a server away, with its songs' ids there; songs only it had go with it. The number of songs
        forgotten."""
        with self._lock:
            if self.get(server_id) is None:
                raise KeyError(server_id)
            self.store.set_setting("servers", [s for s in self._saved() if s["id"] != server_id])
            self._clients.pop(server_id, None)
            if self.store.setting("default_server") == server_id:
                self.store.set_setting("default_server", None)
            self.store.set_setting(folders_key(server_id), None)
            return self.store.remove_server(server_id)

    def set_default(self, server_id):
        if self.get(server_id) is None:
            raise KeyError(server_id)
        self.store.set_setting("default_server", server_id)


def clean_url(url):
    """A server's address as typed or pasted, cleaned: what the browser showed (``http://nas:8096/web/index.html#!/home``,
    ``http://nas:4533/app/#/album``) is cut back to the server itself."""
    url = re.split(r"[#?]", str(url or "").strip(), maxsplit=1)[0].rstrip("/")
    return re.sub(r"(/web(/index\.html)?|/app|/index\.html)$", "", url, flags=re.I).rstrip("/")


def folders_key(server_id):
    """Where a server's chosen libraries are kept: ``folders`` for the container's own, as before 0.23."""
    return "folders" if server_id == MAIN else f"folders:{server_id}"


__all__ = ["KINDS", "MAIN", "ServerError", "Servers", "folders_key", "make_client", "same_place"]
