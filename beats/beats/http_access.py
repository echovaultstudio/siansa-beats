"""Who a request is from and what it may do: the home network, the page's password and sessions, the apps' keys.

Moved out of beats/server.py (1.2.2): nothing here changed in the move.
"""
import base64
import time
import urllib.parse
from http import HTTPStatus

from . import log
from .app import SESSION_SECONDS
from .devices import check_number, home_network, public_key

_log = log.get("server")

SESSION_COOKIE = "beats_session"
# Said to a request from outside the home network while the page has no password (1.0.1).
NO_PASSWORD_YET = "Siansa Beats has no password yet. Set one on its page from your home network to reach it from elsewhere."


class Access:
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
            return self._from_home() and self._from_this_page()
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

    def _from_this_page(self):
        """False for what another site's page has a browser at home ask for. A browser says which page a change comes from
        (``Origin``); an app or a script says nothing, and is no other site. By name and port: another port is another
        page, so a proxy in front passes on the address as the browser has it (``Host`` or ``X-Forwarded-Host``)."""
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        if self.headers.get("Sec-Fetch-Site"):  # the browser's own word, whatever name a proxy passes on
            return self.headers["Sec-Fetch-Site"] == "same-origin"
        if origin.startswith("http:") and self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower() == "https":
            return False  # the proxy got this over https: a page of the same name over http is another page
        places, usual = [], 443 if origin.startswith("https:") else 80  # a browser leaves the usual port out
        for address in (origin, *("//" + self.headers.get(h, "").split(",")[0].strip() for h in ("Host", "X-Forwarded-Host"))):
            try:
                parts = urllib.parse.urlsplit(address)
                places.append((parts.hostname, parts.port or usual) if parts.hostname else None)
            except ValueError:
                places.append(None)
        return places[0] is not None and places[0] in places[1:]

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

    def _tv_check(self, pk):
        """The six digits a device shows for its public key (0.97), or 400 when ``pk`` isn't one."""
        raw = public_key(pk if isinstance(pk, str) else "")
        if not raw:
            return self._error(HTTPStatus.BAD_REQUEST, "This isn't a Siansa device's code")
        return self._json({"check": check_number(raw)})
