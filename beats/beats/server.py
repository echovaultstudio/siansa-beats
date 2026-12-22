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
import contextlib
import csv
import hashlib
import io
import json
import os

import numpy as np
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gzip

from . import __version__, api_v1, grid, loudness, rest, web
from .checks import Checks
from .clean import Cleaner
from .devices import Devices, check_number, claim_code, home_network, public_key, seal_for
from . import backups as backups_module
from .backups import Backups
from .requests import Requests
from .servers import KINDS, MAIN, Servers, folders_key
from .store import Store
from .vault import Vault
from .subsonic import ServerError, SubsonicError
from .worker import Worker
from . import cover as cover_module
from . import genres as genres_module
from . import log
from . import memory as memory_module
from . import mixes as mixes_module
from . import traits as traits_module

_log = log.get("server")

# A song scores a style this or more: the sound is sure of it (for the log and the app's radio, which prefers these).
SURE = 0.4

# The pages (0.99: each one's styles and script are files of their own, beats/web.py): "page", "signin" (shown instead
# of the page until signed in, 0.43) and "add_tv" (a Siansa TV's QR code opens it, 0.96).
SITE = web.Site()
# A page's styles, script or icon, by the name the page gave it: "static/" and one plain file name, nothing else.
STATIC_FILE = re.compile(r"(?:^|/)static/([A-Za-z0-9_.-]{1,80})$")
SESSION_COOKIE = "beats_session"
SESSION_SECONDS = 30 * 24 * 3600  # how long a browser stays signed in
# Said to a request from outside the home network while the page has no password (1.0.1).
NO_PASSWORD_YET = "Siansa Beats has no password yet. Set one on its page from your home network to reach it from elsewhere."
LISTENBRAINZ_PREFIX = "/apis/listenbrainz/"  # other apps' scrobbles, with a listener's token (1.1)
SIGN_IN_TRIES, SIGN_IN_WITHIN = 5, 60.0  # wrong passwords from one address before it must wait, and for how long
PASSTHROUGH = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")


def _length(answer):
    """An answer's ``Content-Length``, or None when it isn't said (sent in chunks)."""
    try:
        return int(answer.headers.get("Content-Length"))
    except (TypeError, ValueError):
        return None


class Config:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.navidrome_url = env.get("NAVIDROME_URL", "")
        self.navidrome_user = env.get("NAVIDROME_USER", "")
        self.navidrome_password = env.get("NAVIDROME_PASSWORD", "")
        self.model = env.get("BEATS_MODEL", "final0")
        self.device = env.get("BEATS_DEVICE", "auto")
        self.float16 = env.get("BEATS_FLOAT16", "").strip().lower() in ("1", "true", "yes", "on")
        self.threads = int(env.get("BEATS_THREADS", "0") or 0)
        self.style_threads = int(env.get("STYLE_THREADS", "2") or 2)
        # auto (half precision on a GPU with tensor cores), fp16 or fp32 (0.41).
        self.style_precision = env.get("STYLE_PRECISION", "auto")
        # Taken over once into the data folder, hashed (0.24.0): the page sets them since (Setup › Access).
        self.password = env.get("BEATS_PASSWORD", "")
        self.api_key = env.get("BEATS_API_KEY", "")
        # The key the secrets Siansa Beats has to say to other servers are encrypted with, kept out of the data folder;
        # without it, a key file there. And the way back in when the page's password is forgotten.
        self.secret_key = env.get("BEATS_SECRET_KEY", "")
        self.reset_access = env.get("BEATS_RESET_ACCESS", "").strip().lower() in ("1", "true", "yes", "on")
        # The names of the secrets the container still has, for the page to say they can go from the YAML.
        # AUDIOMUSE_URL and AUDIOMUSE_TOKEN among them: nothing reads them since 0.43.
        self.secrets_left = [k for k in ("NAVIDROME_PASSWORD", "BEATS_PASSWORD", "BEATS_API_KEY", "AUDIOMUSE_URL",
                                         "AUDIOMUSE_TOKEN") if env.get(k)]
        self.data_dir = env.get("DATA_DIR", "/data")
        self.models_dir = env.get("MODELS_DIR", "/models")
        self.port = int(env.get("PORT", "8090"))
        self.log_level = env.get("LOG_LEVEL", "info")
        # Siansa Beats as an OpenSubsonic server for other apps (0.70, beats.rest): on unless switched off.
        self.opensubsonic = env.get("BEATS_OPENSUBSONIC", "on").strip().lower() not in ("0", "false", "no", "off")
        # The daily copies of the database kept in the data folder (1.2.0, beats.copies); 0 makes none.
        try:
            self.db_copies = max(0, int(env.get("BEATS_DB_COPIES", "") or 3))
        except ValueError:
            self.db_copies = 3


class Kept:
    """A value worked out now and then and handed out at once (a phone waited ~10 s for the genres while songs
    were being analysed, 10 Nov). The first ask works it out. Once ``changes()`` says the data changed, or it's older
    than ``seconds``, it's worked out again in a thread, waiting at most ``WAIT`` for it: a quiet database answers in
    time, so the answer is fresh; a busy one doesn't hold the page up, and the last answer is handed out meanwhile."""

    WAIT = 0.5
    # A changed answer that took SLOW seconds or more to work out isn't worked out again sooner than SPARE times
    # what it took, SPARED seconds at most (0.101.1: GET /api/status 1.2 s at every
    # ask). On a big library a count over all songs takes a second or so, and anything written anywhere set all of
    # them off again at each ask, two seconds apart: the database's readers were never free. A quicker one is
    # worked out at every change, as before.
    SLOW, SPARE, SPARED = 0.1, 10.0, 5.0
    # No more than this many are worked out at once: the store has four readers, and the rest stay free for the
    # quick reads every request makes.
    _room = threading.BoundedSemaphore(2)

    # While set for a thread (:meth:`hurried`), its asks don't wait at all: the Overview's status asks seven kept
    # answers one after the other, and waiting up to WAIT on each kept the page ~3.5 s.
    _hurry = threading.local()

    @classmethod
    @contextlib.contextmanager
    def hurried(cls):
        """Within it, a stale kept answer is handed out at once and worked out again behind it; what it yields lists
        the answers being worked out again, for :meth:`settle`."""
        before = getattr(cls._hurry, "on", False), getattr(cls._hurry, "started", None)
        cls._hurry.on, cls._hurry.started = True, []
        try:
            yield cls._hurry.started
        finally:
            cls._hurry.on, cls._hurry.started = before

    @classmethod
    def settle(cls, started, wait=None):
        """Waits for the answers in ``started`` together, at most ``wait`` (:data:`WAIT`) in all, not each."""
        wait = cls.WAIT if wait is None else wait
        end = time.monotonic() + wait
        for kept in started:
            # Not for one that took longer than the wait the last time, or has been at it for longer already
            # (0.101.1): it won't be there, and the wait was spent at every ask for nothing. Its new answer is in a
            # later one.
            if kept.took <= wait and not (kept._refreshing and time.monotonic() - kept._began > wait):
                kept._done.wait(max(0.0, end - time.monotonic()))

    def __init__(self, work, seconds, changes=lambda: 0, name=""):
        self.work, self.seconds, self.changes, self.name = work, seconds, changes, name
        self.value, self.at, self.seen = None, 0.0, None
        self.took = 0.0  # how long it took to work out, the last time
        self._began = 0.0  # when working it out again was asked for
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._refreshing = False

    def get(self):
        if self.value is None:
            with self._lock:
                if self.value is None:
                    seen, started = self.changes(), time.monotonic()
                    self.value, self.at, self.seen = self.work(), time.monotonic(), seen
                    self.took = self.at - started
            return self.value
        age = time.monotonic() - self.at
        spared = min(self.SPARED, self.SPARE * self.took) if self.took >= self.SLOW else 0.0
        changed = self.changes() != self.seen
        if age > self.seconds or (changed and age >= spared):
            if getattr(Kept._hurry, "on", False):
                self.refresh(wait=0.0)
                Kept._hurry.started.append(self)
            else:
                # Waited for only when it could be there in time and there's something new to wait for (0.101.2,
                # a real log: Genres took 1.5 s to open, half a second each for answers that take 0.8 and 3.5 s
                # to work out, and whose data hadn't changed: they had only got old).
                self.refresh(wait=self.WAIT if changed and self.took <= self.WAIT else 0.0)
        return self.value

    @property
    def fresh(self):
        """Whether the kept answer is of the data as it is now (nothing written since it was worked out)."""
        return self.value is not None and self.changes() == self.seen

    def refresh(self, wait=0.0):
        """Works it out again in a thread (one at a time), waiting at most ``wait`` seconds for it."""
        with self._lock:
            if not self._refreshing:
                self._refreshing, self._began = True, time.monotonic()
                self._done.clear()

                def run():
                    try:
                        with Kept._room:
                            seen, started = self.changes(), time.monotonic()
                            value = self.work()
                            self.value, self.at, self.seen = value, time.monotonic(), seen
                            self.took = self.at - started
                        if self.took >= self.SLOW and self.name:  # for the log at debug: which numbers are the slow ones
                            _log.debug("Worked out %s again in %.1fs (asked for %.1fs before)", self.name, self.took,
                                       started - self._began)
                    except Exception:
                        _log.exception("Working out a kept answer went wrong; the last one stays")
                    finally:
                        self._refreshing = False
                        self._done.set()

                threading.Thread(target=run, name="beats-kept", daemon=True).start()
        if wait:
            self._done.wait(wait)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


