"""The queue: from Navidrome to Beat This! to the database, with what it's doing on show.

Each song is downloaded (its original file, to a temporary file in the data folder), decoded, given to the model,
and its beats turned into the readings :mod:`grid` works out. The temporary file is deleted straight after. Two
threads share the work: one downloads, decodes and measures the next song while the other runs the model on this
one, so the model (the GPU) rarely waits for the network.

Each song's style comes from its sound too (:mod:`beats.style`, when the image has the model): for a new song from
the samples already decoded, for songs analysed before from a third thread that downloads them again while the queue
is empty. Those styles are the songs' genres (:mod:`beats.genres`).

Each song's loudness, fades (:mod:`beats.loudness`) and key (:mod:`beats.key`) are measured on the way too, from the
file already downloaded; songs analysed before 0.20 get them from a fourth thread while the queue is empty.

The songs come from the libraries chosen on the page (all, or some: leaving out compilations, say) of each music
server (:mod:`beats.servers`: Navidrome, Emby, Jellyfin, several users of one). They're read again every few hours for
new songs, the default server first: a song another server has too is found by its file or tags and not analysed
again (:mod:`beats.match`). A song is downloaded from the server it was first found on, or any other that has it.
"""

import concurrent.futures
import os
import queue
import tempfile
import threading
import time
from http.client import HTTPException

from . import edges
from . import fingerprint
from . import features
from . import genres
from . import grid
from . import key as key_finder
from . import log
from . import loudness
from . import memory
from .servers import MAIN, folders_key
from .store import TASKS
from .subsonic import ServerAway, ServerError, SubsonicError

_log = log.get("worker")

# Errors of bugs that are fixed: songs that failed with them are analysed again on start.
FIXED_ERRORS = ("'bars'", "not supported between instances of 'NoneType'")


LIBRARY_RESCAN_SECONDS = 6 * 3600  # how often the chosen libraries are read again for new songs
# How often every song's file path is asked for again (a file moved on the server). Between those, only the songs
# without one are asked for (0.46): Navidrome's own list of a big library took minutes at every read.
PATHS_AGAIN_SECONDS = 7 * 24 * 3600
# A song that failed for a reason that passes (:func:`passes`) is tried again (1.10): this often at most, this long
# after the last time, looked for every so many seconds.
TRIES_AGAIN = 3
TRY_AGAIN_REST = 3600
TRY_AGAIN_EVERY = 900
PASSING = ("out of memory", "unable to allocate", "cannot allocate memory", "failed to allocate", "memoryerror",
           "no space left", "disk quota", "database or disk is full", "database is locked", "disk i/o error",
           "too many open files", "cuda error", "cudnn_status",
           "cufft_", "connection reset", "connection refused", "connection aborted", "remote end closed", "cut off after",
           "temporary failure in name resolution", "network is unreachable", "no route to host", "timed out",
           "http 429", "http 500", "http 502", "http 503", "http 504")
# The ones that are the machine's, not a song's: every song would meet them now.
MACHINES = ("no space left", "disk quota", "database or disk is full", "database is locked", "disk i/o error", "too many open files")
PUT_OFF_IN_A_ROW = 5  # this many songs put off one after another, and it isn't the songs: their server, say
STYLE_KEEP = 15  # the top styles kept for each song (beats.style.KEEP)
STYLE_RATE = 16_000  # the style model's sample rate: songs analysed before are decoded again at it
STYLE_REPORT_EVERY = 500  # the agreement with the tags is worked out again after this many more songs
SONGS_AT_ONCE_MOST = 2  # the most songs a pass may hold (beats.style.SONGS_AT_ONCE_GPU): this many fetched ahead, twice


# Songs longer than this aren't analysed, in minutes. 0: no limit, the default (every song is analysed
# unless the user sets a limit); BEATS_MAX_MINUTES sets one.
MOST_MINUTES = 0


def most_seconds(environ=None):
    """The longest song that's analysed, in seconds; None for no limit."""
    text = ((os.environ if environ is None else environ).get("BEATS_MAX_MINUTES") or "").strip()
    try:
        minutes = float(text) if text else MOST_MINUTES
    except ValueError:
        minutes = MOST_MINUTES
    return minutes * 60.0 if minutes > 0 else None


def _the_machines(why):
    """Whether ``why`` is a passing reason of the machine's (:data:`MACHINES`), not of one song's."""
    return passes(why) and any(sign in why.lower() for sign in MACHINES)


def passes(why):
    """Whether a song that failed with ``why`` may do better another time: this machine or the server was short of
    something, and nothing says the song itself can't be read. ffmpeg taking its full ten minutes over a file is the file."""
    why = (why or "").lower()
    return any(sign in why for sign in PASSING) and "timed out after" not in why


def too_long(seconds, most=None):
    """Raises for a song over the longest that's analysed: a two-hour mix in one file is decoded and heard whole, which
    takes more memory than most containers have (users' Siansa Beats was stopped by it again on every start), and a
    beat grid over a whole mix is of no use to a blend."""
    most = most_seconds() if most is None else most
    if most and seconds and seconds > most:
        raise RuntimeError(f"too long to analyse ({seconds / 60.0:.0f} min; songs over {most / 60.0:.0f} min are left "
                           "out, BEATS_MAX_MINUTES changes that)")


def measure_sound(path, samples, rate):
    """A song's loudness and fades from its file (a second decode, at 48 kHz) and its key from the samples already
    decoded: :func:`beats.loudness.profile`'s fields with :func:`beats.key.find`'s."""
    values = loudness.measure_file(path)
    try:
        values.update(key_finder.find(samples, rate) or {})
    except Exception as e:  # the loudness still counts without the key
        _log.debug("Finding the key failed: %s", e)
    try:  # 0.74: the key and sound of each end, for ordering a DJ mix
        values.update(edges.measure(samples, rate))
    except Exception as e:
        _log.debug("Measuring the ends failed: %s", e)
    return values


