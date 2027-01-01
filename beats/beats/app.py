"""What the service does, apart from HTTP: the settings of the container (:class:`Config`) and :class:`App`, everything
the handler (beats.server) needs, so the tests can make one with stand-ins. Its answers kept a while are
:class:`beats.kept.Kept`.

Moved out of beats/server.py (1.2.1), which keeps the HTTP side: nothing here changed in the move.
"""

import collections
import csv
import hashlib
import io
import json
import math
import os

import numpy as np
import secrets
import threading
import time


from . import __version__, grid, loudness, rest, tidy
from .checks import Checks
from .clean import Cleaner
from .devices import Devices
from .backups import Backups
from .kept import Kept
from .requests import Requests
from .servers import Servers, folders_key
from .store import Store
from .tell import Teller
from .vault import Vault
from .worker import Worker
from . import genres as genres_module
from . import log
from . import memory as memory_module
from . import mixes as mixes_module

_log = log.get("server")

# A song scores a style this or more: the sound is sure of it (for the log and the app's radio, which prefers these).
SURE = 0.4

SESSION_SECONDS = 30 * 24 * 3600  # how long a browser stays signed in
SIGN_IN_TRIES, SIGN_IN_WITHIN = 5, 60.0  # wrong passwords from one address before it must wait, and for how long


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