# What can be analysed again by itself (0.45), as the page names it.
AGAIN = {"beats": "Beats", "loudness": "Loudness and key", "sound": "Sound", "genres": "Genres", "vocals": "Vocals"}


class App:
    """Everything the handler needs, so the tests can make one with stand-ins."""

    def __init__(self, config, tracker=None, decode=None, measure=None, style=None, sound=None, words=None,
                 hearer=None, style_factory=None, fingerprinter=None):
        from . import analyser
        from . import style as style_module

        self.config = config
        os.makedirs(config.data_dir, exist_ok=True)
        self.store = Store(os.path.join(config.data_dir, "beats.db"))
        self.vault = Vault(config.data_dir, config.secret_key)
        self.devices = Devices(self.store)  # the TVs added from their QR code, each with a key of its own (0.96)
        self.backups = Backups(os.path.join(config.data_dir, "backups"))  # the apps' backups, locked on the device (0.102)
        self.servers = Servers(self.store, config, self.vault)
        self._take_from_container()
        self.tracker = tracker or analyser.BeatThis(config.model, config.device, config.models_dir, config.threads,
                                                    config.float16)
        if hasattr(self.tracker, "follow"):  # 0.75: Setup's Follow tempo changes (beats.casm), off by default
            self.tracker.follow = self.follows_tempo
        # The style model (0.39): the one chosen in Setup, Discogs-EffNet unless MAEST was picked (and is in the image).
        chosen = self.store.setting("style_model") or style_module.DEFAULT_MODEL
        spec = style_module.MODELS.get(chosen, style_module.MODELS[style_module.DEFAULT_MODEL])
        if not spec.available(config.models_dir) and style is None:
            spec = style_module.MODELS[style_module.DEFAULT_MODEL]
        self.style_factory = style_factory or (lambda chosen_spec: style_module.StyleModel(config.models_dir, config.style_threads, config.device, chosen_spec, config.style_precision))
        self.style = style if style is not None else self.style_factory(spec)
        # Music found by describing it in words (0.26): the text model, loaded when first searched.
        from .hear import Hearer
        from .words import Words

        self.words = words if words is not None else Words(config.models_dir)
        self._families = None  # beats.families.Families, made when first asked
        # How a song sounds, heard here (0.27) with the models AudioMuse-AI publishes (credited in the README).
        self.hearer = hearer if hearer is not None else Hearer(config.models_dir, self.words, config.threads)
        # How energetic each song is (0.35, beats.drive): from the sound kept for it; nothing without the model.
        from .drive import Arousal

        self.arousal = Arousal(config.models_dir, self.store, config.threads)
        # Sung or not, whose voice, moods, danceable (0.51, beats.traits): Essentia's models, from the same kept sound.
        from .traits import Traits

        self.traits = Traits(config.models_dir, self.store, config.threads)
        # Each end's neural fingerprint (0.78, beats.fingerprint): runs when its weights are in the image.
        from .fingerprint import Fingerprinter

        self.fingerprinter = fingerprinter if fingerprinter is not None else Fingerprinter(config.models_dir, config.device)
        self.worker = Worker(self.store, self.servers, self.tracker, decode or analyser.decode,
                             config.data_dir, config.model, measure, self.style, sound, self.hearer, self.fingerprinter)
        # Where each song's vocals are at its ends (0.60, beats.vocals): separated when nothing else is being done.
        from .vocals import Separator, Vocals

        self.vocals = Vocals(self.store, Separator(config.models_dir, config.device, config.threads), self.worker.download,
                             self.vocal_grid, lambda ids: {k: v["voice"] for k, v in self.traits.of(ids).items()},
                             # Only vocals (0.60.2): the rest is paused, and only a song still being worked on waits.
                             lambda: self.worker.busy() or (not self.vocals.alone and (self.store.has_queued()
                                                                                       or self.worker.paused)),
                             config.data_dir, voice_known=lambda: self.traits.available)
        self.vocals.done_alone = lambda: self.worker.pause(False)
        self.started = time.time()
        # Answers the page and the app ask for often, kept ready: the genre list and the styles' counts change with
        # each song heard (the page asks every 2 s).
        # One of each for every server looked at (its songs alone); with one server, for all the songs.
        self._kept, self._kept_lock = {}, threading.Lock()
        self._sign_in_tries, self._tries_lock = {}, threading.Lock()  # address -> when it said a wrong password
        from . import about as about_module

        self.about = about_module.Keeper(self.store, self.about_names)
        # What songs sound like (0.25), answered from here.
        from .sound import Sound

        self.sound = Sound(self.store)
        # What was listened to (0.29): from the app as it happens, from exports, and on to Last.fm.
        from .listens import Listens

        self.listens = Listens(self.store, self.vault)
        self._listening_zone = self.store.setting("listening_zone")
        # Mixes made from each listener's own listening (0.53): by when they listen, what, and the light outside.
        from .ai import Ai
        from .mixes import Mixes

        self.ai = Ai(self.store, self.vault)  # names the mixes (0.54), with the AI service set on the page
        self.mixes = Mixes(self.store, self.sound, self.listens, self.traits, self.arousal, ai=self.ai)
        from .portal import Portal

        self.portal = Portal(self.mixes, self.config.model)  # a stretch of the listening as things to play (1.3)
        self.rest = rest.Rest(self)  # the OpenSubsonic side (0.70)
        from .listenbrainz import ListenBrainz

        self.listenbrainz = ListenBrainz(self.store, self.listens)  # other apps' scrobbles (1.1, issue #274)
        self._mixes_ahead()
        # Discover (0.91): worked out once a night for each listener the app or the page asked for.
        from .discover import Discover

        self.discover = Discover(self.store, self.listens)
        self.requests = Requests()  # the request log (0.95)
        self._discover_nightly()
        from .copies import Copies

        self.copies = Copies(self.store, keep=config.db_copies)  # a copy of the database once a day (1.2.0)
        self._copies_daily()
        self.listens.warm(self.default_listener(), self._listening_zone)
        self.cleaner = Cleaner(self)  # cleaning the database (0.40): looked at first, removed as shown
        self.style_switch = None  # {"model", "model_name", "phase", "since", "songs", "doubted"} while a switch runs
        # Covers and artists' pictures for the listening page (0.30): the music server's own, kept in the data folder.
        from .art import Art

        self.art = Art(self.store, self.servers, config.data_dir)
        self.mixes.art = self.art  # a mix's cover is made from its own pictures (0.87)
        self.mixes.cover_dir = os.path.join(config.data_dir, "mix-covers")  # drawn once, kept over a restart (0.90)


    def vocal_grid(self, song_id):
        """``(downbeats, intro lock, outro lock, duration)`` in seconds of a song with its beats found (its steady
        grid's bars, as the app blends on them), for :mod:`beats.vocals`; None before its beats are found, False when
        they are but have no steady bars (0.60.3)."""
        full = self.store.result(song_id, self.config.model, with_beats=True)
        if not full:
            return None
        steady = self.steady_grid(full)
        if not steady or len(steady.get("downbeats") or []) < 2:
            return False
        kept = self.store.ends([song_id], self.config.model).get(song_id) or {}
        song = self.store.song(song_id) or {}
        downs = steady["downbeats"]
        duration = float(song.get("duration") or 0) or downs[-1] + 2.0
        lock = lambda ms: ms / 1000.0 if ms is not None else None  # noqa: E731
        return downs, lock(kept.get("intro_lock_ms")), lock(kept.get("outro_lock_ms")), duration

    def mind_memory_every_minute(self):
        """Every minute from the start: the models nobody has needed for a while are let go (:meth:`mind_memory`)."""
        def loop():
            while True:
                time.sleep(60)
                self.mind_memory()
                self.requests.tick()  # the pictures of the last minute, though no request came since

        threading.Thread(target=loop, name="memory-minder", daemon=True).start()

    def mind_memory(self):
        """Every minute: the text model goes when nobody has searched for a while, the models that analyse when
        there has been no song for a while (beats.memory); what they held goes back to the system."""
        from . import memory

        try:
            if self.words.unload_if_idle():
                memory.trim()
            self.worker.let_models_go_if_idle()
            if self.vocals.let_go_if_idle():
                memory.trim()
            if self.arousal.catch_up():  # songs heard since the last minute
                memory.trim()
            if self.traits.catch_up():
                memory.trim()
        except Exception as e:  # never the timer's end
            _log.debug("Minding the memory failed: %s", e)

    RELAY_EVERY = 30  # seconds between tries to send waiting listens on to Last.fm

    def relay_now_and_then(self):
        """Sends listens on to Last.fm in the background, for the listeners who connected it."""
        def loop():
            while True:
                time.sleep(self.RELAY_EVERY)
                try:
                    self.listens.relay()
                    self.listens.tidy()
                except Exception:  # nothing here may take the service down
                    _log.exception("Sending listens on to Last.fm went wrong")

        threading.Thread(target=loop, name="lastfm-relay", daemon=True).start()

    def default_listener(self):
        """Whose listening shows when no one is asked for: the first one with a name (the app's), else the first."""
        users = self.listens.users()
        return next((u["user"] for u in users if u["user"]), users[0]["user"] if users else "")

    def listening(self, user=None, year=None, month=None, tz=None):
        """The listening page: the listeners, and one's numbers for a month, a year or all time (the first listener's
        without one)."""
        users = self.listens.users()
        if user is None:  # the first one with a name (the app's), else the first
            user = next((u["user"] for u in users if u["user"]), users[0]["user"] if users else "")
        if tz and tz != self._listening_zone:  # remembered, to have all time's numbers ready after a restart
            self._listening_zone = tz
            self.store.set_setting("listening_zone", tz)
        answer = {"users": users, "importing": dict(self.listens.importing), "playing": self.listens.all_playing(),
                  "memory": self.listens.memory(),
                  **self.listens.summary(user, year, month, tz)}
        # Which song's cover and which song's artist picture each row shows ("cover", "face": a song id here, or
        # null for music that isn't in the library): the page asks /api/art for them as it shows them.
        def pictured(row, cover=True, face=False):
            row = dict(row)
            if cover:
                row["cover"] = self.art.song_for("cover", row.get("song"), row.get("artist"), row.get("album"))
            if face:
                row["face"] = self.art.song_for("artist", row.get("song"), row.get("artist"))
            return row

        top = answer["top"]
        answer["top"] = {"songs": [pictured(r) for r in top["songs"]], "albums": [pictured(r) for r in top["albums"]],
                         "artists": [pictured(r, cover=False, face=True) for r in top["artists"]]}
        answer["recent"] = [pictured(r) for r in answer["recent"]]
        answer["playing"] = [pictured(r, face=True) for r in answer["playing"]]
        answer["new_artists"] = [pictured(r, cover=False, face=True) for r in answer["new_artists"]]
        return answer

    def listening_profile(self, user=None, tz=None):
        """My listening profile (0.59): how a listener listens over all their history, the artists with their
        pictures."""
        if user is None:
            user = self.default_listener()
        found = dict(self.listens.profile(user, tz))
        face = lambda r: dict(r, face=self.art.song_for("artist", r.get("song"), r.get("artist")))  # noqa: E731
        found["artists"] = [face(r) for r in found["artists"]]
        found["bubbles"] = [face(r) for r in found["bubbles"]]
        return found

    def listening_artist(self, user, name, tz=None):
        """One artist's page in ``user``'s listening, with the pictures each row shows; None when never listened to."""
        if user is None:  # opened straight from its address: the same person Listening shows first
            user = self.default_listener()
        found = self.listens.artist(user, name, tz)
        if not found:
            return None
        found["face"] = self.art.song_for("artist", found["song"], found["artist"])
        for kind in ("songs", "albums", "recent"):
            found[kind] = [dict(r, cover=self.art.song_for("cover", r.get("song"), r.get("artist"), r.get("album")))
                           for r in found[kind]]
        return found

    def _mixes_ahead(self):
        """Every minute: the mixes of now and of a few minutes on are made (and named) for the listeners the app asks
        for, so when the part of the day changes the app finds the next ones ready (0.54)."""
        def loop():
            time.sleep(30)  # after the start's own work
            rounds = 0
            while True:
                try:
                    servers = [self.only(s["id"]) for s in self.server_list()] or [None]
                    made = self.mixes.ahead(default_tz=self._listening_zone, servers=list(dict.fromkeys(servers)))
                    # The other times of day too (0.101), for the page's look at them: the default server's, as the
                    # page asks before anyone chose another.
                    looks = self.mixes.looks_ahead(default_tz=self._listening_zone, servers=[self.only(self.servers.default_id)],
                                                   listener=self.default_listener())
                    if looks:
                        _log.info("Made the mixes of %d other times of day ahead", looks)
                    if made:
                        _log.info("Made %d listener's mixes ahead", made)
                    rounds += 1
                    if rounds % 360 == 1:  # every six hours: covers of mixes long gone
                        self.mixes.tidy_covers()
                except Exception:  # noqa: BLE001 - tried again next minute
                    _log.exception("The mixes weren't made ahead")
                time.sleep(60)
        threading.Thread(target=loop, name="mixes-ahead", daemon=True).start()

    def _discover_nightly(self):
        """Every ten minutes: the listeners whose Discover is from before last night get it worked out again (0.91)."""
        def loop():
            time.sleep(120)  # after the start's own work
            while True:
                try:
                    started = self.discover.nightly(self._listening_zone)
                    if started:
                        _log.info("Working out Discover for %d listener(s)", started)
                except Exception:  # noqa: BLE001 - tried again in ten minutes
                    _log.exception("Discover wasn't worked out")
                time.sleep(600)
        threading.Thread(target=loop, name="discover-nightly", daemon=True).start()

    def _copies_daily(self):
        """Every ten minutes: a copy of the database is made when the newest is a day old (1.2.0, beats.copies)."""
        def loop():
            time.sleep(300)  # after the start's own work
            while True:
                try:
                    self.copies.tick()
                except Exception:  # noqa: BLE001 - tried again in ten minutes
                    _log.exception("The database wasn't copied")
                time.sleep(600)
        threading.Thread(target=loop, name="db-copies", daemon=True).start()

    def mix_settings_of(self, user=None):
        """What goes into ``user``'s mixes (0.56): ``{"user", "settings": {name: value}, "described": [{"name", "kind",
        "default", "low", "high", "label"}], "keep_days"}``."""
        from . import mix_settings
        who = self.listens.who(user or self.default_listener())
        return {"user": who, "settings": self.mixes.settings(who), "described": mix_settings.described(),
                "keep_days": self.mixes.keep_days()}

    def set_mix_settings(self, user, given):
        """Changes ``user``'s choices by ``given`` (a ``ValueError`` names one that can't be read); ``keep_days`` in it
        sets how long every listener's mixes are kept."""
        if not isinstance(given, dict):
            raise ValueError('settings needed: {"name": value}')
        given = dict(given)
        if "keep_days" in given:
            try:
                self.mixes.set_keep_days(given.pop("keep_days"))
            except (TypeError, ValueError):
                raise ValueError("keep_days is a number: 1 to 90") from None
        who = self.listens.who(user or self.default_listener())
        self.mixes.set_settings(who, given)
        return self.mix_settings_of(who)

    def mixes_again(self, user=None, tz=None):
        """``user``'s mixes made again now, picked anew (0.60.4): ``{"user", "times"}`` (how many times today)."""
        user = self.listens.who(user or self.default_listener())
        return {"user": user, "times": self.mixes.again(user, tz=tz or self._listening_zone)}

    def mixes_for(self, user=None, tz=None, at=None, server=None, lat=None, lon=None, part=None, days=None, size=None, weather=None):
        """The mixes made for ``user`` (:meth:`beats.mixes.Mixes.make`; the listener Listening shows first without
        one) from ``server``'s songs, on the clock of ``tz`` (the one Listening last used without one). With
        ``"listeners"``: who they can be made for."""
        if not user:
            user = self.default_listener()
        answer = self.mixes.make(user, tz or self._listening_zone, at, self.only(server or self.servers.default_id),
                                 lat, lon, part, days, size or mixes_module.SIZE, weather)
        return {"listeners": self.mixes.listeners(), "parts": [{"key": key, "said": name, "hours": mixes_module.hours(key)}
                                                               for key, name, _, _ in mixes_module.PARTS], **answer}

    def portal_for(self, user=None, tz=None, at=None, server=None, stretch=None, size=None):
        """``user``'s Portal (:meth:`beats.portal.Portal.make`; the listener Listening shows first without one) from
        ``server``'s songs, on the clock of ``tz`` (the one Listening last used without one). With ``"listeners"``:
        who one can be made for, and ``"ranges"``: the stretches there are."""
        from . import portal as portal_module

        answer = self.portal.make(user or self.default_listener(), tz or self._listening_zone, at,
                                  self.only(server or self.servers.default_id), stretch or portal_module.DEFAULT_RANGE,
                                  size or mixes_module.SIZE)
        return {"listeners": self.mixes.listeners(), "ranges": list(portal_module.RANGES), **answer}

    def sound_status(self, server=None):
        """How much of ``server``'s music has its sound here."""
        # Kept ready (0.35.1): counting 45,000 sounds reads each one's row, vectors and all, and the page asks every
        # few seconds. Worked out again once anything was written, and at most a minute old.
        server = server or self.servers.default_id
        counts = self.kept("sound-counts", server, lambda only: self.store.sound_counts(only), 60, lambda: self.store.writes).get()
        sources = self.kept("sound-sources", server, lambda only: self.store.sound_sources(only), 60, lambda: self.store.writes).get()
        return {**counts,
                "text_model": {"available": self.words.available, "steering": self.words.steers,
                               "loaded": self.words.loaded, "load_seconds": self.words.load_seconds},
                # Heard here (0.27): whether this image can, where each song's sound came from, what's being heard.
                "hears": self.hearer.available, "sources": sources,
                "again": self.kept("sound-again", None, lambda _: self.store.sound_waiting(), 60, lambda: self.store.writes).get(),  # 0.46
                "hearing": dict(self.worker.hearing) if self.worker.hearing else None}

    def voice(self, server=None):
        """The Voice and mood page's numbers (0.52, :meth:`beats.traits.Traits.report`), kept ready as the sound's are."""
        server = server or self.servers.default_id
        return self.kept("voice", server, lambda only: self.traits.report(only), 60, lambda: self.store.writes).get()

    def voice_songs(self, line, order="most", limit=50, offset=0, server=None):
        """The songs of one of that page's lines (:meth:`beats.traits.Traits.songs`)."""
        return self.traits.songs(line, order, limit, offset, self.only(server or self.servers.default_id))

    # ---- connections and access, set on the page (0.24.0) ----

    def _take_from_container(self):
        """Once: what the container's settings said until 0.24 (``BEATS_PASSWORD``, ``BEATS_API_KEY``) goes into the
        data folder, hashed, and isn't read again. ``BEATS_RESET_ACCESS`` takes the page's password and the app's key
        away: the way back in. The connection to AudioMuse-AI that was kept until 0.43 is forgotten, its token with
        it (Siansa Beats does all of that work itself)."""
        c, store = self.config, self.store
        if c.reset_access and store.setting("access"):
            store.set_setting("access", {})
            store.event("The page's password and the app's key were taken away (BEATS_RESET_ACCESS): take that setting "
                        "off the container again and set new ones under Settings › Access", "warn")
        taken = store.setting("container_taken_access") or []
        access = dict(store.setting("access") or {})
        if c.password and "password" not in taken:
            access["password"] = Vault.hash_password(c.password)
        if c.api_key and "api_key" not in taken:
            access["api_key"] = Vault.hash_key(c.api_key)
        if access != (store.setting("access") or {}):
            store.set_setting("access", access)
            store.set_setting("sessions", {})  # a password that's new here: nobody is signed in with it yet
        if store.setting("audiomuse"):
            store.set_setting("audiomuse", None)
            store.event("The connection to AudioMuse-AI was removed: Siansa Beats hears every song itself. What was "
                        "taken over before stays.")
        now = sorted(set(taken) | {name for name, value in (("password", c.password), ("api_key", c.api_key)) if value})
        if now != taken:
            store.set_setting("container_taken_access", now)

    def access(self):
        """The hashes the page's password and the app's key are checked against: ``{"password", "api_key"}``."""
        return self.store.setting("access") or {}

    # ---- signing in on the page (0.43): a session kept in a cookie, instead of the browser's own password box ----

    @staticmethod
    def _session_mark(token):
        return hashlib.sha256(str(token).encode()).hexdigest()

    def new_session(self):
        """A new session: its token, for the browser's cookie. Only its hash is kept, with when it ends."""
        token = secrets.token_urlsafe(32)
        now = time.time()
        sessions = {k: v for k, v in (self.store.setting("sessions") or {}).items() if v > now}
        sessions[self._session_mark(token)] = now + SESSION_SECONDS
        self.store.set_setting("sessions", sessions)
        return token

    def session_ok(self, token):
        ends = (self.store.setting("sessions") or {}).get(self._session_mark(token)) if token else None
        return bool(ends and ends > time.time())

    def end_session(self, token=None):
        """Signs one browser out (``token``), or every one."""
        sessions = dict(self.store.setting("sessions") or {}) if token else {}
        sessions.pop(self._session_mark(token), None)
        self.store.set_setting("sessions", sessions)

    def password_ok(self, password, address):
        """Whether ``password`` is the page's, however it was said (the sign-in page, or a request's own
        Authorization). Too many wrong ones from one address in a minute and that address must wait
        (``PermissionError``), whichever way it tries."""
        now = time.time()
        # A lock of its own (0.101.1): the check takes some 40 ms by design, and under the lock every kept answer is
        # found by, each wrong password held all of them up (one every six seconds from a plugin).
        with self._tries_lock:
            tries = self._sign_in_tries
            recent = [t for t in tries.get(address, []) if now - t < SIGN_IN_WITHIN]
            if len(recent) >= SIGN_IN_TRIES:
                raise PermissionError("Too many tries: wait a minute")
            if self.vault.check_password(str(password or ""), self.access().get("password")):
                tries.pop(address, None)
                return True
            tries[address] = recent + [now]
        _log.warning("A wrong password was tried (from %s)", address)
        return False

    def sign_in(self, password, address):
        """A session's token when ``password`` is the page's; None when it isn't (``PermissionError``: too many
        wrong tries, :meth:`password_ok`)."""
        return self.new_session() if self.password_ok(password, address) else None

    def set_password(self, password):
        """Sets (or with "" takes away) the page's password; only its salted hash is kept. Every browser signed in
        is signed out (the one that set it is given a new session by the request)."""
        password = str(password or "")
        if password and len(password) < 8:
            raise ValueError("At least 8 characters")
        access = dict(self.access())
        if password:
            access["password"] = Vault.hash_password(password)
        else:
            # The app's key goes with it: a key alone would shut the page to browsers, which can only say a password.
            access = {}
        self.store.set_setting("access", access)
        self.end_session()
        self.store.event("The page's password was " + ("set" if password else "taken away (and the app's key with it)"))

    def new_api_key(self):
        """Makes a new key for the app (the one before stops working): the key, said this once; its hash is kept."""
        if not self.access().get("password"):
            # Without a password the page is open and a key would only shut browsers out of it.
            raise ValueError("Set the page's password first: the app's key is for a page that asks for one")
        key, hashed = Vault.new_key()
        self.store.set_setting("access", {**self.access(), "api_key": hashed})
        self.store.event("A new key for the app was made")
        return key

    def remove_api_key(self):
        self.store.set_setting("access", {k: v for k, v in self.access().items() if k != "api_key"})
        self.store.event("The app's key was taken away")

    @property
    def navidrome(self):
        """The default server's client (its name from when Navidrome was the only one)."""
        return self.servers.client()

    def only(self, server):
        """What the store is asked for ``server``'s songs: nothing to leave out while it's the only server."""
        return server if self.servers.several() else None

    def kept(self, name, server, work, seconds, changes):
        """The kept answer ``name`` for ``server``'s songs (:class:`Kept`), made the first time it's asked for."""
        key = (name, self.only(server))
        with self._kept_lock:
            if key not in self._kept:
                self._kept[key] = Kept(lambda: work(key[1]), seconds, changes, name=name)
            return self._kept[key]

    def server_list(self):
        """The music servers as the page and the app see them: no passwords, each with its songs here and its chosen
        libraries."""
        counts = self.kept("server-counts", None, lambda _: self.store.server_counts(), 30, lambda: self.store.writes).get()
        return [{**self.servers.public(s), "songs": counts.get(s["id"], 0),
                 "libraries": [str(f) for f in self.store.setting(folders_key(s["id"])) or []]}
                for s in self.servers.all()]

    # ---- what the API returns ----

    def song_row(self, row):
        row["verdict"] = grid.verdict(row["result"], row["tag_bpm"]) if row["result"] else []
        return row

    SONGS_SHOWN, SONGS_MOST = 200, 1000  # songs in one answer for the table, unless asked for more (at most)

    def songs(self, find=None, show="all", limit=None, server=None, letter=None, artist=None, album=None):
        """The table's songs: those ``find`` finds, of those to ``show`` (all, "differ" or "failed"), at most
        ``limit`` (``0``: every one, for the exports), of ``server``'s (every server's without one). For Browse
        (0.84): those whose title starts with ``letter``, of ``artist``, on ``album``."""
        limit = None if limit == 0 else min(int(limit or self.SONGS_SHOWN), self.SONGS_MOST)
        rows = self.store.overview(self.config.model, find, show if show in ("done", "failed") else None,
                                   None if show == "differ" else limit, server=self.only(server), letter=letter,
                                   artist=artist, album=album)
        rows = [self.song_row(r) for r in rows]
        if show == "differ":
            rows = [r for r in rows if any(level == "warn" for level, _ in r["verdict"])]
        return rows[:limit] if limit else rows

    def song(self, song_id):
        rows = self.store.overview(self.config.model, song_id=song_id)
        row = rows[0] if rows else None
        if row is None:
            return None
        row = self.song_row(row)
        row["measure"] = self.measure_of(song_id)
        full = self.store.result(song_id, self.config.model, with_beats=True)
        row["beats"] = full["beats"] if full else []
        row["downbeats"] = full["downbeats"] if full else []
        row["tempo_curve"] = grid.tempo_curve(row["beats"])
        row["grid"] = self.steady_grid(full)
        row["end_seconds"] = grid.END_SECONDS
        row["sections"] = self.sections(song_id, full, row["grid"], row.get("duration"))
        row["marks"] = self.store.marks(song_id)
        row["traits"] = self.traits.of([song_id]).get(song_id)  # voice, moods, danceable (0.51); None without
        row["valence"] = self.arousal.valence_of([song_id]).get(song_id)
        names = {s["id"]: s["name"] for s in self.servers.all()}
        row["servers"] = [{"id": server, "name": names.get(server, server), "item_id": item_id}
                          for server, item_id in self.store.where(song_id)]
        return row

    def sections(self, song_id, full, steady, duration):
        """The breakdowns and drops of the song (0.49.0), for its page: ``{"found": [{"ms", "kind", "db"}], "sent":
        bool}``. ``found`` are the ones the app has (kept with the analysis); ``db``, how much the bass falls or rises
        there, is worked out now from the song's sound (:func:`beats.ends.describe`), None where that doesn't find
        the same one. Without kept ones (not sent to the app yet: ``sent`` false), the ones worked out now. None
        without a grid or sound levels."""
        if not full or not full.get("levels"):
            return None
        fresh = (grid.app_ends(steady, full["beats"], duration or 0.0, full["levels"]) or {}) if steady else {}
        kept = self.store.ends([song_id], self.config.model).get(song_id)
        source = kept if kept is not None else fresh
        found = []
        for kind, key in (("breakdown", "breakdowns"), ("drop", "drops")):
            measured = list(zip(fresh.get(key + "_ms") or [], fresh.get(key + "_db") or []))
            for ms in source.get(key + "_ms") or []:
                db = next((d for m, d in measured if abs(m - ms) <= 50), None)
                found.append({"ms": ms, "kind": kind, "db": db})
        found.sort(key=lambda x: x["ms"])
        return {"found": found, "sent": kept is not None}

    def steady_grid(self, full):
        """The even grid of a result with beats, or ``None``: as :func:`beats.grid.analyse` made it."""
        if not full or not full.get("bpm"):
            return None
        beats, bpm, per_bar = full["beats"], full["bpm"], full.get("beats_per_bar") or 4
        return grid.with_sound(grid.steady_grid(beats, full["downbeats"], bpm, per_bar), full.get("levels"))

    def export(self, find=None, show="all", server=None):
        """The analysed songs the table finds (every one without ``find`` and ``show``) with what the grid and
        phrases are worked out from (the model's beats and downbeats, the sound's levels) and what they came to: to
        tune them on real music. Song names and genres, no addresses."""
        out = [s for s in (self.song_data(row["id"], row) for row in self.songs(find, show, 0, server)) if s]
        return {"version": __version__, "model": self.config.model, "songs": out}

    def export_chunks(self, find=None, show="all", server=None):
        """:meth:`export` as it's made: the same JSON, a song at a time, for :meth:`Handler._stream`."""
        yield json.dumps({"version": __version__, "model": self.config.model})[:-1].encode() + b', "songs": ['
        first = True
        for row in self.songs(find, show, 0, server):
            song = self.song_data(row["id"], row)
            if not song:
                continue
            yield (b"" if first else b", ") + json.dumps(song).encode()
            first = False
        yield b"]}"

    def song_data(self, song_id, row=None):
        """One song as the data export has it (its beats, downbeats, sound levels, results and marks), or None when
        it isn't analysed."""
        full = self.store.result(song_id, self.config.model, with_beats=True)
        if not full:
            return None
        row = row or self.store.song(song_id) or {}
        return {"id": song_id, "artist": row.get("artist"), "title": row.get("title"),
                "genres": [g["label"] for g in self.store.genres(song_id)],
                "duration": row.get("duration"), "tag_bpm": row.get("tag_bpm"),
                "result": {k: v for k, v in full.items() if k not in ("beats", "downbeats", "levels")},
                "beats": full["beats"], "downbeats": full["downbeats"], "levels": full.get("levels"),
                "marks": [m["seconds"] for m in self.store.marks(song_id)]}

    def failed_export(self, server=None):
        """Every song that couldn't be analysed, with why and what kind of file it is: one file to look into them with."""
        rows = self.store.overview(self.config.model, None, "failed", None, server=self.only(server))
        return {"version": __version__, "model": self.config.model, "failed": [
            {"id": r["id"], "artist": r.get("artist"), "title": r.get("title"), "album": r.get("album"),
             "suffix": r.get("suffix"), "duration": r.get("duration"), "library": r.get("folder"),
             "error": r.get("error"), "failed_at": r.get("finished_at")} for r in rows]}

    def bad_blends_export(self):
        """Every bad blend with both songs' data (:meth:`song_data`): one file to look into them with."""
        blends = self.store.bad_blends(limit=1000)
        ids = {i for b in blends for i in (b["from_id"], b["to_id"])}
        songs = {i: self.song_data(i) for i in ids}
        return {"version": __version__, "model": self.config.model, "bad_blends": [
            {**b, "from": songs.get(b["from_id"]), "to": songs.get(b["to_id"])} for b in blends]}

    def beats(self, song_id):
        """The beat grid as the plugin will read it: the steady grid when the song is at one tempo (``steady``
        true), else the model's own beats."""
        full = self.store.result(song_id, self.config.model, with_beats=True)
        if not full:
            return None
        steady = self.steady_grid(full)
        return {"track_id": song_id, "model": self.config.model, "bpm": full["bpm"], "intro_bpm": full["intro_bpm"],
                "outro_bpm": full["outro_bpm"], "beats_per_bar": full["beats_per_bar"],
                "first_downbeat_ms": full["first_downbeat_ms"], "steady": bool(steady),
                "on_grid": steady["on_grid"] if steady else None,
                "beats": steady["beats"] if steady else full["beats"],
                "downbeats": steady["downbeats"] if steady else full["downbeats"],
                "phrases": steady["phrases"] if steady else [], "downbeat_source": full.get("downbeat_source"),
                "model_beats": full["beats"], "model_downbeats": full["downbeats"]}

    def measure_of(self, song_id):
        """One song's loudness, fades and key for its page, with the ramps as ``[[dB, seconds], …]``; None when not
        measured yet."""
        m = self.store.measure(song_id)
        if not m:
            return None

        def points(blob):
            try:
                return [[level, round(chunk * loudness.CHUNK_SECONDS, 1)] for level, chunk in loudness.decode_ramp(blob or "")]
            except ValueError:
                return []

        return {"ref_lufs": m["ref_lufs"], "key": m["key"], "scale": m["scale"], "key_strength": m["key_strength"],
                "duration_ms": m["duration_ms"], "source": m["source"] or "beats", "error": m["error"],
                "measured_at": m["measured_at"], "start": points(m["start_ramp"]), "end": points(m["end_ramp"])}

    FADE_DB = -18  # the level the app fades on (its Crossfade.QUIET_DB)

    def loudness_report(self, server=None):
        """The page's loudness dashboard: how far it is, where the numbers came from, how loud the songs are, how they
        start and end, and their keys (of ``server``'s songs). Kept ready: it reads every measured song."""
        report = self.kept("loudness", server, self._loudness_report, 30, lambda: self.store.measure_changes).get()
        return {**report, "measuring": dict(self.worker.measuring) if self.worker.measuring else None}

    def _loudness_report(self, only):
        summary = self.store.measure_summary(only)
        rows = summary["rows"]
        counts = self.store.measure_counts(loudness.VERSION, only)
        lufs = [r["ref_lufs"] for r in rows if r["ref_lufs"] is not None]

        def bins(values, lo, hi, step):
            out = [0] * int((hi - lo) / step)
            for v in values:
                out[min(len(out) - 1, max(0, int((v - lo) // step)))] += 1
            return {"from": lo, "step": step, "counts": out}

        def at_fade(blob):
            """When the ramp passes the app's fade level (seconds), or None."""
            try:
                return next((chunk * loudness.CHUNK_SECONDS for level, chunk in loudness.decode_ramp(blob or "")
                             if level == self.FADE_DB), None)
            except ValueError:
                return None

        intros = [t for t in (at_fade(r["start_ramp"]) for r in rows) if t is not None]
        outros = [t for t in (at_fade(r["end_ramp"]) for r in rows) if t is not None]
        keys = {}
        for r in rows:
            if r["key"]:
                k = f"{r['key']} {r['scale'] or ''}".strip()
                keys[k] = keys.get(k, 0) + 1
        lufs_sorted = sorted(lufs)
        return {
            **counts,
            "sources": {"beats": sum(1 for r in rows if (r["source"] or "beats") == "beats"),
                        "plugin": sum(1 for r in rows if r["source"] == "plugin")},
            "with_key": sum(1 for r in rows if r["key"]),
            "lufs": {**bins(lufs, -30, 0, 1), "median": lufs_sorted[len(lufs_sorted) // 2] if lufs_sorted else None,
                     "quietest": lufs_sorted[0] if lufs_sorted else None, "loudest": lufs_sorted[-1] if lufs_sorted else None},
            "intro_seconds": bins(intros, 0, 30, 2), "outro_seconds": bins(outros, 0, 30, 2), "fade_db": self.FADE_DB,
            "keys": dict(sorted(keys.items(), key=lambda p: -p[1])),
            "failed_songs": summary["failed"],
        }

    STATUS_SETTLE = 0.2  # seconds the status waits for its kept numbers being worked out again

    def status(self, server=None):
        from . import fingerprint

        server = server or self.servers.default_id
        parts = {}  # where the time went, for the log when the answer is slow

        def timed(name, work):
            started = time.monotonic()
            try:
                return work()
            finally:
                # Added up: they're asked twice below, and the first round's time was nowhere (0.101.1: the log said
                # "the rest 1.0 s" for it).
                parts[name] = parts.get(name, 0.0) + time.monotonic() - started

        # The queue's and the fingerprints' counts are kept too (0.93.2: GET /api/status took 2-4 s, with
        # "queue 0.2s, fingerprints 0.6s" on every ask): worked out behind the answer, as the others are.
        def kept_parts():
            return (timed("queue", lambda: self.kept("queue-counts", server, self.store.counts, 10, lambda: self.store.writes).get()),
                    timed("fingerprints", lambda: self.kept("map-counts", None, lambda _: self.store.map_counts(
                        fingerprint.VERSION, ticked=self.worker.ticked()), 10, lambda: self.store.writes).get()),
                    timed("bad blends", lambda: self.kept("bad-blends", None, lambda _: self.store.bad_blend_count(), 30,
                                                          lambda: self.store.writes).get()),
                    timed("styles", lambda: self.styles_status(server)),
                    timed("loudness", lambda: self.kept("measure-counts", server, lambda o: self.store.measure_counts(loudness.VERSION, o), 30,
                                                        lambda: self.store.writes).get()),
                    timed("sound", lambda: self.sound_status(server)),
                    timed("voice", lambda: self.voice(server)),
                    timed("servers", self.server_list),
                    # Inside the hurried read, so it waits no longer than the rest (Gitar, #234).
                    timed("vocal counts", self.vocal_counts))

        # The kept numbers that changed are worked out again together, waiting at most Kept.WAIT for them all, not
        # each in turn (the Overview took ~3.5 s, half a second for each of seven).
        # Waited for 0.2 s at most (0.93.3: still 2-3 s, "settle 0.5s" each time): a quiet database
        # answers in that, so the numbers are fresh; a busy one's are in the next answer, two seconds later.
        with Kept.hurried() as started:
            kept_parts()
            if started:
                settling = time.monotonic()
                Kept.settle(started, wait=self.STATUS_SETTLE)
                parts["settle"] = time.monotonic() - settling
            counts, map_counts, bad_blends, styles, measured, sound, voice, servers, vocal_counts = kept_parts()
        events = timed("events", self.store.events)
        self.status_parts = parts
        worker = self.worker
        shown = self.servers.get(server) or {}
        current = dict(worker.current) if worker.current else None
        if current:
            current["for_seconds"] = round(time.time() - current.pop("since"), 1)
            if current.get("step") == "analysing" and not self.tracker_loaded():
                current["step"] = "loading the model"
        preparing = dict(worker.preparing) if worker.preparing else None
        if preparing:
            preparing["for_seconds"] = round(time.time() - preparing.pop("since"), 1)
        return {
            "version": __version__,
            "memory_mb": memory_module.rss_mb(),
            "counts": counts,
            "current": current,
            "next": preparing,
            "bad_blends": bad_blends,
            "styles": styles,
            "connections": {"navidrome": bool(shown),
                            "api_key": bool(self.access().get("api_key")), "password": bool(self.access().get("password")),
                            # Secrets the container still has though they're no longer read: they can go from the YAML.
                            "left_in_container": self.config.secrets_left,
                            "secret_key": "container" if self.vault.from_env else "data folder"},
            "loudness": {**measured,
                         "measuring": dict(worker.measuring) if worker.measuring else None},
            "regridding": dict(worker.regridding) if worker.regridding else None,
            # Each end's neural fingerprint (0.78): the Overview's own bar for it.
            "fingerprints": self.fingerprint_status(map_counts),
            "reading": dict(worker.reading) if worker.reading else None,
            "sound": sound,
            # Voice and mood (0.52): how many of the songs with a sound are scored, for the Overview's card.
            "traits": {k: voice[k] for k in ("available", "total", "scored")},
            # Where the vocals are (0.60): the Overview's bar for it.
            "vocals": timed("vocals", lambda: self.vocals.status(counts=vocal_counts)),
            "libraries": {"chosen": self.store.setting(folders_key(server)) or [],
                          "read_at": self.store.setting("library_read_at")},
            # The server these numbers are of, and all of them (for the page's switch).
            "server": server,
            "server_kind": shown.get("kind"),
            "server_name": shown.get("name"),
            "servers": servers,
            "paused": worker.paused,
            "last_error": worker.last_error,
            "model": self.config.model,
            "device": getattr(self.tracker, "device", None) or self.config.device,
            "device_name": getattr(self.tracker, "device_name", None),
            "device_note": getattr(self.tracker, "device_note", None),
            "float16": self.config.float16,
            "model_loaded": self.tracker_loaded(),
            "model_load_seconds": getattr(self.tracker, "load_seconds", None),
            "navidrome": shown.get("url") or None,  # the shown server's address (its name from before 0.23)
            "log_level": log.level(),
            "uptime_seconds": round(time.time() - self.started),
            "events": events,
        }

    def families_of(self, ids, server=None):
        """CLAP's view of each song's genre families (0.38, a look only): ``{asked id: {"song", "families":
        {"cosine", "share"}, "styles": [(style, score)], "gated": [(style, score)]}}``; a song without a CLAP vector
        says so."""
        from . import families as fam

        if self._families is None:
            self._families = fam.Families(self.words)
        here = self.store.resolve(ids, server)
        rows = self.store.clap_of(list(here.values()))
        styles = self.store.genre_rows(list(here.values()), sources=("sound", "sound-doubted"))
        out = {}
        for asked in ids:
            song_id = here.get(asked)
            if song_id is None:
                out[asked] = {"error": "not a song here"}
                continue
            song = self.store.song(song_id) or {}
            entry = {"song": {k: song.get(k) for k in ("title", "artist", "album")}}
            clap = rows.get(song_id)
            if clap is None:
                entry["error"] = "no CLAP vector yet: not heard here"
            else:
                scores = self._families.scores(np.frombuffer(clap, dtype=np.float32))
                had = [(l, w) for src in ("sound", "sound-doubted") for l, w in styles.get(song_id, {}).get(src, [])]
                entry["families"] = scores
                entry["styles"] = [(l.partition("---")[2] or l, w) for l, w in had[:8]]
                entry["gated"] = [(l.partition("---")[2] or l, w) for l, w in fam.gated(had, scores["share"])[:8]]
            out[asked] = entry
        return out

    def fingerprint_status(self, counts=None):
        """``{"available", "loaded", "device", "problem", "done", "failed", "waiting", "total", "working",
        "seconds"}`` of the ends' fingerprints (0.78). ``counts``: the songs' maps' counts, when they're kept."""
        from . import fingerprint

        model, worker = self.fingerprinter, self.worker
        counts = counts or self.store.map_counts(fingerprint.VERSION, ticked=worker.ticked())
        return {"available": bool(model is not None and model.available), "loaded": bool(model and model.loaded),
                "device": getattr(model, "device", None), "problem": getattr(model, "problem", None), **counts,
                "total": counts["done"] + counts["failed"] + counts["waiting"],
                "working": dict(worker.printing) if worker.printing else None,
                "seconds": round(worker.fingerprint_seconds, 2) if worker.fingerprint_seconds else None}

    FOLLOW_SETTING = "beats_follow_tempo"

    def follows_tempo(self):
        """Whether the beats follow a changing tempo (0.75, :mod:`beats.casm`): Setup's Follow tempo changes, off by
        default. Read before each song, so it applies to the songs analysed from then on."""
        return self.store.setting(self.FOLLOW_SETTING) == "1"

    def set_follow_tempo(self, on):
        self.store.set_setting(self.FOLLOW_SETTING, "1" if on else "0")
        self.store.event("Follow tempo changes: " + (
            "on: songs analysed from now on follow a tempo that moves; Start over › Beats again does the rest"
            if on else "off: songs analysed from now on are read beat by beat"))

    def style_models(self):
        """The style models to choose from (0.39): each with its name, what it's like, what it costs and whether the
        image has it; and which is in use."""
        from . import style as style_module

        spec = getattr(self.style, "spec", None)
        # Kept ready (0.101.2: 1.0 s at each opening of the page, three counts over every song).
        counts = self.kept("style-counts-all", None, lambda _: self.store.style_counts(), 30, lambda: self.store.genre_changes).get()
        doubted = self.kept("doubted-styles", None, lambda _: self.store.doubted_styles(), 30, lambda: self.store.genre_changes).get()
        # Chosen at setup, or in use already (an install from before 0.58 that heard songs): Get started's step is done.
        picked = self.store.setting("style_model") is not None or counts["done"] > 0 or doubted > 0
        return {"chosen": spec.id if spec else None, "picked": picked,
                # How far it is (0.58): heard with the model in use, still with the old model's genres (a switch under
                # way), and of how many; what the warnings on a change say.
                "heard": counts["done"], "old": doubted, "total": counts["total"], "switching": self.style_switch,
                "models": [m.summary(self.config.models_dir) for m in style_module.MODELS.values()]}

    def start_analysis(self, ids, server=None, skips=None):
        """Start analysis (0.40): every check first (:mod:`beats.checks`), then, when none failed,
        the ticked libraries are the ones to analyse and are read for new songs in the background. The report, with
        ``reading`` (whether a read started) and ``queued_before``."""
        server = server or self.servers.default_id
        report = Checks(self).run(server, ids)
        report["reading"] = False
        if report["ok"]:
            try:
                answer = self.worker.choose(ids, server, background=True, skips=skips)
            except ValueError as e:
                report["ok"] = False
                report["checks"].append({"id": "choice", "name": "Choice", "state": "fail", "detail": str(e)})
                answer = {}
            report["reading"] = bool(answer.get("reading"))
            if answer.get("reading") is False:
                report["note"] = "The libraries are already being read: this choice is read next time."
        failed = [c["name"] for c in report["checks"] if c["state"] == "fail"]
        warned = [c["name"] for c in report["checks"] if c["state"] == "warn"]
        self.store.event(f"Checked before analysing in {report['seconds']}s: "
                         + ("all well" if not failed and not warned else
                            ", ".join(([f"failed: {', '.join(failed)}"] if failed else []) + ([f"to look at: {', '.join(warned)}"] if warned else [])))
                         + ("" if report["ok"] else ". Nothing started"), "error" if failed else "warn" if warned else "info",
                         analysis=True)
        return report

    def choose_style_model(self, model_id):
        """Switches the style model (0.39): the other one is let go, the choice kept, and every
        song's styles are doubted (still used) and heard again with the new model. How many songs that is."""
        from . import style as style_module

        spec = style_module.MODELS.get(model_id)
        if spec is None:
            raise ValueError(f"No style model called {model_id!r}")
        current = getattr(self.style, "spec", None)
        if current is not None and current.id == spec.id:
            # Chosen at setup as it is (0.58): kept, so Get started knows it was chosen; nothing is heard again.
            self.store.set_setting("style_model", spec.id)
            return 0
        if not spec.available(self.config.models_dir):
            raise ValueError(f"{spec.name} isn't in this image")
        self.style.unload()
        self.style = self.style_factory(spec)
        self.worker.style = self.style
        self.worker._style_check_said = False
        self.store.set_setting("style_model", spec.id)
        # Marking 46,000 songs takes the database half a minute: done in a thread, shown as
        # ``style_switch`` in the status meanwhile, so the page answers at once and says what's going on.
        self.style_switch = {"model": spec.id, "model_name": spec.name, "phase": "marking", "since": time.time(),
                             "songs": self.store.style_counts().get("done", 0)}

        def mark():
            try:
                doubted = self.store.doubt_styles()
                self.store.event(f"Style model: {spec.name} from now on; {doubted} songs are heard again with it")
                _log.info("Style model: %s chosen (%d songs to hear again)", spec.name, doubted)
                self.style_switch = {**self.style_switch, "phase": "hearing", "doubted": doubted}
            except Exception as e:
                _log.exception("Marking the songs for the new style model went wrong")
                self.store.event(f"Style model: {spec.name} chosen, but the songs couldn't be marked: {e}", "error")
                self.style_switch = None
            self.worker.wake()

        threading.Thread(target=mark, name="beats-style-switch", daemon=True).start()
        return self.style_switch["songs"]

    def styles_status(self, server=None):
        """The style model: whether the image has it, how far the songs (``server``'s) are, and how often it agrees
        with the tags."""
        worker, style = self.worker, self.style
        available = bool(style is not None and style.available)
        spec = getattr(style, "spec", None)
        out = {"available": available, "loaded": bool(style is not None and style.available and style.loaded),
               "device": getattr(style, "backend", None), "precision": getattr(style, "precision", None),
               "problem": getattr(style, "problem", None), "checked": getattr(style, "checked", None),
               "model": spec.id if spec else None, "model_name": spec.name if spec else None}
        if available:
            # Kept ready: the page asks every few seconds; its total follows songs added, too.
            counted = self.kept("styles", server or self.servers.default_id, self.store.style_counts, 30, lambda: self.store.genre_changes)
            out.update(counted.get())
            out["agreement"] = worker.genre_report
            styling = dict(worker.styling) if worker.styling else None
            if styling:
                styling["for_seconds"] = round(time.time() - styling.pop("since"), 1)
            out["current"] = styling
            switch = self.style_switch
            # Only on counts of the data as it is: older ones, handed out while new ones are worked out, can be from
            # before the songs were marked.
            if switch and switch["phase"] == "hearing" and counted.fresh and out.get("done", 0) + out.get("failed", 0) >= switch.get("doubted", 0):
                self.style_switch = switch = None  # every song heard with the new model
            out["switch"] = {**switch, "for_seconds": round(time.time() - switch["since"])} if switch else None
        return out

    def about_names(self):
        """Every genre the app may show a page for: the sound's as the app names them, then the songs' tags."""
        names, seen = [], set()
        for name in [g["name"] for g in self.genre_list()] + self.store.tag_genres():
            if name and name.lower() not in seen:
                seen.add(name.lower())
                names.append(name)
        return names

    def genre_about(self, name):
        """``{"name", "about", "pending", "status"}``: a kept description at once; a new one waits a few seconds at most.
        ``status``: "found", "pending" (still being looked up), "missing" (Wikipedia has nothing on it) or "failed"
        (Wikipedia couldn't be asked: tried again in half an hour)."""
        found, pending = self.about.answer(name)
        from . import about as about_module

        kept = self.store.setting(about_module.key_of(name)) or {}
        # Why there's none, for the app's log: Wikipedia has nothing on it, or couldn't be asked (tried again soon).
        status = "found" if found else "pending" if pending else "failed" if kept.get("failed") else "missing"
        return {"name": name, "about": found, "pending": pending, "status": status}

    def vocal_counts(self):
        """The vocals' counts (:meth:`beats.vocals.Vocals.counts`), kept: for the Overview, and for the settings'
        vocals box (0.101.3: GET /api/vocals 0.3 to 0.4 s, four times as the page
        opened; it counted afresh at each ask)."""
        return self.kept("vocal-counts", None, lambda _: self.vocals.counts(), 30, lambda: self.store.writes).get()

    def libraries(self, server=None):
        """A server's libraries for the page (:meth:`beats.worker.Worker.libraries`), their song counts kept (0.101.3,
        a real log, 13 Dec 2026: GET /api/libraries 0.5 s at each ask, twice as the page opens). Which are
        chosen and what each is left out of is read at each ask, as before."""
        server = server or self.servers.default_id
        counts = self.kept("folder-counts", server, lambda _: self.store.folder_counts(server), 300,
                           lambda: self.store.writes).get()
        return self.worker.libraries(server, counts)

    def browse(self, kind, letter=None, find=None, look=False, artist=None, server=None, limit=25, offset=0):
        """The artists or albums for Browse (:meth:`beats.store.Store.browse`). With nothing searched for and no
        artist asked (the page's first look, a letter, a next page) it's a page of the whole list, kept ready
        (0.101.2: 2.2 s at each opening on 47,562 songs); a search or an artist's
        albums is read from the database as before.

        How fresh: the list is read again when anything was written. A quick one is waited for, so a change shows at
        the next look. One that takes longer than :data:`Kept.WAIT` to read isn't (anything written anywhere marks it
        changed, and on a library at work something is every few seconds: waiting would be the two seconds again):
        that look has the last list, and a look after it's read, some seconds later, the new one."""
        server = server or self.servers.default_id
        if (find or "").split() or artist is not None:
            return self.store.browse(kind, letter, find, look, artist, self.only(server), limit, offset)
        groups = self.kept(f"browse-{kind}", server, lambda only: self.store.browse_all(kind, only), 300,
                           lambda: self.store.writes).get()
        return self.store.browse_page(groups, kind, letter, look, limit, offset)

    def genre_list(self, server=None):
        """Every genre the app browses with songs (of ``server``'s) in it (:func:`beats.genres.song_genres`), most first,
        kept ready (:class:`Kept`): ``[{"label", "genre", "style", "songs", "name", "by", "libraries"}]``; ``by``: "tags"
        for a tag the sound can't hear (Christian), "sound" for a style or family it knows; ``libraries``: the songs in
        each of the server's libraries, by its id."""
        server = server or self.servers.default_id
        return self.kept("genres", server, lambda only: self._genre_list(server, only), 60,
                         lambda: self.store.genre_changes).get()

    RULES_SETTING = "genre_rules"

    def genre_rules(self):
        """How songs get the genres the app browses (0.103, :data:`beats.genres.DEFAULT_RULES`): set on the page."""
        return genres_module.rules_of(self.store.setting(self.RULES_SETTING))

    def set_genre_rules(self, given):
        """Changes some of :meth:`genre_rules` (the rest stay): the rules now. The genre lists follow at once: nothing
        is heard again."""
        rules = genres_module.rules_of({**self.genre_rules(), **(given if isinstance(given, dict) else {})})
        self.store.set_setting(self.RULES_SETTING, rules)
        self.store.genre_changes += 1
        self.store.event(f"Genres: a tagged genre counts from {rules['tag']:.2f}, a song without tags needs "
                         f"{rules['top']:.2f} for its best style and {rules['other']:.2f} for others"
                         + ("" if rules["tags"] else "; the songs' tags are left out"))
        _log.info("Genre rules now %s", rules)
        return rules

    def genre_songs_of(self, server=None):
        """Every song of ``server``'s with the genres it's browsed under (:func:`beats.genres.song_genres`), kept ready:
        ``{song id: (its ids there, its libraries, [(id, name, score)])}``; ``None`` without a style model."""
        server = server or self.servers.default_id
        return self.kept("genre-songs", server, lambda only: self._genre_songs_of(server), 60,
                         lambda: self.store.genre_changes).get()

    def _genre_songs_of(self, server):
        taxonomy = self.worker.taxonomy()
        if taxonomy is None:
            return None
        rules = self.genre_rules()
        rows = self.store.genre_rows(sources=("sound", "sound-doubted", "tag"))
        out = {}
        for song_id, item_id, folder in self.store.links_of(server):
            if song_id in out:
                out[song_id][0].append(item_id)
                out[song_id][1].add(folder)
                continue
            by = rows.get(song_id, {})
            ranked = by.get("sound") or by.get("sound-doubted") or []
            out[song_id] = ([item_id], {folder},
                            genres_module.song_genres(taxonomy, ranked, [label for label, _ in by.get("tag", [])], rules))
        return out

    @staticmethod
    def _in_genre(genres, wanted, families):
        """How much a song's ``genres`` (``[(id, name, score)]``) put it in the genre of ``wanted`` (ids) or any style of
        ``families``: its best score there, or ``None`` when it isn't."""
        scores = [score for gid, _, score in genres if gid in wanted or gid.partition("---")[0] in families and "---" in gid]
        return max(scores) if scores else None

    def _genre_list(self, server, only):
        songs = self.genre_songs_of(server)
        if songs is None:
            return []
        spelt, counts, libraries = {}, {}, {}
        for _, _, genres in songs.values():
            for gid, name, _ in genres:
                spelt.setdefault(gid, {})[name] = spelt.get(gid, {}).get(name, 0) + 1
        families = {gid for gid in spelt if "---" not in gid and not gid.startswith("#")}
        for _, folders, genres in songs.values():
            ids = {gid for gid, _, _ in genres}
            ids |= {f for f in families if any(g.partition("---")[0] == f for g in ids if "---" in g)}
            for gid in ids:
                counts[gid] = counts.get(gid, 0) + 1
                for folder in folders:
                    libraries.setdefault(gid, {})[folder] = libraries.get(gid, {}).get(folder, 0) + 1
        entries = []
        for gid, n in counts.items():
            if gid.startswith("#"):  # a tag the sound can't hear, as most of its songs write it
                name = max(sorted(spelt[gid]), key=lambda w: spelt[gid][w])
                entries.append((gid, name, "", name, n))
            elif "---" in gid:
                genre, _, style = gid.partition("---")
                entries.append((gid, gid, genre, style, n))
            else:
                entries.append((gid, gid, gid, gid, n))
        shared = {}
        for _, _, _, style, _ in entries:
            shared[genres_module.key(style)] = shared.get(genres_module.key(style), 0) + 1
        out = []
        for gid, label, genre, style, n in sorted(entries, key=lambda e: (-e[4], e[3])):
            # "name": what a radio asks for: the style, or "Genre / Style" when another genre has the same name.
            two = "---" in gid and shared[genres_module.key(style)] > 1
            out.append({"label": label, "genre": genre, "style": style, "songs": n,
                        "name": f"{genre} / {style}" if two else style,
                        "by": "tags" if gid.startswith("#") else "sound", "libraries": libraries.get(gid, {})})
        return out

    def genres_of(self, ids, server=None):
        """The genres each of the songs ``ids`` is in by its sound, its best first: ``{asked id: [{"name", "label",
        "genre", "style", "score"}]}``, ``name`` as the genre list names it. Songs with none aren't in it."""
        here = self.store.resolve(ids, server)
        heard = self.store.heard_of(here.values(), genres_module.HEARD_MIN, genres_module.HEARD_RANK)
        names = {g["label"]: g["name"] for g in self.genre_list(server)}
        out = {}
        for asked in ids:
            rows = heard.get(here.get(asked))
            if rows:
                out[asked] = [{"name": names.get(label) or label.partition("---")[2] or label, "label": label,
                               "genre": label.partition("---")[0], "style": label.partition("---")[2] or label,
                               "score": round(weight, 4)} for label, weight in rows]
        return out

    def genre_songs(self, name, limit=None, server=None):
        """The songs of the genre ``name`` (as the genre list names it, or a tag as the app shows it: "Trance",
        "Electronic / Trance"), by the genres each song is browsed under (:func:`beats.genres.song_genres`), the ones
        that sound most like it first: ``{"name", "styles", "genres", "ids", "weights", "songs", "sure"}``, the ids
        ``server``'s own; ``songs``: how many there are, of which ``ids`` is a random ``limit`` when there are more. A
        family ("Electronic") has the songs in it and in any of its styles. Nothing when the style model isn't there,
        so the app falls back to the tags."""
        taxonomy = self.worker.taxonomy()
        songs = self.genre_songs_of(server) if taxonomy is not None else None
        if songs is None:
            return {"name": name, "styles": [], "genres": [], "ids": [], "songs": 0, "why": "no style model in this image"}
        listed = {genres_module.key(g["name"]): g for g in self.genre_list(server)}
        styles, families = genres_module.target(taxonomy, name)
        hit = listed.get(genres_module.key(name))
        if hit is not None and hit["by"] == "tags":
            styles, families = set(), set()
        elif hit is not None and hit["genre"] != hit["style"]:  # a style the list names: that one alone
            styles, families = {f"{hit['genre']}---{hit['style']}"}, set()
        wanted = set(styles) | set(families) | {"#" + genres_module.key(name)}
        found = []
        for items, _, genres in songs.values():
            weight = self._in_genre(genres, wanted, families)
            if weight is not None:
                found.extend((item, weight) for item in items)
        found.sort(key=lambda p: (-p[1], p[0]))
        count = len(found)
        if limit is not None and count > limit:
            import random

            keep = set(random.sample(range(count), limit))
            found = [p for n, p in enumerate(found) if n in keep]  # still the ones that sound most like it first
        sure = sum(1 for _, w in found if w >= SURE)
        rules = self.genre_rules()
        _log.info("Genre %s: %d songs (%d sure, %.2f or more), %s", name, count, sure, SURE,
                  "by their tags and sound" if rules["tags"] else "by their sound")
        return {"name": name, "styles": sorted(styles), "genres": sorted(families), "ids": [i for i, _ in found],
                "weights": [round(w, 3) for _, w in found], "songs": count, "sure": sure,
                "by": "tags and sound" if rules["tags"] else "sound", "why": None if found else "no songs in a genre of that name"}

    def debug_report(self):
        """Everything that helps find out why something's wrong, in one file: versions, the setup (addresses, never
        passwords or tokens), where each thread is right now (a stuck one shows where), the status, the queue's
        states, the database's size and the log."""
        import platform
        import sys
        import traceback

        threads = {t.ident: t for t in threading.enumerate()}
        stacks = {}
        for ident, frame in sys._current_frames().items():
            thread = threads.get(ident)
            stacks[thread.name if thread else str(ident)] = "".join(traceback.format_stack(frame)[-12:])
        versions = {"siansa_beats": __version__, "python": sys.version.split()[0], "platform": platform.platform()}
        for name in ("torch", "numpy", "beat_this", "soxr", "soundfile"):
            module = sys.modules.get(name)
            if module is not None:
                versions[name] = getattr(module, "__version__", "?")
        torch = sys.modules.get("torch")
        if torch is not None:
            try:
                versions["cuda"] = torch.version.cuda
                versions["cuda_available"] = torch.cuda.is_available()
                if torch.cuda.is_available():
                    versions["gpu"] = torch.cuda.get_device_name(0)
            except Exception as e:
                versions["cuda"] = f"? ({e})"
        c = self.config
        setup = {"model": c.model,
                 "servers": self.server_list(), "default_server": self.servers.default_id,
                 "device": c.device, "float16": c.float16, "threads": c.threads,
                 "api_key": "set" if c.api_key else "not set",
                 "page_password": "set" if self.access().get("password") else "not set",
                 "app_key": "set" if self.access().get("api_key") else "not set",
                 "secrets_left_in_container": c.secrets_left, "data_dir": c.data_dir,
                 "models_dir": c.models_dir, "port": c.port, "log_level": log.level()}
        db = os.path.join(c.data_dir, "beats.db")
        status = self.status()
        status.pop("events", None)
        report = {"made_at": time.strftime("%Y-%m-%d %H:%M:%S"), "versions": versions, "setup": setup,
                  "status": status,
                  "database_mb": round(os.path.getsize(db) / 1e6, 1) if os.path.exists(db) else None,
                  "threads": stacks, "activity": self.store.events(200), "log": log.lines(limit=2000)}
        return json.loads(log.redact(json.dumps(report, default=str)))

    def tracker_loaded(self):
        return bool(getattr(self.tracker, "loaded", True))

    def csv(self, find=None, show="all", server=None):
        out = io.StringIO()
        columns = ["artist", "title", "album", "genres", "sound_genres", "sound_top", "tag_bpm", "bpm",
                   "main_share", "bpm_fit", "grid_bpm", "on_grid", "grid_drift", "downbeat_source", "phrase_first_ms", "phrase_bars", "phrase_count",
                   "phrase_big", "phrase_big_on",
                   "intro_bpm", "outro_bpm", "steady", "grid_share", "beats_per_bar", "bar_share", "first_downbeat_ms",
                   "model_seconds", "state", "notes", "error"]
        w = csv.writer(out)
        w.writerow(columns)
        for row in self.songs(find, show, 0, server):
            r = row["result"] or {}
            by = {}
            for g in row["genres"]:
                by.setdefault(g["source"], []).append(g)
            w.writerow([row["artist"], row["title"], row["album"], " / ".join(g["label"] for g in by.get("tag", [])),
                        " / ".join(f"{l.partition('---')[2]} {v:.2f}" for l, v in genres_module.heard(
                            [(g["label"], g["weight"]) for g in by.get("sound", [])])),
                        " / ".join(f"{g['label'].partition('---')[2]} {g['weight']:.2f}" for g in by.get("sound", [])[:3]),
                        row["tag_bpm"], _round(r.get("bpm")),
                        _round(r.get("main_share"), 3), _round(r.get("bpm_fit")), _round(r.get("grid_bpm")),
                        _round(r.get("on_grid"), 3), _round(r.get("grid_drift"), 4), r.get("downbeat_source"), r.get("phrase_first_ms"), r.get("phrase_bars"),
                        r.get("phrase_count"), r.get("phrase_big"), r.get("phrase_big_on"),
                        _round(r.get("intro_bpm")), _round(r.get("outro_bpm")), _round(r.get("steady"), 3),
                        _round(r.get("grid_share"), 3), r.get("beats_per_bar"), _round(r.get("bar_share"), 3),
                        r.get("first_downbeat_ms"), _round(r.get("model_seconds"), 1), row["state"],
                        "; ".join(text for _, text in row["verdict"]), row.get("error")])
        return out.getvalue()


def _round(value, digits=2):
    return None if value is None else round(value, digits)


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
