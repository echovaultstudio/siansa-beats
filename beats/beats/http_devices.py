"""Servers and devices: adding and changing music servers, adding a TV or phone.

Moved out of beats/server.py (1.2.2): nothing here changed in the move.
"""

import re
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus

from . import log
from .devices import claim_code, public_key, seal_for
from .servers import KINDS
from .subsonic import ServerError

_log = log.get("server")
def _id(text):
    import urllib.parse

    return urllib.parse.unquote(text)


class Devices:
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