class App:
    """Everything the handler needs, so the tests can make one with stand-ins."""

    def __init__(self, config, tracker=None, decode=None, measure=None, style=None, sound=None, words=None,
                 hearer=None, style_factory=None, fingerprinter=None):
        from . import analyser
        from . import style as style_module

        self.config = config
        os.makedirs(config.data_dir, exist_ok=True)
        tidy.at_start(config.data_dir)  # before anything here makes a file of its own (1.12.5)
        self.store = Store(os.path.join(config.data_dir, "beats.db"))
        self.vault = Vault(config.data_dir, config.secret_key)
        self.devices = Devices(self.store)  # the TVs added from their QR code, each with a key of its own (0.96)
        self.backups = Backups(os.path.join(config.data_dir, "backups"))  # the apps' backups, locked on the device (0.102)
        self.servers = Servers(self.store, config, self.vault)
        self.tell = Teller(self.store)  # Help improve Siansa Beats (1.6.0): off until switched on; main() has it hear the log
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
        self.worker.on_loaded = self.model_loaded
        # Where each song's vocals are at its ends (0.60, beats.vocals): separated when nothing else is being done.
        from .vocals import Separator, Vocals

        self.vocals = Vocals(self.store, Separator(config.models_dir, config.device, config.threads), self.worker.download,
                             self.vocal_grid, lambda ids: {k: v["voice"] for k, v in self.traits.of(ids).items()},
                             # Only vocals (0.60.2): the rest is paused, and only a song still being worked on waits.
                             lambda: self.worker.busy() or (not self.vocals.alone and (self.worker.queue_waits()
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
        # What was listened to (0.29): from the app as it happens, from exports, and on to Last.fm and ListenBrainz.
        from .listens import Listens

        self.listens = Listens(self.store, self.vault)
        self._listener_servers = {}  # {listener: (what it was worked out from, server id)}: server_of_listener
        self._listening_zone = self.store.setting("listening_zone")
        # Mixes made from each listener's own listening (0.53): by when they listen, what, and the light outside.
        from .ai import Ai
        from .mixes import Mixes

        self.ai = Ai(self.store, self.vault)  # names the mixes (0.54), with the AI service set on the page
        self.mixes = Mixes(self.store, self.sound, self.listens, self.traits, self.arousal, ai=self.ai)
        from .portal import Portal

        self.portal = Portal(self.mixes, self.config.model, behind=True)  # a stretch of the listening as things to play (1.3)
        from .on_this_day import OnThisDay

        self.on_this_day = OnThisDay(self.mixes)  # a year ago today, and lately, as lists to play (1.5)
        self.rest = rest.Rest(self)  # the OpenSubsonic side (0.70)
        from .listenbrainz import ListenBrainz

        self.listenbrainz = ListenBrainz(self.store, self.listens)  # other apps' scrobbles (1.1, issue #274)
        self._mixes_ahead()
        # Discover (0.91): worked out once a night for each listener the app or the page asked for.
        from .discover import Discover

        self.discover = Discover(self.store, self.listens)
        self.requests = Requests(on_slow=self.tell.slow)  # the request log (0.95)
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
        """``(downbeats, intro lock, outro lock, duration)`` in seconds of a song with its beats found (its bars
        as the app blends on them), for :mod:`beats.vocals`; None before its beats are found, False when they are but
        the app can't blend on them (0.60.3).

        The bars are its grid's, even or following a tempo that drifts; for a song at no one tempo with a steady start or
        end (:func:`beats.grid.end_grids`), which the app blends there, the model's own (1.12)."""
        full = self.store.result(song_id, self.config.model, with_beats=True)
        if not full:
            return None
        kept = self.store.ends([song_id], self.config.model).get(song_id) or {}
        song = self.store.song(song_id) or {}
        steady = grid.song_grid(full["beats"], full["downbeats"], full["bpm"], full.get("beats_per_bar") or 4,
                                full.get("levels")) if full.get("bpm") else None
        downs = (steady or {}).get("downbeats") or []
        duration = float(song.get("duration") or 0) or max([*downs, *full["beats"]], default=0.0) + 2.0
        if not steady and kept.get("end_grids"):
            downs = grid.bars_throughout(full["beats"], full["downbeats"], duration, full.get("beats_per_bar"))
        if len(downs) < 2:
            return False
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

    RELAY_EVERY = 30  # seconds between tries to send waiting listens on

    def relay_now_and_then(self):
        """Sends listens on to Last.fm and ListenBrainz in the background, for the listeners who connected them."""
        def loop():
            while True:
                time.sleep(self.RELAY_EVERY)
                for what, work in (("Sending listens on to Last.fm", self.listens.relay),
                                   ("Sending listens on to ListenBrainz", self.listens.onward.relay),
                                   ("Tidying the listens in memory", self.listens.tidy)):
                    try:
                        work()
                    except Exception:  # nothing here may take the service down, or the next one's turn
                        _log.exception("%s went wrong", what)

        threading.Thread(target=loop, name="listens-relay", daemon=True).start()

    def server_of_listener(self, user):
        """The server listener ``user``'s own songs are on, or None when it can't be told: the one whose login has
        their name (:meth:`beats.servers.Servers.of_listener`), else, with several servers, the one that has the most
        of the songs they played (a listener named unlike any login, or like two). Asked with every request about a
        listener, so what the plays say is kept until a listen or a library changes."""
        user = self.listens.who(user)
        if not user:
            return None
        named = self.servers.of_listener(user)
        ids = [s["id"] for s in self.servers.all()]
        if named or len(ids) < 2:
            return named
        from .listens import SONG

        stamp = (self.listens.changes, self.store.library_changes, tuple(ids))
        kept = self._listener_servers.get(user)
        if kept and kept[0] == stamp:
            return kept[1]
        # Counted from the libraries' own song lists, not from the songs with their sound: those are loaded later than
        # the first question after a start, and change under a count.
        played = collections.Counter(r[SONG] for r in self.listens.book(user).between(0, int(time.time()) + 1) if r[SONG])
        plays = {}
        for i in ids if played else ():
            has = self.store.server_song_ids(i, played)
            plays[i] = sum(n for song, n in played.items() if song in has)
        best = sorted(plays.items(), key=lambda one: -one[1])
        found = best[0][0] if best and best[0][1] > 0 and best[0][1] > best[1][1] else None
        self._listener_servers[user] = (stamp, found)
        return found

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
        answer = {"users": users, "importing": dict(self.listens.importing), "playing": self.playing_now()["playing"],
                  "memory": self.listens.memory(),
                  **self.listens.summary(user, year, month, tz)}
        top, pictured = answer["top"], self._pictured
        answer["top"] = {"songs": [pictured(r) for r in top["songs"]], "albums": [pictured(r) for r in top["albums"]],
                         "artists": [pictured(r, cover=False, face=True) for r in top["artists"]]}
        answer["recent"] = [pictured(r) for r in answer["recent"]]
        answer["new_artists"] = [pictured(r, cover=False, face=True) for r in answer["new_artists"]]
        return answer

    def _pictured(self, row, cover=True, face=False):
        """``row`` of a listener's history with which song's cover and which song's artist picture it shows ("cover",
        "face": a song id here, or null for music that isn't in the library): the page asks /api/art for them as it
        shows them."""
        row = dict(row)
        if cover:
            row["cover"] = self.art.song_for("cover", row.get("song"), row.get("artist"), row.get("album"))
        if face:
            row["face"] = self.art.song_for("artist", row.get("song"), row.get("artist"))
        return row

    def playing_now(self):
        """What Listening asks every few seconds while it's looked at (1.4.5), so nothing is counted for it:
        ``{"playing": [{"user", "artist", "title", …, "left": seconds it still shows}], "changes": how often the
        listens changed}``. When ``changes`` isn't the one the page's numbers are from, it asks for those again."""
        return {"playing": [self._pictured(r, face=True) for r in self.listens.all_playing()], "changes": self.listens.changes}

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
        for, so when the part of the day changes the app finds the next ones ready (0.54); then what the page's look at
        the Portal and at the mixes' other times of day needs, where it isn't there yet."""
        def loop():
            time.sleep(30)  # after the start's own work
            rounds = 0
            while True:
                try:
                    servers = [self.only(s["id"]) for s in self.server_list()] or [None]
                    made = self.mixes.ahead(default_tz=self._listening_zone, servers=list(dict.fromkeys(servers)))
                    # The Portal of each stretch (1.4.5), and the other times of day too (0.101), for the page's look at
                    # them: the default server's, as the page asks before anyone chose another.
                    as_the_page = {"default_tz": self._listening_zone, "servers": [self.only(self.servers.default_id)],
                                   "listener": self.default_listener()}
                    self.portal.ahead(**as_the_page)
                    looks = self.mixes.looks_ahead(**as_the_page)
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

    def mixes_for(self, user=None, tz=None, at=None, server=None, lat=None, lon=None, part=None, days=None, size=None, weather=None,
                  movement=None, room=None):
        """The mixes made for ``user`` (:meth:`beats.mixes.Mixes.make`; the listener Listening shows first without
        one) from ``server``'s songs, on the clock of ``tz`` (the one Listening last used without one). With
        ``"listeners"``: who they can be made for."""
        if not user:
            user = self.default_listener()
        answer = self.mixes.make(user, tz or self._listening_zone, at, self.only(server or self.servers.default_id),
                                 lat, lon, part, days, size or mixes_module.SIZE, weather, movement, room)
        return {"listeners": self.mixes.listeners(), "parts": [{"key": key, "said": name, "hours": mixes_module.hours(key)}
                                                               for key, name, _, _ in mixes_module.PARTS], **answer}

    def mix_pick(self, user, vector, tz=None, at=None, server=None, size=None, weather=None, movement=None, room=None,
                 exclude=(), seed=None):
        """A mix for a sound in words (``vector``), picked for ``user`` and the moment
        (:meth:`beats.mixes.Mixes.pick`; the listener Listening shows first without one) from ``server``'s songs, on the
        clock of ``tz`` (the one Listening last used without one)."""
        return self.mixes.pick(user or self.default_listener(), vector, tz or self._listening_zone, at,
                               self.only(server or self.servers.default_id), size, weather, movement, room, exclude, seed)

    def mix_today(self, user, tz=None, at=None, server=None, size=None, weather=None, movement=None, room=None, exclude=(),
                  seed=None):
        """Today's mix for ``user`` and the moment, no sound asked for (:meth:`beats.mixes.Mixes.today`), as
        :meth:`mix_pick` takes the rest."""
        return self.mixes.today(user or self.default_listener(), tz or self._listening_zone, at,
                                self.only(server or self.servers.default_id), size, weather, movement, room, exclude, seed)

    def portal_for(self, user=None, tz=None, at=None, server=None, stretch=None, size=None):
        """``user``'s Portal (:meth:`beats.portal.Portal.make`; the listener Listening shows first without one) from
        ``server``'s songs, on the clock of ``tz`` (the one Listening last used without one). With ``"listeners"``:
        who one can be made for, and ``"ranges"``: the stretches there are."""
        from . import portal as portal_module

        answer = self.portal.make(user or self.default_listener(), tz or self._listening_zone, at,
                                  self.only(server or self.servers.default_id), stretch or portal_module.DEFAULT_RANGE,
                                  size or mixes_module.SIZE)
        return {"listeners": self.mixes.listeners(), "ranges": list(portal_module.RANGES), **answer}

    def on_this_day_for(self, user=None, tz=None, day=None, server=None):
        """``user``'s On this day (:meth:`beats.on_this_day.OnThisDay.make`; the listener Listening shows first without
        one) on ``day`` (a date; today without one), of ``server``'s songs, on the clock of ``tz`` (the one Listening
        last used without one)."""
        server = server or self.servers.default_id
        return self.on_this_day.make(user or self.default_listener(), tz or self._listening_zone, day, server, self.only(server))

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

    def ready_first(self):
        """What an app asks for first after a start, worked out before it asks (1.8.1): each server's capabilities (their
        first ask counts the library, about two seconds on a big one) and the songs' vectors for the search by words
        (as long again)."""
        from . import api_v1

        started = time.monotonic()
        try:
            for server in self.servers.all():
                try:
                    api_v1.capabilities(self, server["id"])
                except Exception:  # the other servers and the vectors are still made ready
                    _log.exception("Getting the capabilities of server %s ready went wrong", server["id"])
            if self.words.available:
                self.sound.word_count()
            _log.info("What the apps ask for first is ready (%.1fs)", time.monotonic() - started)
        except Exception:  # worked out when it's asked for, then
            _log.exception("Getting ready what the apps ask for first went wrong")

    def ready_search(self):
        """Loads the text model behind the answer when it isn't there (1.8.1): a plan's search comes as soon as the AI
        has answered, and waited for the model then. The thread, or None when there's nothing to load."""
        if self.words.loaded or not self.words.available:
            return None

        def load():
            try:
                self.words.ready()
            except Exception:  # the search says what's wrong
                _log.exception("The text model couldn't be loaded ahead of a search")

        thread = threading.Thread(target=load, name="words-ahead", daemon=True)
        thread.start()
        return thread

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

    def export_chunks(self, find=None, show="all", server=None):
        """The analysed songs the table finds (every one without ``find`` and ``show``) with what the grid and phrases are
        worked out from (the model's beats and downbeats, the sound's levels) and what they came to: to tune them on
        real music. Song names and genres, no addresses. JSON, a song at a time, for :meth:`Handler._stream`."""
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
        self.tag_tells(servers)  # a server added or removed since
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
            "help_improve": self.tell.on,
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
        self.genre_songs_of(server)  # sorted again behind this when something changed

        def made_from():  # looked up each time: with a second server added, another kept answer holds the songs
            songs = self._genre_songs_kept(server)
            return id(songs), songs.value is None, songs.seen

        # Counted again only when the sorted songs it's made from are others: by the store's own counts, a list made
        # while they were still being sorted would pass for the new one, and stay.
        return self.kept("genres", server, lambda only: self._genre_list(server, only), math.inf, made_from).get()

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
        return self._genre_songs_kept(server or self.servers.default_id).get()

    def _genre_songs_kept(self, server):
        """:meth:`genre_songs_of`'s kept answer. Never sorted again for its age alone (1.11.1): on a big library that
        takes seconds of the processor, which every other answer waits behind, and it came each time the app was opened
        after a while. What it's made from is counted: the genres and their rules (``genre_changes``) and which songs a
        server has, in which library, with which tags (``song_changes``)."""
        return self.kept("genre-songs", server, lambda only: self._genre_songs_of(server), math.inf,
                         lambda: (self.store.genre_changes, self.store.song_changes))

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

    def tag_tells(self, servers=None):
        """What each thing told is sent with (Help improve Siansa Beats, :mod:`beats.tell`): the device and the kinds of music server."""
        device = str(getattr(self.tracker, "device", None) or self.config.device).partition(":")[0]
        kinds = sorted({str(s.get("kind") or "navidrome") for s in (self.servers.all() if servers is None else servers)})
        self.tell.tags = {"device": device, "servers": ",".join(kinds) or "none"}

    def model_loaded(self, note):
        """The model is loaded: ``note`` says why it isn't where it was asked to be."""
        self.tag_tells()
        if note:
            self.tell.trouble("The model isn't on the GPU it was asked to run on")

    def help_improve(self, on):
        """Switches Help improve Siansa Beats. Returns whether it's on."""
        was = self.tell.on
        self.tag_tells()
        if self.tell.switch(on) != was:
            self.store.event("Help improve Siansa Beats is on: its makers are told what goes wrong, without your music or names"
                             if on else "Help improve Siansa Beats is off: nothing is sent")
        return self.tell.on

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
                  "status": status, "failures": self.store.failure_reasons(),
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