class Worker:
    AWAY_SECONDS = 60.0  # a server that didn't answer is left alone this long
    TROUBLE_SECONDS = 30.0  # rested after a job of the worker's broke off (a full disk, a locked database), before it goes on
    MEASURE_IDLE_SECONDS = 60.0  # between looks for songs to measure, when there were none
    def __init__(self, store, navidrome, tracker, decode, data_dir, model_name, measure=None, style=None,
                 sound=None, hearer=None, fingerprinter=None):
        self.store = store
        # Each end's neural fingerprint (0.78, beats.fingerprint.Fingerprinter), or None.
        self.fingerprinter = fingerprinter
        self.printing = None  # {"id", "title", "artist", "since"}: a song getting its ends' fingerprints
        self.fingerprint_seconds = None  # how long the last song's took
        # How a song sounds (beats.hear.Hearer: AudioMuse-AI's vectors and moods, made here), or None.
        self.hearer = hearer
        self.hearing = None  # {"id", "title", "artist", "since"}: a song analysed before, being heard for its sound
        self.sound = sound or measure_sound  # (path, samples, rate) -> loudness, fades and key
        self.measuring = None  # {"id", "title", "artist", "since"}: a song analysed before, getting its loudness
        self.style = style  # beats.style.StyleModel, or None
        self.styling = None  # {"id", "title", "artist", "since", "with"}: a song analysed before, getting its styles
        self.genre_report = None  # beats.genres.agreement: how often the sound agrees with the tags
        self._style_check_said = False
        self._taxonomy = None
        # The music servers (beats.servers.Servers), or one client for the container's own (the tests' way).
        self.servers = navidrome if hasattr(navidrome, "client") else _OneServer(navidrome)
        self.measure = measure or features.measure
        self.tracker = tracker  # (samples) -> (beats, downbeats)
        self.decode = decode  # (path) -> samples
        # Only a song's ends, for songs measured before whose ends are new (0.77): with the real decoder; None in the
        # tests' stand-ins (the whole song is decoded then).
        from . import analyser

        self.decode_ends = analyser.decode_ends if decode is analyser.decode else None
        self.decode_rate = 22_050  # the rate decode gives (Beat This!'s)
        try:  # analyser.decode takes a rate; a test's stand-in may not
            import inspect

            self.decode_takes_rate = len(inspect.signature(decode).parameters) >= 2
        except (TypeError, ValueError):
            self.decode_takes_rate = False
        self._claimed = None  # the song the download loop took from the queue, until it's dealt with
        self._finishing = None  # the same for the model's loop
        self._away = {}  # server id: until when (time.monotonic()) it's left alone, since it didn't answer
        self._away_said = set()  # the servers the activity says are away
        self.data_dir = data_dir
        self.model_name = model_name
        self.paused = False
        self.held = False  # no new song is picked up while the database is cleaned (0.82): see hold()
        self.regridding = None  # {"done", "total"} while older results are worked out again (after an update)
        self.current = None  # {"id", "title", "artist", "step", "since"}: in the model
        self.preparing = None  # the same, for the next song being downloaded and decoded
        self._waited_for_memory = False  # said once in the log
        self.last_error = None
        self.on_loaded = None  # told once the model is loaded, with why it isn't where it was asked to be (or None)
        self.scan_lock = threading.Lock()
        # What's being read right now, for the page (0.24.1: adding a library took minutes with nothing to show):
        # {"server", "server_name", "library", "libraries", "done", "songs", "started", "why"}, or None.
        self.reading = None
        self.last_work = time.time()  # when a song was last worked on: the models go after a while without one
        self._wake = threading.Event()
        self._put_off = {}  # song id: (tries, until when (time.monotonic())): see _later()
        self._put_off_in_a_row = 0
        self._rests_until = 0.0  # time.monotonic(): catching up waits until then, see _later()
        self._tried_again = None  # when (time.monotonic()) songs to try again were last looked for
        self._stop = threading.Event()
        self._ready = queue.Queue(maxsize=1)
        self._threads = []

    # ---- what the page asks for ----

    def start(self):
        if not self._threads:
            for target, name in ((self._prepare_loop, "beats-prepare"), (self._run, "beats-model"),
                                 (self._library_loop, "beats-library"), (self._style_loop, "beats-style"),
                                 (self._catch_up_loop, "beats-catch-up")):
                thread = threading.Thread(target=self._keep_going, args=(target,), name=name, daemon=True)
                thread.start()
                self._threads.append(thread)

    def _keep_going(self, loop):
        """Runs ``loop`` until the service stops: when something it didn't expect ends it, it's logged and the loop
        starts again after a rest, where its thread was gone until the next restart."""
        while not self._stop.is_set():
            try:
                return loop()
            except Exception:  # noqa: BLE001 - whatever it was, the work goes on
                _log.exception("The thread %s broke off; it goes on in %d seconds", threading.current_thread().name,
                               self.TROUBLE_SECONDS)
                self._stop.wait(self.TROUBLE_SECONDS)

    def stop(self):
        self._stop.set()
        self._wake.set()

    def wake(self):
        self._wake.set()

    def hold(self, held):
        """Keeps every job from picking up a new song while ``held`` (0.82): the database is being cleaned, and a song
        removed mustn't be written to again by a job that picked it a moment before. What's in the middle of a song
        carries on; :meth:`in_flight` says which songs those are."""
        self.held = bool(held)
        if not held:
            self.wake()

    def in_flight(self):
        """The ids of the songs a job is working on right now."""
        return {holder["id"] for holder in (self.current, self.preparing, self.styling, self.hearing, self.measuring,
                                            self.printing) if holder and holder.get("id")}

    def pause(self, paused):
        self.paused = paused
        self.store.event("Paused" if paused else "Carrying on")
        self.wake()

    @property
    def navidrome(self):
        """The default server's client (its name from when Navidrome was the only one)."""
        return self.servers.client()

    def download(self, song_id, path):
        """The song's original file from the server it came from, or another that has it: its size in bytes. Raises
        :class:`ServerAway` when none of them answers at all, so a server's restart isn't taken for songs that can't be
        read (thousands of them failed for good while it was away)."""
        problem, answered, away = None, False, self.away()
        for server, item_id in self.store.where(song_id) or [(MAIN, song_id)]:
            if server in away:
                continue
            for again in (False, True):  # once more when it answers: it may have come back just then
                try:
                    size = self.servers.client(server).download(item_id, path)
                except ServerError as e:
                    problem = problem or e
                    if not self._answers(server):
                        break
                    answered = answered or again
                    continue
                self._back(server)
                return size
        if answered:
            raise problem
        raise ServerAway(str(problem) if problem else "the music server doesn't answer")

    def away(self):
        """The ids of the servers that didn't answer a moment ago."""
        now = time.monotonic()
        return [server for server, until in list(self._away.items()) if until > now]

    def queue_waits(self):
        """Whether a song waits for its beats that can be had now."""
        return self.store.has_queued(self.away())

    def _answers(self, server):
        """Whether ``server`` answers and takes the login; when not, it's left alone for a while, which is said once."""
        try:
            self.servers.client(server).ping()
            return True
        except (ServerError, HTTPException, OSError) as e:
            self._away[server] = time.monotonic() + self.AWAY_SECONDS
            if server not in self._away_said:
                self._away_said.add(server)
                self.store.event(f"{(self.servers.get(server) or {}).get('name', server)} doesn't answer ({e}): its songs "
                                 "wait, and carry on once it does", "warn")
            return False

    def _back(self, server):
        if server in self._away_said:
            self._away_said.discard(server)
            self._away.pop(server, None)
            self.store.event(f"{(self.servers.get(server) or {}).get('name', server)} answers again: carrying on")

    def chosen(self, server=None):
        """The ids of ``server``'s libraries to analyse (kept across restarts): none until some are chosen."""
        server = server or self.servers.default_id
        folders = self.store.setting(folders_key(server))
        if folders is None and server == MAIN and self.store.setting("library"):  # 0.9.0's "whole library": every library
            folders = [f["id"] for f in self.servers.client(MAIN).libraries()]
            self.store.set_setting("folders", folders)
        return [str(f) for f in folders or []]

    def libraries(self, server=None, counts=None):
        """A server's libraries, each with whether it's chosen and how many of its songs are here and analysed.
        ``counts`` (0.101.3) is :meth:`beats.store.Store.folder_counts`'s answer when the caller has it kept: it
        reads every song of the server, half a second on 47,000 of them."""
        server = server or self.servers.default_id
        chosen = set(self.chosen(server))
        counts = self.store.folder_counts(server) if counts is None else counts
        skips = self.store.skips(server)
        return [{**f, "on": f["id"] in chosen, **counts.get(f["id"], {"songs": 0, "done": 0}), "skip": skips.get(f["id"], [])}
                for f in self.servers.client(server).libraries()]

    def _label(self, server):
        """The server's name in the activity list, when there are several: " on Emby"."""
        found = self.servers.get(server)
        return f" on {found['name']}" if found and self.servers.several() else ""

    TASK_NAMES = {"beats": "beats", "loudness": "loudness and key", "sound": "sound", "styles": "genres by sound", "vocals": "vocals", "maps": "fingerprints"}

    def choose(self, ids, server=None, background=False, skips=None):
        """Analyses ``server``'s libraries ``ids`` (and none of its others): reads them now; the others' songs not yet
        analysed leave the queue (those done stay). ``skips`` (0.40), ``{library id: [tasks]}``, says what each is
        left out of (``beats``, ``loudness``, ``sound``, ``styles``); a library not in it is in everything. Returns
        ``{"songs", "queued"}``."""
        server = server or self.servers.default_id
        client = self.servers.client(server)
        known = {f["id"]: f["name"] for f in client.libraries()}
        ids = [str(i) for i in dict.fromkeys(ids)]
        unknown = [i for i in ids if i not in known]
        if unknown:
            raise ValueError(f"No library {', '.join(unknown)} on {client.label} (its libraries: "
                             f"{', '.join(f'{k} {v}' for k, v in known.items()) or 'none'})")
        if skips is not None:
            if not isinstance(skips, dict) or not all(isinstance(v, list) for v in skips.values()):
                raise ValueError("skips must be {library id: [tasks]}")
            before = self.store.skips(server)
            for folder in ids:
                tasks = [t for t in dict.fromkeys(str(t) for t in skips.get(folder, [])) if t in TASKS]
                if sorted(tasks) == sorted(before.get(folder, [])):
                    continue
                moved = self.store.set_skips(server, folder, tasks) or {}
                self.store.event(f"Library {known[folder]}{self._label(server)}: "
                                 + (f"left out of {', '.join(self.TASK_NAMES[t] for t in tasks)}" if tasks else "in everything again")
                                 + (f" ({moved['skipped']} songs left the queue)" if moved.get("skipped") else "")
                                 + (f" ({moved['queued']} songs joined the queue)" if moved.get("queued") else ""))
        self.store.set_setting(folders_key(server), ids)
        taken = self.store.unqueue_except(ids, server)
        names = ", ".join(known[i] for i in ids) or "none"
        self.store.event(f"Libraries to analyse{self._label(server)}: {names}"
                         + (f" ({taken} songs of the others left the queue)" if taken else ""))
        if not ids:
            return {"songs": 0, "queued": 0}
        if background:
            return self.read_in_background(server)
        return self.read_libraries(**self._what_to_read(server))

    def _what_to_read(self, server):
        """What reading ``server``'s libraries takes: itself alone, unless another server's songs are looked for among
        the default's and those were read before their files' paths were kept (0.23); then the default once first."""
        default = self.servers.default_id
        if server == default or self.store.setting(f"paths_read:{default}"):
            return {"only": server}
        return {"report": server}

    def read_in_background(self, server=None, every=False):
        """Reads ``server``'s chosen libraries (every server's with ``every``) in a thread, so the page can show how
        far it is (:attr:`reading`) instead of waiting: ``{"reading": True}``, or ``{"reading": False}`` when a read
        is already going (it's the one shown)."""
        if self.scan_lock.locked():
            return {"reading": False}
        server = server or self.servers.default_id
        args = {} if every else self._what_to_read(server)
        # Shown at once, before the thread has asked the server anything.
        self.reading = {"server": server, "server_name": (self.servers.get(server) or {}).get("name", server),
                        "library": None, "libraries": None, "done": 0, "songs": None, "started": time.time(), "why": None}

        def run():
            try:
                self.read_libraries(**args)
            except Exception as e:  # said in the activity; the page shows it
                if not isinstance(e, ServerError):
                    _log.exception("Reading the libraries went wrong")

        threading.Thread(target=run, name="beats-read", daemon=True).start()
        return {"reading": True}

    def remove_library(self, folder, server=None):
        """Forgets the songs of a library that's left out (its results too, unless another server has the song): the
        number removed."""
        server = server or self.servers.default_id
        folder = str(folder)
        if folder in self.chosen(server):
            raise ValueError("That library is being analysed: leave it out (and start the analysis) first")
        names = {f["id"]: f["name"] for f in self.servers.client(server).libraries()}
        removed = self.store.remove_folder(folder, server)
        self.store.event(f"Removed the {removed} songs of the library {names.get(folder, folder)}{self._label(server)} "
                         "(and what was found in them)")
        return removed

    def read_libraries(self, only=None, report=None):
        """Reads every song of the chosen libraries (of every server, the default first; of server ``only`` when
        given), adds them and queues the new ones. Returns ``{"songs", "queued"}``: of all that was read, or of server
        ``report`` alone."""
        with self.scan_lock:
            try:
                return self._read_libraries(only, report)
            finally:
                self.reading = None

    def _paths_to_ask(self, server, folder):
        """Which songs of a library are asked for their file's path at this read: all of them once a week, and
        otherwise only those that have none kept."""
        key, now = f"paths_at:{server}:{folder}", time.time()
        last = self.store.setting(key)
        if last is not None and now - last < PATHS_AGAIN_SECONDS:
            return lambda ids: self.store.without_path(server, ids)
        self.store.set_setting(key, now)
        if last is None:  # the first read by 0.46: every read before asked for them all
            return lambda ids: self.store.without_path(server, ids)
        return True

    def _read_libraries(self, only, report):
        started = time.monotonic()
        total, queued = 0, []
        default = self.servers.default_id
        order = sorted((s["id"] for s in self.servers.all()), key=lambda i: i != default)
        todo = [(s, self.chosen(s)) for s in order if (only is None or s == only)]
        libraries, done = sum(len(c) for _, c in todo), 0
        if report is not None and report != default and any(s == default and c for s, c in todo):
            self.store.event(f"Reading {(self.servers.get(default) or {}).get('name', 'the default server')}'s libraries "
                             "first, this once: its songs' file paths weren't kept before 0.23, and the new server's "
                             "songs are found among them by those")
        for server, chosen in todo:
            client = self.servers.client(server)
            if not chosen:
                continue
            name = (self.servers.get(server) or {}).get("name", server)
            try:
                names = {f["id"]: f["name"] for f in client.libraries()}
            except ServerError as e:
                self.store.event(f"Couldn't read the libraries{self._label(server)}: {e}", "error")
                if only is not None or len(order) == 1:
                    raise
                continue
            for folder in chosen:
                self.reading = {"server": server, "server_name": name, "library": names.get(folder, folder),
                                "libraries": libraries, "done": done, "songs": None, "started": time.time(),
                                "why": None if report is None or server == report else "first"}
                done += 1
                try:
                    songs = [s for s in client.all_songs(folder, paths=self._paths_to_ask(server, folder)) if s.get("id")]
                    self.reading = {**self.reading, "songs": len(songs)}
                except ServerError as e:
                    self.store.event(f"Couldn't read the library {names.get(folder, folder)}{self._label(server)}: {e}", "error")
                    if only is not None or len(order) == 1:
                        raise
                    continue
                result = self.store.link_songs(server, folder, songs, self.servers.twins(server))
                self._clean(server, folder, songs, names.get(folder, folder))
                if report is None or report == server:
                    total += len(songs)
                    queued += result["queued"]
                found = result["matched"]
                here = sum(found.values())
                self.store.event(
                    f"Library {names.get(folder, folder)}{self._label(server)}: {len(songs)} songs, "
                    f"{len(result['queued'])} new in the queue"
                    + (f", {here} already analysed from another server ("
                       + ", ".join(f"{n} by {'their file' if how == 'path' else 'their tags' if how == 'tags' else 'title and album' if how == 'title' else 'the same id'}"
                                   for how, n in sorted(found.items())) + ")" if here else ""))
        if only is None or only == default:
            self.store.set_setting(f"paths_read:{default}", True)  # its songs' paths are kept now
        self.store.set_setting("library_read_at", time.time())
        self.store.event(f"Read the libraries in {time.monotonic() - started:.0f}s")
        self.compare_with_tags()  # their tags may have changed
        self.wake()
        return {"songs": total, "queued": len(queued)}

    # A library that suddenly lists far fewer songs is more likely a server that's still scanning (or a disk that
    # isn't mounted) than a clear-out: nothing is removed then, and it's said.
    CLEAN_MOST = 25  # songs that may always go at once
    CLEAN_SHARE = 0.10  # or this share of the library, when that's more

    def _clean(self, server, folder, songs, name):
        """Forgets the songs a library no longer has (0.27, as AudioMuse-AI's cleaning does): removed from the
        server, they go from here too, with their analysis, unless another server still has them."""
        gone = self.store.gone_from(server, folder, [s["id"] for s in songs])
        if not gone:
            return 0
        had = len(gone) + len(songs)
        if not songs or len(gone) > max(self.CLEAN_MOST, self.CLEAN_SHARE * had):
            self.store.event(
                f"Library {name}{self._label(server)} lists {len(songs)} songs where it had {had}: {len(gone)} would "
                "be removed here, which is too many to be sure of. Nothing was removed; if they're really gone, untick "
                "the library and tick it again", "warn")
            return 0
        removed = self.store.remove_items(server, gone)
        self.store.event(f"Library {name}{self._label(server)}: {len(gone)} songs are gone from the server"
                         + (f"; {removed} forgotten here with their analysis" if removed else "")
                         + (f", {len(gone) - removed} kept (another server still has them)" if len(gone) - removed else ""))
        return removed

    def _any_chosen(self):
        return any(self.store.setting(folders_key(s["id"])) for s in self.servers.all()) or bool(self.chosen(MAIN))

    def _library_loop(self):
        """Reads the chosen libraries again every few hours, for songs added to the servers since."""
        while not self._stop.wait(60.0):
            try:
                if not self._any_chosen():
                    continue
            except ServerError:
                continue
            last = self.store.setting("library_read_at", 0) or 0
            if time.time() - last < LIBRARY_RESCAN_SECONDS:
                continue
            try:
                self.read_libraries()
            except Exception as e:  # the server away: try again next time
                self.store.set_setting("library_read_at", time.time())
                if isinstance(e, ServerError):
                    _log.warning("Couldn't read the libraries (tried again in %d hours): %s", LIBRARY_RESCAN_SECONDS // 3600, e)
                else:
                    _log.exception("Reading the libraries went wrong")

    REGRID_REST = 0.01  # seconds rested after each song worked out again, so the app's questions are answered meanwhile

    def regrid(self):
        """Works out again, from their saved beats, the results of an older Siansa Beats (no model needed). Results
        an update didn't change are only marked (:data:`beats.grid.UNCHANGED_FOR`), and each song worked out is
        followed by a short rest (:data:`REGRID_REST`): it's plain Python, and without the rest it held up every answer
        to the app while it ran (DJ mixes took 30 s to start after 0.75, 3 Dec)."""
        kept = self.store.mark_unchanged(grid.UNCHANGED_FOR, grid.ANALYSIS_VERSION)
        if kept:
            self.store.event(f"{kept} songs come out the same after the update: kept as they are")
        stale = self.store.stale_results(grid.ANALYSIS_VERSION)
        # A result without saved beats can't be worked out from them (0.94.1: 221 songs were "worked out again" at
        # every start and never were). Each is analysed once more from its sound, in case the beats went missing
        # (a bad download): its new result is up to date, and one that fails shows as failed. Its old result is
        # marked up to date meanwhile, so it isn't counted here again.
        empty = self.store.stale_without_beats(grid.ANALYSIS_VERSION)
        if empty:
            queued = sum(1 for song_id, _ in empty if self.store.queue(song_id, force=True))
            for song_id, model in empty:
                self.store.update_result(song_id, model, {"analysis_version": grid.ANALYSIS_VERSION})
            self.store.event(f"{len(empty)} songs had no saved beats to work out again: {queued} analysed again from "
                             "their sound, once")
            stale = [s for s in stale if s not in set(empty)]
        if stale:
            self.store.event(f"Working out {len(stale)} songs again from their saved beats (an update changed how)…")
            self.regridding = {"done": 0, "total": len(stale)}
        started = time.monotonic()
        for song_id, model in stale:
            try:
                row = self.store.result(song_id, model, with_beats=True)
                song = self.store.song(song_id) or {}
                if row and row.get("beats"):
                    values = grid.analyse(row["beats"], row["downbeats"], song.get("duration") or row["beats"][-1],
                                          row.get("levels"))
                    self.store.update_result(song_id, model, values, vocals_again=row.get("beats_per_bar") == 2
                                             and values["beats_per_bar"] != 2)
            except Exception as e:  # one odd song never stops the rest
                _log.debug("Working out %s again failed", song_id, exc_info=True)
                self.store.event(f"Couldn't work out {song_id} again: {e}", "warn")
            self.regridding["done"] += 1
            self._stop.wait(self.REGRID_REST)
        self.regridding = None
        if stale:
            self.store.event(f"Worked out {len(stale)} songs again from their saved beats in "
                             f"{time.monotonic() - started:.0f}s")
        # Songs that failed on a bug since fixed (0.15.0: short tracks off mixed CDs, bars past the measured sound)
        # are analysed again, once: a song that fails again keeps its new error.
        retry = [r["id"] for r in self.store.failed() if any(sign in (r.get("error") or "") for sign in FIXED_ERRORS)]
        for song_id in retry:
            self.store.queue(song_id, force=True)
        if retry:
            self.store.event(f"Analysing {len(retry)} failed songs again: what failed them is fixed")
            self.wake()
        unheard = self.store.without_levels()
        for song_id in unheard:
            self.store.queue(song_id, force=True)
        if unheard:
            self.store.event(f"Analysing {len(unheard)} songs again to measure their sound, for their phrases")
            self.wake()
        return len(stale)

    # ---- genres: styles from the sound ----

    def taxonomy(self):
        """The style model's 400 styles, findable by name, or ``None`` without the model."""
        if self._taxonomy is None and self.style is not None and self.style.available:
            from . import style as style_module

            self._taxonomy = genres.Taxonomy(style_module.labels(self.style.models_dir))
        return self._taxonomy

    def _style(self, song, samples, rate, ranked=None, first=None):
        """Gives a song its styles from ``samples`` (or ``ranked``, heard already in a pass of several, ``first``
        saying whether that pass loaded the model): its genres (:mod:`beats.genres`). Never fails the song."""
        if self.style is None or not self.style.available:
            return
        if first is None:
            first = not self.style.loaded
        try:
            started = time.monotonic()
            if ranked is None:
                ranked = self.style(samples, rate)
            seconds = time.monotonic() - started
            if first:
                where = getattr(self.style, "backend", None) or "?"
                precision = getattr(self.style, "precision", None)
                name = getattr(getattr(self.style, "spec", None), "name", "Discogs-EffNet")
                self.store.event(f"Style model ({name}) loaded on the {where}"
                                 f"{' in half precision' if precision == 'fp16' else ''} in {self.style.load_seconds or 0:.1f}s")
                if getattr(self.style, "problem", None):
                    self.store.event(self.style.problem, "warn")
            top = ranked[:STYLE_KEEP]
            self.store.set_genres(song["id"], "sound", [l for l, _ in top], [round(v, 4) for _, v in top])
            self._style_checked()
            _log.debug("%s – %s: sounds like %s (%.2fs)", song.get("artist"), song.get("title"),
                       ", ".join(f"{l.partition('---')[2]} {v:.2f}" for l, v in top[:3]), seconds)
        except Exception as e:
            _log.warning("%s – %s: couldn't hear its style: %s", song.get("artist"), song.get("title"), e,
                         exc_info=not isinstance(e, RuntimeError))
            self.store.set_genres(song["id"], "sound-failed", [str(e)[:200] or e.__class__.__name__])

    def _style_checked(self):
        """Says, once, how the GPU's styles compared with the CPU's on the first real song (0.37.1); a GPU that
        disagreed is already let go by the model, and every song's styles are marked to be heard again."""
        checked = getattr(self.style, "checked", None)
        if not checked or self._style_check_said:
            return
        self._style_check_said = True
        if checked["ok"]:
            self.store.event(f"Style model: the GPU agrees with the CPU (scores within {checked['diff']})")
            return
        doubted = self.store.doubt_styles()
        self.store.event(f"{self.style.problem}: {doubted} songs", "warn")
        _log.warning("Style model: %s (%d songs to hear again)", self.style.problem, doubted)

    def style_both_ways(self, song_id):
        """Hears one song's styles again now, on the GPU and the CPU alike (0.37.1): ``{"gpu", "cpu"}``, each the
        best five as ``[(style, score)]`` (the GPU's None without one), and keeps the trusted ones as the song's."""
        song = self.store.song(song_id) or {"id": song_id, "title": song_id, "artist": ""}
        fd, path = tempfile.mkstemp(prefix="style-", dir=self.data_dir)
        os.close(fd)
        try:
            size = self.download(song_id, path)
            samples = self.decode(path, STYLE_RATE) if self.decode_takes_rate else self.decode(path)
            rate = STYLE_RATE if self.decode_takes_rate else self.decode_rate
            both = self.style.both(samples, rate)
            self._style(song, samples, rate)
            out = {way: None if ranked is None else [(l.partition("---")[2] or l, round(v, 4)) for l, v in ranked[:5]]
                   for way, ranked in both.items()}
            # What was heard: the song as Beats has it and the file it got, so a song taken for another shows.
            out["song"] = {k: song.get(k) for k in ("id", "title", "artist", "album", "duration", "path", "server")}
            out["from"] = [list(w) for w in (self.store.where(song_id) or [])]
            out["file"] = {"bytes": size, "seconds": round(len(samples) / rate, 1)}
            return out
        finally:
            if os.path.exists(path):
                os.remove(path)

    def compare_with_tags(self):
        """Works out how often the songs' sound agrees with their tags (:func:`beats.genres.agreement`, shown on the
        page; the tags play no part in a song's genres). The number of songs compared, or 0 when nothing changed.

        Kept in the database with the count of genre changes it was made at (0.94.1): it read every song's genres at
        every start, a few seconds that held up the first answers to the apps. It's counted again only when a song's
        tag or sound genres changed since."""
        changed = self.store.setting("genres_changed", 0)
        kept = self.store.setting("genre_report")
        if kept and kept.get("changed") == changed and kept.get("report") is not None:
            self.genre_report = kept["report"]
            return 0
        taxonomy = self.taxonomy()
        if taxonomy is None:
            return 0
        rows = self.store.genre_rows()
        report = [(by["sound"], _merge(taxonomy.match(label) for label, _ in by.get("tag", [])))
                  for by in rows.values() if by.get("sound")]
        self.genre_report = genres.agreement(report)
        self.store.set_setting("genre_report", {"changed": changed, "report": self.genre_report})
        return len(report)

    def _style_loop(self):
        """Gives the songs analysed before the style model their styles while the queue is empty: the next songs are
        fetched and decoded while the model hears these (0.41), and a GPU hears a few at once."""
        done_since_report = 0
        while not self._stop.wait(2.0):
            if self.style is None or not self.style.available or self.paused or self.held:
                continue
            if self.current or self.preparing or self.queue_waits():
                continue  # new songs first: they get their styles on the way
            asks = self.store.asks
            waiting = self.store.songs_without_style(limit=20, away=self.away())
            if not waiting:
                if done_since_report:
                    self.compare_with_tags()
                    done_since_report = 0
                self._stop.wait(60.0)
                continue
            done_since_report += self._style_round(waiting, asks)
            if done_since_report >= STYLE_REPORT_EVERY:
                self.compare_with_tags()
                done_since_report = 0

    def _style_round(self, waiting, asks=None):
        """Hears ``waiting`` (ids) in passes of :attr:`StyleModel.songs_at_once`, with the songs of the next pass
        downloading and decoding in the background while this one is heard. How many were dealt with. Stops when a song was asked for by itself since ``asks``
        (:attr:`Store.asks`, 1.11): it's first in the next list."""
        from concurrent.futures import ThreadPoolExecutor

        # Asked again for each pass: the model loads with the first song, and a GPU hears two from then on.
        def at_once():
            return max(1, int(getattr(self.style, "songs_at_once", 1) or 1))

        ids, dealt = iter(waiting), 0
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="beats-style-fetch") as pool:
            fetched = []

            def ahead():
                while len(fetched) < 2 * SONGS_AT_ONCE_MOST:
                    song_id = next(ids, None)
                    if song_id is None:
                        return
                    fetched.append(pool.submit(self._fetch_for_style, song_id))

            try:
                ahead()
                while fetched:
                    if (self._stop.is_set() or self.paused or self.held or self.queue_waits()
                            or (asks is not None and self.store.asks != asks)):
                        break
                    many = min(at_once(), len(fetched))
                    group = [f.result() for f in fetched[:many]]  # one that broke leaves the others to be let go below
                    del fetched[:many]
                    try:
                        ahead()
                    finally:
                        self._style_pass(group)  # removes its files, whatever happens
                    dealt += len(group)
            finally:  # stopped, or broken off: what's already fetched is let go
                for f in fetched:
                    f.cancel()
                for f in fetched:
                    if not f.cancelled() and f.exception() is None:
                        self._drop_fetched(f.result())
        return dealt

    def _fetch_for_style(self, song_id):
        """A song's sound for the style model, got in the background: ``{"song", "path", "samples", "rate",
        "downloaded", "decoded"}``, or ``{"song", "path", "error"}`` when it couldn't be got."""
        song = self.store.song(song_id) or {"id": song_id, "title": song_id, "artist": ""}
        fd, path = tempfile.mkstemp(prefix="style-", dir=self.data_dir)
        os.close(fd)
        try:
            started = time.monotonic()
            self.download(song_id, path)
            downloaded = time.monotonic() - started
            samples = self.decode(path, STYLE_RATE) if self.decode_takes_rate else self.decode(path)
            return {"song": song, "path": path, "samples": samples, "downloaded": downloaded,
                    "decoded": time.monotonic() - started - downloaded,
                    "rate": STYLE_RATE if self.decode_takes_rate else self.decode_rate}
        except Exception as e:  # Navidrome away, a file ffmpeg can't read
            return {"song": song, "path": path, "error": e}

    def _drop_fetched(self, got):
        if got.get("path") and os.path.exists(got["path"]):
            os.remove(got["path"])

    def _style_pass(self, group):
        """Hears the fetched songs of ``group`` in one pass (one by one when the pass fails), keeping each one's
        styles or why it has none; their files are removed after."""
        heard = []
        try:
            for got in group:
                if isinstance(got.get("error"), ServerAway):  # nothing wrong with the song: heard once the server's back
                    continue
                if "error" in got:  # marked, so it isn't tried again and again
                    e, song = got["error"], got["song"]
                    _log.warning("%s – %s: couldn't get its sound for its style: %s", song.get("artist"), song.get("title"), e)
                    self.store.set_genres(song["id"], "sound-failed", [str(e)[:200] or e.__class__.__name__])
                else:
                    heard.append(got)
            if not heard:
                return
            self.last_work = time.time()
            first = heard[0]["song"]
            self.styling = {"id": first["id"], "title": first.get("title"), "artist": first.get("artist"), "since": time.time(),
                            "with": len(heard) - 1}
            started = time.monotonic()
            many = getattr(self.style, "many", None)
            ranked, loads = None, not self.style.loaded
            if many is not None and len(heard) > 1:
                try:
                    ranked = many([(got["samples"], got["rate"]) for got in heard])
                except Exception as e:  # one of them is odd, or they don't fit the GPU together: each on its own
                    if "out of memory" in str(e).lower() and callable(getattr(self.style, "one_at_a_time", None)):
                        # Not tried again (0.42.2): a card that can't take two pays for every try.
                        if self.style.one_at_a_time(f"a pass of {len(heard)} songs ran out of its memory ({str(e)[:80]})"):
                            self.store.event(self.style.problem, "warn")
                            _log.warning("Styles: %s", self.style.problem)
                    else:
                        _log.warning("Styles: a pass of %d songs failed (%s); heard one by one", len(heard), e)
            pass_seconds = time.monotonic() - started
            for i, got in enumerate(heard):
                song = got["song"]
                own = time.monotonic()
                self._style(song, got["samples"], got["rate"], ranked[i] if ranked is not None else None, first=loads and i == 0)
                _log.debug("%s – %s: style of a song analysed before: download %.2fs, decode %.2fs, model %.2fs%s",
                           song.get("artist"), song.get("title"), got["downloaded"], got["decoded"],
                           pass_seconds / len(heard) if ranked is not None else time.monotonic() - own,
                           f" (one of {len(heard)} in a pass)" if ranked is not None else "")
        finally:
            self.styling = None
            for got in group:
                self._drop_fetched(got)

    def _measure(self, song, path, samples, rate):
        """Measures the song's loudness, fades and key, keeping why when it can't: never stops its analysis."""
        started = time.monotonic()
        try:
            values = self.sound(path, samples, rate)
            self.store.save_measure(song["id"], values, loudness.VERSION)
            _log.debug("%s – %s: %s LUFS, key %s %s, in %.2fs", song.get("artist"), song.get("title"),
                       values.get("ref_lufs"), values.get("key"), values.get("scale"), time.monotonic() - started)
        except Exception as e:
            _log.warning("%s – %s: couldn't measure its loudness: %s", song.get("artist"), song.get("title"), e)
            self.store.save_measure(song["id"], {}, loudness.VERSION, str(e) or e.__class__.__name__)

    # ---- how a song sounds (0.27): AudioMuse-AI's vectors and moods, made here ----

    HEAR_IDLE_SECONDS = 60.0

    def _hear(self, song, path):
        """Hears the song at ``path`` for its sound and keeps it (or why not): never stops its analysis. True when
        it was heard."""
        if self.hearer is None or not self.hearer.available:
            return False
        started, first = time.monotonic(), not self.hearer.loaded
        try:
            values = self.hearer(path)
            self.store.save_sound([{"song_id": song["id"], **values}], source="beats")
            if first:
                self.store.event(f"The models that hear a song's sound loaded in {self.hearer.load_seconds or 0:.1f}s")
            _log.debug("%s – %s: heard in %.2fs (%s)", song.get("artist"), song.get("title"),
                       time.monotonic() - started, values.get("moods"))
            return True
        except Exception as e:
            _log.warning("%s – %s: couldn't hear its sound: %s", song.get("artist"), song.get("title"), e)
            self.store.sound_failed(song["id"], str(e) or e.__class__.__name__)
            return False

    # ---- catching up (0.81): what songs analysed before still lack, one download a song ----

    def _try_again(self):
        """Every :data:`TRY_AGAIN_EVERY` seconds, asks again for the songs whose analysis failed for a reason that
        passes (:func:`passes`), said in the activity. Before 1.10 a song that met a full GPU once stayed failed."""
        now = time.monotonic()
        if self._tried_again is not None and now - self._tried_again < TRY_AGAIN_EVERY:
            return
        self._tried_again = now
        again = self.store.try_again(passes, TRIES_AGAIN, TRY_AGAIN_REST)
        if again:
            self.store.event("Trying songs again that failed for a reason that may have passed: "
                             + ", ".join(f"{n} for their {self.TASK_NAMES[task]}" for task, n in again.items()))
            if "beats" in again:
                self.wake()

    def _later(self, song_id, why, seen):
        """Whether a song measured before, whose keys couldn't be read again now because of ``why``, is put off for an
        hour: for a reason that passes, :data:`TRIES_AGAIN` times. Without it a full disk would mark a whole library as
        read again within minutes, with the keys of before. A reason that's the machine's (:data:`MACHINES`) costs the
        song none of its tries: catching up rests instead, :data:`TRY_AGAIN_EVERY` seconds, as it does after
        :data:`PUT_OFF_IN_A_ROW` songs put off with none read between them. ``seen``: the version it was kept at when the
        work began; one asked for again since isn't put off, as that is still to be done."""
        kept = self.store.measure(song_id)
        tries = self._put_off.get(song_id, (0, 0.0))[0] + 1
        now = time.monotonic()
        measured = kept and kept.get("error") is None and kept.get("ref_lufs") is not None
        if measured and _the_machines(why):
            self._rests_until = now + TRY_AGAIN_EVERY
            return True
        if measured and kept.get("version") != seen:
            return True
        if not measured or not passes(why) or tries > TRIES_AGAIN:
            self._put_off.pop(song_id, None)
            return False
        self._put_off[song_id] = (tries, now + TRY_AGAIN_REST)
        self._put_off_in_a_row += 1
        if self._put_off_in_a_row >= PUT_OFF_IN_A_ROW:
            self._put_off_in_a_row, self._rests_until = 0, now + TRY_AGAIN_EVERY
        return True

    def asked_for(self, song_id):
        """A song asked for by itself: it isn't put off any longer, and a paused analysis carries on, or it would wait
        unseen."""
        self._put_off.pop(song_id, None)
        self.store.asks += 1  # a list made while it was still put off is left for one that has it
        if self.paused:
            self.pause(False)
        self.wake()

    CATCH_UP_REST = 0.25  # seconds between songs, so the rest isn't crowded

    def _lacking(self, limit=20):
        """The next songs with what each still lacks, of what this install can make: their loudness and ends always,
        their map with the fingerprint model, their sound with the models that hear it. Songs put off (:meth:`_later`)
        aren't asked for their loudness until their hour is over, so the songs after them have their turn."""
        now = time.monotonic()
        put_off = [song_id for song_id, (_, until) in list(self._put_off.items()) if until > now]
        maps = fingerprint.VERSION if self.fingerprinter is not None and getattr(self.fingerprinter, "available", False) else None
        sound = self.hearer is not None and bool(getattr(self.hearer, "available", False))
        return self.store.missing(loudness.VERSION, maps_version=maps, ticked=self.ticked() if maps is not None else None,
                                  sound=sound, limit=limit, away=self.away(), put_off=put_off)

    def _catch_up_idle(self):
        """How long to wait before looking again, when nothing was lacking: the shortest of what's looked for."""
        waits = [self.MEASURE_IDLE_SECONDS]
        if self.hearer is not None and getattr(self.hearer, "available", False):
            waits.append(self.HEAR_IDLE_SECONDS)
        if self.fingerprinter is not None and getattr(self.fingerprinter, "available", False):
            waits.append(self.PRINT_IDLE_SECONDS)
        return min(waits)

    def _catch_up_loop(self):
        """Gives songs analysed before what they still lack (their loudness and ends, their map, their sound), one song
        at a time, while nothing else is being done (new songs get all of it on the way).

        One job where there were three (0.81: each job looks at what's missing and starts only
        if something is): what's kept of a song says what it lacks, and the song is downloaded once for all of
        it. Before, the loudness, the maps and the sound each had a loop that got the song for itself, and two had to be
        kept off the same song. What's measured, and how, is as before: each part is made by the function that made
        it."""
        while not self._stop.wait(3.0):
            if (self.paused or self.held or self.current or self.preparing or self.styling or self.regridding
                    or self.queue_waits()):
                continue
            self._try_again()
            if time.monotonic() < self._rests_until:
                continue
            asks = self.store.asks
            waiting = self._lacking()
            if not waiting:
                self._stop.wait(self._catch_up_idle())
                continue
            # The next song is downloaded while this one is worked on (0.78.2): the network and the work overlap.
            ahead = None
            try:
                for i, (song_id, lacks) in enumerate(waiting):
                    if (self._stop.is_set() or self.paused or self.held or self.styling or self.regridding
                            or self.queue_waits() or time.monotonic() < self._rests_until
                            or self.store.asks != asks):  # a song asked for by itself (1.11): it's first in the next list
                        break
                    fetched = ahead.result() if ahead is not None else None
                    ahead = self._fetch_ahead(waiting[i + 1][0], for_map="map" in waiting[i + 1][1]) if i + 1 < len(waiting) else None
                    self._catch_up(song_id, lacks, fetched)
                    self._stop.wait(self.CATCH_UP_REST)
            finally:
                if ahead is not None:  # stopped with one downloaded: let it go
                    left = ahead.result()
                    if left and os.path.exists(left[0]):
                        os.remove(left[0])

    def _not_worked(self, began, worked):
        """Takes back the :attr:`last_work` a song set at ``began``, to what it was (``worked``): nothing came of it, so
        the models may still go. Another song worked on since then keeps its own time."""
        if self.last_work == began:
            self.last_work = worked

    def _catch_up(self, song_id, lacks, fetched=None):
        """Makes what ``song_id`` lacks (``{"loudness", "map", "sound"}``) from one download of it; ``fetched``,
        ``(path, samples)`` of a download already made (:meth:`_fetch_ahead`), saves getting it here. A song that can't
        be had is kept as failed for each thing it lacked, so it isn't asked for again and again."""
        worked, self.last_work = self.last_work, (began := time.time())
        song = self.store.song(song_id)
        seen = (self.store.measure(song_id) or {}).get("version")
        path, prints = fetched or (None, None)
        if song is None:  # removed since it was listed (0.82, Clean database): nothing is written for a song that's gone
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass
            return
        try:
            if path is None:
                fd, path = tempfile.mkstemp(prefix="catch-up-", dir=self.data_dir)
                os.close(fd)
                try:
                    self.download(song_id, path)
                except ServerAway:  # it still lacks what it lacked: made once the server is back
                    self._not_worked(began, worked)
                    return
                except Exception as e:  # a file gone
                    why = str(e) or e.__class__.__name__
                    _log.warning("%s – %s: couldn't get the song for its %s: %s", song.get("artist"), song.get("title"),
                                 ", ".join(sorted(lacks)), e)
                    if _the_machines(why):  # every song would fail now: none is marked, and all wait a while
                        self._rests_until = time.monotonic() + TRY_AGAIN_EVERY
                        return
                    if "loudness" in lacks and not self._later(song_id, why, seen):
                        self.store.measure_failed(song_id, loudness.VERSION, why, seen)
                    if "map" in lacks:
                        self.store.save_map(song_id, None, fingerprint.VERSION, why)
                    if "sound" in lacks:
                        self.store.sound_failed(song_id, why)
                    return
            if "sound" in lacks:
                self.hearing = {"id": song_id, "title": song.get("title"), "artist": song.get("artist"), "since": time.time()}
                try:
                    self._hear(song, path)
                finally:
                    self.hearing = None
            if "loudness" in lacks:
                self._measure_from(song, path)
            # Asked again here: a song that was only due its ends has just been given them, not its map.
            if "map" in lacks and not self.store.has_map(song_id, fingerprint.VERSION):
                self._print_from(song_id, path, prints)
        finally:
            if path and os.path.exists(path):
                os.remove(path)

    def _measure_from(self, song, path):
        """The loudness, fades, key and ends of the song at ``path`` (downloaded), kept, or why not. A song measured
        before whose keys alone are new (1.10) isn't measured for its loudness again."""
        song_id, kept = song["id"], None
        self.measuring = {"id": song_id, "title": song.get("title"), "artist": song.get("artist"), "since": time.time()}
        try:
            kept = self.store.measure(song_id)
            # The limit may have been set since its beats were found: it isn't decoded, and keeps what's known of it.
            too_long(song.get("duration") or ((kept or {}).get("duration_ms") or 0) / 1000.0)
            samples = self.decode(path)
            if kept and kept.get("error") is None and kept.get("ref_lufs") is not None and \
                    0 < (kept.get("version") or 0) < loudness.KEYS_VERSION and loudness.VERSION == loudness.KEYS_VERSION:
                # 1.10: only its keys are found another way; its loudness and fades are as they'd be measured now.
                self.store.save_keys(song_id, {**(key_finder.find(samples, self.decode_rate) or {}),
                                               **edges.measure(samples, self.decode_rate)}, loudness.VERSION, kept["version"])
            else:
                self._measure(song, path, samples, self.decode_rate)
            self._put_off_in_a_row = 0
        except Exception as e:  # a file ffmpeg can't read: kept, so it isn't tried again and again
            _log.warning("%s – %s: couldn't get its sound for its loudness: %s", song.get("artist"), song.get("title"), e)
            why = str(e) or e.__class__.__name__
            if not self._later(song_id, why, (kept or {}).get("version")):
                self.store.measure_failed(song_id, loudness.VERSION, why, (kept or {}).get("version"))
        finally:
            self.measuring = None

    # ---- each song's map (0.78): fingerprints, loudness and percussion ----

    PRINT_IDLE_SECONDS = 60.0

    def _fetch_ahead(self, song_id, for_map=True):
        """``song_id`` downloaded, and decoded for its map when it's due one (``for_map``), started now in the
        background: ``(path, samples)`` once done, None if it couldn't be had (asked for again then, when its turn
        comes). Its samples are None when they weren't wanted or couldn't be decoded here: they're decoded again in its
        turn, where a failure is kept."""
        result = concurrent.futures.Future()

        def fetch():
            path = None
            try:
                fd, path = tempfile.mkstemp(prefix="ahead-", dir=self.data_dir)
                os.close(fd)
                self.download(song_id, path)
                samples = None
                if for_map and self.fingerprinter is not None and getattr(self.fingerprinter, "available", False):
                    try:
                        from . import analyser

                        samples = analyser.decode(path, fingerprint.RATE)
                    except Exception:
                        samples = None
                result.set_result((path, samples))
            except Exception:
                if path and os.path.exists(path):
                    os.remove(path)
                result.set_result(None)

        threading.Thread(target=fetch, name="beats-prints-ahead", daemon=True).start()
        return result

    def ticked(self):
        """``[(server, folder)]`` of every ticked library, on every server (0.78.5): what new maps are made for."""
        return [(s["id"], folder) for s in self.servers.all() for folder in self.chosen(s["id"])]

    def _print_from(self, song_id, path, samples=None):
        """The map of the song at ``path`` (downloaded), saved; nothing without the model."""
        if self.fingerprinter is None or not self.fingerprinter.available or self.decode_ends is None:
            return
        song = self.store.song(song_id) or {"id": song_id, "title": song_id, "artist": ""}
        self.printing = {"id": song_id, "title": song.get("title"), "artist": song.get("artist"), "since": time.time()}
        started = time.monotonic()
        try:
            from . import analyser

            if samples is None:
                samples = analyser.decode(path, fingerprint.RATE)  # the whole song, at 8 kHz: quick
            song_map = fingerprint.song_map(self.fingerprinter, samples)
            self.store.save_map(song_id, song_map, fingerprint.VERSION)
            self.fingerprint_seconds = time.monotonic() - started
            _log.debug("%s – %s: its map (%d windows) in %.2fs", song.get("artist"), song.get("title"),
                       song_map["count"], self.fingerprint_seconds)
        except Exception as e:
            _log.warning("%s – %s: couldn't make its map: %s", song.get("artist"), song.get("title"), e)
            self.store.save_map(song_id, None, fingerprint.VERSION, str(e) or e.__class__.__name__)
        finally:
            self.printing = None

    # ---- memory (0.34): the models go when there's nothing to analyse ----

    def busy(self):
        """Whether a song is being worked on right now, in any of the ways."""
        return bool(self.held or self.current or self.preparing or self.styling or self.hearing or self.measuring
                    or self.regridding or getattr(self, "printing", None))

    def let_models_go_if_idle(self, now=None, idle=memory.MODELS_IDLE):
        """Lets Beat This!, the style model and the models that hear a song go after ``idle`` seconds without a song
        to analyse, and hands their memory back; they load again with the next song. True when any went."""
        now = now or time.time()
        if self.busy() or now - self.last_work < idle:
            return False
        before = memory.rss_mb()
        gone = [name for name, model in (("Beat This!", self.tracker), ("the style model", self.style),
                                         ("the models that hear a song", self.hearer),
                                         ("the fingerprint model", getattr(self, "fingerprinter", None)))
                if model is not None and callable(getattr(model, "unload", None)) and model.unload()]
        if not gone:
            return False
        after = memory.trim()
        held = f" · memory {memory.said(before)}, now {memory.said(after)}" if before is not None and after is not None else ""
        self.store.event(f"Let go after {int(idle // 60)} minutes without a song to analyse: {', '.join(gone)}{held}")
        return True

    # ---- the work ----

    def _put_back(self, song_id):
        """Puts back in the queue the song a loop was on when it broke off (:meth:`_keep_going`): left as it was, it
        would show as being worked on until the next restart. None, once that's written."""
        if song_id is not None:
            self.store.set_state(song_id, "queued")

    def _prepare_loop(self):
        """Downloads, decodes and measures the next song while the model works on this one."""
        self._claimed = self._put_back(self._claimed)
        self.preparing = None  # or the page would show it, and Only vocals wait for it, while paused
        while not self._stop.is_set():
            # Close to the container's memory limit (0.80.1): the next song waits until the model is done with this one,
            # as decoding and hearing it meanwhile is what goes over the limit and gets the service stopped.
            if self.current and not self.paused and memory.tight():
                if not self._waited_for_memory:
                    self._waited_for_memory = True
                    _log.info("Memory is close to the container's limit (%s of %s): one song at a time",
                              memory.said(memory.rss_mb()), memory.said(memory.limit_mb()))
                self._wake.wait(timeout=1.0)
                continue
            song_id = None if self.paused or self.held else self.store.claim_next(self.away())
            if song_id is not None:
                _log.debug("Next song: %s", song_id)
            if song_id is None:
                self._wake.wait(timeout=5.0)
                self._wake.clear()
                continue
            self._claimed = song_id
            prepared = self.prepare(song_id)
            self._claimed = None
            while prepared and not self._stop.is_set():
                try:
                    self._ready.put(prepared, timeout=1.0)
                    break
                except queue.Full:
                    continue
            self.preparing = None  # handed to the model (shown as "next" until then)

    def _run(self):
        """Runs the model on each prepared song in turn."""
        self._finishing = self._put_back(self._finishing)
        while not self._stop.is_set():
            try:
                prepared = self._ready.get(timeout=1.0)
            except queue.Empty:
                continue
            self._finishing = prepared["song"]["id"]
            self.finish(prepared)
            self._finishing = None

    def _step(self, holder, song_id, step):
        self.store.set_state(song_id, step)
        if holder:
            holder["step"] = step
            holder["since"] = time.time()

    def work(self, song_id):
        """One song from start to end, in this thread."""
        prepared = self.prepare(song_id)
        self.preparing = None
        if prepared:
            self.finish(prepared)

    def prepare(self, song_id):
        """Downloads, decodes and measures the song: what :meth:`finish` needs, or ``None`` when it failed."""
        worked, self.last_work = self.last_work, (began := time.time())
        song = self.store.song(song_id) or {"id": song_id, "title": song_id, "artist": "", "duration": 0}
        holder = self.preparing = {"id": song_id, "title": song["title"], "artist": song["artist"], "step": None,
                                   "since": time.time()}
        path = None
        label = f"{song['artist']} – {song['title']} ({song_id})"
        _log.debug("%s: preparing (%s, %.0fs long)", label, song.get("suffix") or "?", song.get("duration") or 0)
        try:
            too_long(song.get("duration"))
            self._step(holder, song_id, "downloading")
            started = time.monotonic()
            fd, path = tempfile.mkstemp(prefix="song-", dir=self.data_dir)
            os.close(fd)
            size = self.download(song_id, path)
            download_seconds = time.monotonic() - started
            _log.debug("%s: downloaded %.1f MB in %.2fs", label, size / 1e6, download_seconds)

            self._step(holder, song_id, "decoding")
            started = time.monotonic()
            samples = self.decode(path)
            decode_seconds = time.monotonic() - started
            _log.debug("%s: decoded %d samples (%.1fs of sound) in %.2fs", label, len(samples), len(samples) / 22_050.0,
                       decode_seconds)
            too_long(len(samples) / float(self.decode_rate or 22_050))  # a file whose server didn't say its length
            # What its library asks for (0.40): the rest is left out on the way. Its beats again (1.11): they alone, as what
            # else is known of it stays, and what it lacks is made afterwards (:meth:`_catch_up`).
            wants = set() if self.store.only_beats(song_id) else self.store.wanted(song_id)
            if "styles" in wants:
                self._style(song, samples, self.decode_rate)
            if "loudness" in wants:
                self._measure(song, path, samples, self.decode_rate)
            if "sound" in wants:
                self._hear(song, path)
            try:
                levels = self.measure(samples)
                _log.debug("%s: measured the sound", label)
            except Exception as e:  # the phrases need it, the beats don't: carry on without
                levels = None
                _log.debug("%s: measuring the sound failed", label, exc_info=True)
                self.store.event(f"{song['artist']} – {song['title']}: couldn't measure the sound for phrases: {e}", "warn")
            self._step(holder, song_id, "ready")
            return {"song": song, "samples": samples, "levels": levels, "size": size,
                    "download_seconds": download_seconds, "decode_seconds": decode_seconds}
        except ServerAway:  # back in the queue, where it was
            self.preparing = None
            self._not_worked(began, worked)
            self.store.set_state(song_id, "queued")
            return None
        except Exception as e:  # one song failing never stops the queue
            self.preparing = None
            self._failed(song, e)
            return None
        finally:
            if path and os.path.exists(path):
                os.remove(path)

    def _failed(self, song, e):
        message = str(e) or e.__class__.__name__
        self.last_error = message
        self.store.set_state(song["id"], "failed", message)
        self.store.event(f"{song['artist']} – {song['title']} failed: {message}", "error")
        # The whole story for anything unexpected; Navidrome's and the decoder's own errors say enough.
        if isinstance(e, (SubsonicError, RuntimeError)):
            _log.debug("%s (%s): %s", song.get("title"), song["id"], e.__class__.__name__)
        else:
            _log.error("Unexpected error on %s (%s)", song.get("title"), song["id"], exc_info=e)

    def finish(self, prepared):
        """Runs the model on a prepared song and saves what it found."""
        song, samples, levels = prepared["song"], prepared["samples"], prepared["levels"]
        song_id, size = song["id"], prepared["size"]
        download_seconds, decode_seconds = prepared["download_seconds"], prepared["decode_seconds"]
        holder = self.current = {"id": song_id, "title": song["title"], "artist": song["artist"], "step": None,
                                 "since": time.time()}
        try:
            duration = len(samples) / 22_050.0
            self._step(holder, song_id, "analysing")
            first = not getattr(self.tracker, "loaded", True)
            started = time.monotonic()
            beats, downbeats = self.tracker(samples)
            model_seconds = time.monotonic() - started
            if first:  # the first song also loaded the model: its time is the song's alone
                model_seconds -= getattr(self.tracker, "load_seconds", 0) or 0
            if first:
                where = getattr(self.tracker, "device_name", None) or getattr(self.tracker, "device", None) or "?"
                self.store.event(f"Model {self.model_name} loaded on {where} in "
                                 f"{getattr(self.tracker, 'load_seconds', 0) or 0:.1f}s")
                note = getattr(self.tracker, "device_note", None)
                if note:
                    self.store.event(note, "warn")
                if self.on_loaded:
                    self.on_loaded(note)

            _log.debug("%s – %s: the model found %d beats, %d downbeats in %.2fs", song["artist"], song["title"],
                       len(beats), len(downbeats), model_seconds)
            values = grid.analyse(beats, downbeats, duration or song["duration"], levels)
            _log.debug("%s – %s: %s", song["artist"], song["title"],
                       ", ".join(f"{k} {round(values[k], 3) if isinstance(values[k], float) else values[k]}" for k in ("bpm", "grid_bpm", "steady", "on_grid", "beats_per_bar",
                                                                    "first_downbeat_ms", "phrase_bars", "phrase_count",
                                                                    "downbeat_source") if k in values))
            values.update(download_seconds=download_seconds, decode_seconds=decode_seconds, model_seconds=model_seconds)
            self.store.save_result(song_id, self.model_name, values, beats, downbeats, levels)
            self.store.set_state(song_id, "done")
            bpm = f"{values['bpm']:.2f} BPM" if values.get("bpm") else "no steady beat"
            self.store.event(f"{song['artist']} – {song['title']}: {bpm}, {len(beats)} beats, "
                             f"{values.get('beats_per_bar') or '?'} a bar · {size / 1e6:.1f} MB in "
                             f"{download_seconds:.1f}s, decoded in {decode_seconds:.1f}s, model {model_seconds:.1f}s")
        except Exception as e:  # one song failing never stops the queue
            self._failed(song, e)
        finally:
            self.current = None
            self.last_work = time.time()
            # The song's sound, back to the system before the next: whoever handed it over may still hold the dict.
            prepared.clear()
            del samples, levels
            memory.trim()


def _merge(matches):
    styles, found = set(), set()
    for s, g in matches:
        styles |= s
        found |= g
    return styles, found


class _OneServer:
    """The music servers when there's only a client for one (the tests make a Worker with one): the container's own."""

    def __init__(self, client):
        self._client = client
        self.default_id = MAIN

    def client(self, server_id=None):
        return self._client

    def all(self):
        return [{"id": MAIN, "kind": "navidrome", "name": "Navidrome"}]

    def get(self, server_id):
        return self.all()[0] if server_id == MAIN else None

    def several(self):
        return False

    def twins(self, server_id):
        return []
