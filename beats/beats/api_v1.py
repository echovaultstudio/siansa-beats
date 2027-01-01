"""Siansa Beats' API for the Siansa app, version 1 (``/api/v1/…``): what the app asked the Siansa Beats (dev) plugin for
until 0.20, answered by Siansa Beats itself (Beats is its own product, the plugin stays for those who
want it). Its layout only grows: a field is never renamed or dropped within v1, so an older app keeps working. Anything
that would break that is v2, next to v1. The full description is ``openapi.json`` (``GET /api/v1/openapi.json``).

    GET  /api/v1/capabilities          what this Siansa Beats can do now, and how far it is (the app's DJ check)
    GET  /api/v1/profiles?ids=a,b      loudness, fades, key and the beat grid at both ends of up to 500 songs
    GET  /api/v1/genres                every style with songs in its genre by their sound, most first
    GET  /api/v1/genre?name=&limit=    the songs of a genre, by their tags and sound (all without limit): {"name", "styles", "genres", "ids", "weights", "songs", "sure"}
    GET  /api/v1/genre/about?name=     a short description of a genre, from Wikipedia: {"name", "about"}
    GET  /api/v1/songs/genres?ids=a,b  the genres each of up to 500 songs is in by its sound, its best first
    GET  /api/v1/songs/styles/again?ids=  hears up to 10 songs' styles again, on the GPU and the CPU: {"gpu", "cpu"} each
    GET  /api/v1/songs/families?ids=   CLAP's view of up to 20 songs' genre families, and their styles weighed by it (a look, nothing kept)
    POST /api/v1/listens               finished listens of a listener: {"user", "listens": [{"id", "at", "artist", …}]}
    POST /api/v1/skips                 songs left before they counted as a listen: {"user", "skips": [{"id", "at", "heard"}]}
    POST /api/v1/listens/now           what's playing now: {"user", "artist", "title", "album", "album_artist", "duration"}
    POST /api/v1/loves                 a heart given or taken back: {"user", "artist", "title", "loved"}, on to Last.fm
    GET  /api/v1/listens/top?user=&kind=&from=&to=&limit=   a listener's most listened songs, artists or albums
    GET  /api/v1/listens/totals?user=&from=&to=&tz=         that stretch in numbers: listens, seconds, artists, hours
    GET  /api/v1/listens/since?user=&after=&limit=          a listener's listens one by one, for the app's own copy (1.4.6)
    GET  /api/v1/similar/albums?track_id=          albums that sound like that song's album (asked of AudioMuse-AI)
    GET  /api/v1/similar/artists?track_id=|artist= artists that sound like that one (asked of AudioMuse-AI)
    GET  /api/v1/mixes/settings?user=  what goes into a listener's mixes, each setting described (0.56)
    POST /api/v1/mixes/settings        {"user", "settings": {name: value}}: changes the ones named
    POST /api/v1/mixes/pick            {"user", "tz", "query", "steering", "size", "weather", "movement", "room", "exclude",
                                       "seed"}: a mix for a sound in words, picked for the listener and the moment; without
                                       "query" Today's mix, whose sound, title and line are chosen here (1.8)
    POST /api/v1/plan                  {"brief"}: a playlist's title, sound search, line and steering, by the AI set up here (0.57)
    POST /api/v1/meet                  {"from", "to"}: how each song's end meets each one's start, by fingerprint (0.78)
    POST /api/v1/blend-pick            {"options", "facts"}: which of the app's DJ blends that fit about as well, by the AI (0.76)
    POST /api/v1/bad-blends            {"from_id", "to_id", "technique", "details"}: a song change marked as bad
    POST /api/v1/grid-reports          {"reports": [{"id", "partner", "end", "off_ms", "kicks", "beat_ms"}]}: grids heard off (0.80)
    GET  /api/v1/backups?user=         a listener's backups of the apps, kept here locked (0.102): the newest first
    GET  /api/v1/backups/file?user=&id=   one of them, as it was sent
    POST /api/v1/backups?user=&device=&kind=&name=&app=   keeps the request's body, a backup locked on the device
    DELETE /api/v1/backups?user=&id=   lets one go
    GET  /api/v1/openapi.json          this API described

Song ids are the music server's own (the app's, when it plays from that server). With several servers (0.23.0:
Navidrome, Emby, Jellyfin, several users of one), every request may say which it means with ``?server=``, its id or
name from the capabilities' ``servers``; without it the default server is meant, so an app from before keeps working.
Ids that are asked about are understood from any server; ids that are answered (a genre's songs) are the named
server's, and songs it doesn't have are left out.

Like the rest of the API, it asks for the password or the API key when one is set (``Authorization: Bearer <key>``,
or Basic with the password).
"""

import json
import os
from http import HTTPStatus

from . import backups as backups_module
from . import genres as genres_module
from . import listens as listens_module
from . import traits as traits_module
from . import __version__
from . import loudness
from . import store as store_module
from .ai import AiError

API = 1
SCHEMA_VERSION = 1  # of the profiles' layout: the plugin's, which the app reads (PluginProfiles.SCHEMA_VERSION)
MAX_IDS = 500
SIMILAR_ASKED = ("track_id", "artist", "server", "limit")  # what the app asks similar albums and artists by
SPEC = os.path.join(os.path.dirname(__file__), "openapi.json")


def portal_ranges():
    from . import portal as portal_module

    return portal_module.RANGES


def capabilities(app, server=None):
    """What this Siansa Beats can answer and how far it is (for ``server``'s songs): the app decides from it what to
    offer (a DJ mix needs beat grids; the genres need the style model)."""
    server = server or app.servers.default_id
    # The library's numbers, kept (0.58.1, a debug report of 18 Nov: this answer took 3 to 6.5 s, 83 times in
    # nine hours, counting 47,000 songs several times over while songs were analysed): worked out again at most every
    # 30 s or when the database changed, never holding the answer up more than half a second. What's set up (the AI,
    # the text model, the mixes' settings) is read as it is.
    def numbers(only):
        return {"counts": app.store.counts(only), "styles": app.styles_status(server),
                "measured": app.store.measure_counts(loudness.VERSION, only), "sound": app.store.sound_counts(only),
                "genres": len(app.genre_list(server)), "traits": app.traits.count(), "listens": app.listens.count()}

    kept = app.kept("capabilities", server, numbers, 30, lambda: app.store.writes).get()
    counts, styles, measured, sound = kept["counts"], kept["styles"], kept["measured"], kept["sound"]
    shown = app.servers.get(server) or {}
    answered = (list(SOUND_ANSWERS) if sound["sound"] else []) + (list(WORD_ANSWERS) if sound["words"] and app.words.available else [])
    return {
        "service": "siansa-beats",
        "version": __version__,
        "api": API,
        "apis": [API],
        "music_server": {"kind": shown.get("kind") or "navidrome", "set_up": bool(shown), "id": shown.get("id"),
                         "name": shown.get("name")},
        # Every music server here: the app names the one it plays from (?server=<id>) so the ids are that server's.
        "servers": [{k: s[k] for k in ("id", "kind", "name", "url", "user", "default", "songs")}
                    for s in app.server_list()],
        "songs": {"known": counts.get("songs", 0), "analysed": counts.get("done", 0), "failed": counts.get("failed", 0),
                  "waiting": sum(counts.get(s, 0) for s in ("queued", "downloading", "decoding", "ready", "analysing"))},
        "features": {
            "beat_grids": {"available": True, "songs": counts.get("done", 0), "model": app.config.model},
            "loudness": {"available": True, "songs": measured.get("whole", measured["measured"]), "waiting": measured["waiting"],
                         "version": loudness.VERSION},
            "keys": {"available": True, "songs": measured.get("whole", measured["measured"])},
            "genres": {"available": bool(styles.get("available")), "styles": kept["genres"],
                       "per_song": True},  # /api/v1/songs/genres (0.32)
            "genre_about": {"available": True, "source": "Wikipedia"},
            "bad_blends": {"available": True},
            # Similar albums and artists: from the songs' sound here (0.25).
            "similar": {"available": bool(sound["sound"]), "source": "beats"},
            # What songs sound like (0.25). "paths" (0.44): where each answer is asked for now, by the name an app from
            # before 0.44 knows it by ("answers", asked under "prefix"); an app that reads "paths" asks there.
            "sound": {"available": bool(sound["sound"]), "songs": sound["sound"], "of": sound["songs"],
                      "answers": answered, "prefix": AUDIOMUSE,
                      "paths": {old: SOUND + new for new, old in SOUND_PATHS.items() if old in answered}},
            # Essentia's trained traits of each song (0.51): voice, whose voice, moods, danceable, MIREX moods, each 0
            # to 1, in the sound's answers as "traits", with "valence" beside "arousal". How many songs each holds for.
            # AudioMuse-AI's feelings stay in "other_features", as before.
            "traits": {"available": app.traits.available, "names": list(traits_module.TRAITS), **kept["traits"]},
            # The search by words (0.26): the songs that have the vector it needs, and whether the text model is here.
            "words": {"available": bool(sound["words"]) and app.words.available, "songs": sound["words"],
                      "steering": app.words.steers},
            "servers": {"available": True, "kinds": ["navidrome", "emby", "jellyfin"]},
            # The listening history (0.29): listens taken from the app, and sent on to Last.fm for who connected it.
            # Mixes made from each listener's own listening (0.53): /api/v1/mixes. Made from the songs' sound, so
            # there are none before any is known; with no listens yet they come from the library.
            # 0.54: named by an AI when one is set up on the page ("named" on each mix), and made ahead.
            "mixes": {"available": bool(sound["sound"]), "listeners": len(app.mixes.listeners()), "ai_names": app.ai.ready,
                      "ahead": True, "keep_days": app.mixes.keep_days(), "about": True, "settings": True,
                      "covers": True,  # 0.85: each mix says its "cover", a picture drawn here  # 0.55: about, key, /mixes/kept
                      # A mix for a sound in words, picked for the listener and the moment (1.8): POST /api/v1/mixes/pick.
                      # It needs the search by words: the songs' vectors for it and the text model.
                      "pick": bool(sound["sound"]) and bool(sound["words"]) and app.words.available,
                      # Today's mix (1.8): the same call without a "query". It needs the songs' sound alone.
                      "today": bool(sound["sound"])},
            # The Portal (1.3): a stretch of a listener's listening as sides, where it's heading, then and now, forgotten
            # favourites, the times of the week, the charts and a map (GET /api/v1/portal). Made from the songs' sound.
            "portal": {"available": bool(sound["sound"]), "ranges": list(portal_ranges())},
            # On this day (1.5): a year ago today, this month last year, last month and last year as lists to play, each
            # with a cover (GET /api/v1/on-this-day). Made from the listens alone.
            "on_this_day": {"available": True, "covers": True},
            # Plans for the app's own playlists (0.57): its vibes, Today's mix, Flow's words and the mood radios, by the
            # AI set up here (POST /api/v1/plan). While it's available the app uses no AI of its own.
            "plans": {"available": app.ai.ready},
            # Discover worked out here once a night from the listener's own listening (0.91, GET /api/v1/discover).
            "discover": {"available": True, "source": "deezer", "previews": True, "hide": True},
            # The apps' backups kept here, locked on the device with the listener's backup password (0.102).
            "backups": {"available": True, "keep": backups_module.KEEP, "most": backups_module.MOST, "form": backups_module.MAGIC[-1]},
            # How each end meets each start, by the ends' fingerprints (0.78, POST /api/v1/meet).
            "meet": {"available": bool(getattr(app, "fingerprinter", None) and app.fingerprinter.available)},
            # The AI's pick among DJ blends that fit about as well (0.76, POST /api/v1/blend-pick).
            "blend_picks": {"available": app.ai.ready},
            "scrobbling": {"available": True, "listens": kept["listens"], "most_at_once": listens_module.MOST_AT_ONCE,
                           "totals": True,  # /api/v1/listens/totals (0.33)
                           "since": True,  # /api/v1/listens/since (1.4.6): the app keeps a copy of a listener's listens
                           "skips": True},  # POST /api/v1/skips (0.64): songs left before they counted, for the mixes
        },
        "limits": {"profile_ids": MAX_IDS, "genre_songs": None, "genre_ids": MAX_IDS},
    }


def profiles(app, ids, server=None):
    """``{"schema_version", "profiles", "pending"}`` in the layout the app reads from the plugin: each song's loudness
    and fades (``ref_lufs``, ``start_ramp``, ``end_ramp``, ``duration_ms``), key and scale, and the beat grid at each
    end (``intro_*``, ``outro_*``, ``beats_until_ms``, ``mix_track``, ``drops_ms``, ``breakdowns_ms``) with
    ``beat_grid`` "siansa_beats". A song with only one of them has it alone; one with neither is ``pending``. The ids
    are the caller's (any server's): each profile's ``track_id`` is the id it was asked by."""
    here = app.store.resolve(ids, server)
    measures = app.store.measures(here.values())
    grids = app.store.ends(here.values(), app.config.model)
    typical = app.store.end_sound_mean()  # 0.74: the library's typical end, what each end's sound is told from
    from . import vocals as vocals_module

    sung = app.store.vocals(here.values())
    from . import gridfix
    fixes = app.store.grid_fixes(here.values())  # 0.80: grids moved or given up on by the app's grid check
    out, pending = [], []
    for song_id in ids:
        sound, grid = measures.get(here.get(song_id)), grids.get(here.get(song_id))
        if sound is None and grid is None:
            pending.append(song_id)
            continue
        profile = {"track_id": song_id}
        if sound is not None:
            profile.update({k: sound[k] for k in ("ref_lufs", "start_ramp", "end_ramp", "duration_ms")})
            profile["start_ramp"] = profile["start_ramp"] or ""
            profile["end_ramp"] = profile["end_ramp"] or ""
            profile["duration_ms"] = profile["duration_ms"] or 0
            if sound.get("key"):
                profile.update(key=sound["key"], scale=sound.get("scale"))
            # 0.74: the key and sound of each end (beats.edges), for ordering a DJ mix; left out while not known.
            profile.update({f: sound[f] for f in store_module.END_FIELDS if sound.get(f) is not None})
            # Each end's sound against the library's typical end, so what sets it apart is what's compared: most
            # songs share a falling spectrum, which alone makes any two ends look alike.
            for f in ("intro_sound", "outro_sound"):
                if f in profile and typical and len(typical) == len(profile[f]):
                    profile[f] = [round(v - t, 1) for v, t in zip(profile[f], typical)]
        else:
            profile.update(ref_lufs=None, start_ramp="", end_ramp="", duration_ms=0)
        if grid is not None:
            profile.update({k: v for k, v in grid.items() if v is not None})
            profile["beat_grid"] = "siansa_beats"
            gridfix.apply(profile, fixes.get(here.get(song_id)))
        # Where the vocals are at each end (0.60, beats.vocals): "vocals" is "separated" (with the fields) or "none"
        # (instrumental, by the voice model); missing while not known.
        voice = vocals_module.fields(sung.get(here.get(song_id)))
        if voice is not None:
            profile.update({k: v for k, v in voice.items() if v is not None})
        out.append(profile)
    return {"schema_version": SCHEMA_VERSION, "profiles": out, "pending": pending}


def get(handler, path, query, server=None):
    """Answers a GET of ``/api/v1/…`` about ``server`` (the default without one); False when it isn't one of its
    paths."""
    app = handler.app

    def arg(name, default=""):
        return (query.get(name) or [default])[0].strip()

    if path == "/api/v1/capabilities":
        return handler._json(capabilities(app, server)) or True
    if path == "/api/v1/openapi.json":
        with open(SPEC, "rb") as f:
            return handler._send(HTTPStatus.OK, f.read(), "application/json") or True
    if path == "/api/v1/profiles":
        ids = [i for i in dict.fromkeys(p.strip() for p in arg("ids").split(",")) if i]
        if len(ids) > MAX_IDS:
            return handler._error(HTTPStatus.BAD_REQUEST, f"at most {MAX_IDS} ids at a time") or True
        return handler._json(profiles(app, ids, server)) or True
    if path.startswith(SOUND + "/") and path[len(SOUND):] in SOUND_PATHS:
        return sound_get(handler, SOUND_PATHS[path[len(SOUND):]], arg, server)
    if path.startswith(AUDIOMUSE + "/"):  # as apps from before 0.44 ask
        return sound_get(handler, path[len(AUDIOMUSE):], arg, server)
    if path in ("/api/v1/similar/albums", "/api/v1/similar/artists"):
        by_name = path.endswith("artists")  # an album is asked by a song of it only
        asked = {k: arg(k) for k in SIMILAR_ASKED if (by_name or k != "artist") and arg(k)}
        if not asked.get("track_id") and not asked.get("artist"):
            return handler._error(HTTPStatus.BAD_REQUEST, "track_id needed (or artist, for artists)") or True
        kind = path.rsplit("/", 1)[1]
        own = similar_here(app, kind, asked, server)
        if own is not None:
            return handler._json(own) or True
        # The sound of that song (or artist) isn't known here yet: nothing similar to give, said as such.
        return handler._json({"schema_version": SCHEMA_VERSION, "similar": [], "source": "beats",
                              "note": "its sound isn't known here yet"}) or True
    if path == "/api/v1/mixes/kept":  # the mixes given out lately, kept for days (0.55): ?user=&key=
        named = server or app.servers.default_id
        # The asking server's own mixes (0.91.3): each server's are kept apart, so its list has none of another library's.
        found = app.mixes.kept(arg("user") or app.default_listener(), arg("key") or None, app.only(named))
        ids = app.store.item_ids([s for m in found for s in m["songs"]], named)
        mixes = [{**m, "songs": [ids[s] for s in m["songs"] if s in ids]} for m in found]
        if arg("key") and not mixes:
            return handler._error(HTTPStatus.NOT_FOUND, "No such mix kept: it may be older than the days mixes are kept for") or True
        return handler._json({"schema_version": SCHEMA_VERSION, "keep_days": app.mixes.keep_days(), "mixes": mixes}) or True
    if path == "/api/v1/backups":  # a listener's backups of the apps (0.102): ?user=
        found = app.backups.list(app.listens.who(arg("user") or app.default_listener()))
        return handler._json({"schema_version": SCHEMA_VERSION, "backups": found, "keep": backups_module.KEEP,
                              "most": backups_module.MOST}) or True
    if path == "/api/v1/backups/file":  # one of them, as it was sent: ?user=&id=
        found = app.backups.path(app.listens.who(arg("user") or app.default_listener()), arg("id"))
        try:
            with open(found, "rb") as f:
                body = f.read()
        except (OSError, TypeError):
            return handler._error(HTTPStatus.NOT_FOUND, "No such backup") or True
        return handler._send(HTTPStatus.OK, body, "application/octet-stream", {"Cache-Control": "no-store"}) or True
    if path == "/api/v1/mixes/settings":  # what goes into a listener's mixes (0.56): ?user=
        return handler._json({"schema_version": SCHEMA_VERSION, **app.mix_settings_of(arg("user"))}) or True
    if path == "/api/v1/discover":  # a listener's Discover, worked out once a night (0.91): ?user=&tz=
        return handler._json({"schema_version": SCHEMA_VERSION, **app.discover.answer(arg("user") or app.default_listener(),
                                                                                        arg("tz") or app._listening_zone)}) or True
    if path == "/api/v1/discover/preview":  # thirty seconds from Deezer, asked when played: ?artist=<Deezer id> or ?album=
        kind = "artist" if arg("artist") else "album"
        item = arg(kind)
        if not item.isdigit():
            return handler._error(HTTPStatus.BAD_REQUEST, "artist or album needed: Deezer's id") or True
        try:
            found = app.discover.deezer.preview(kind, int(item))
        except Exception as e:  # noqa: BLE001 - Deezer couldn't be reached
            return handler._error(HTTPStatus.BAD_GATEWAY, f"Deezer: {e}") or True
        if not found:
            return handler._error(HTTPStatus.NOT_FOUND, "Deezer has no preview of it") or True
        return handler._json({"schema_version": SCHEMA_VERSION, **found}) or True
    if path == "/api/v1/portal":  # a stretch of a listener's listening as things to play (1.3): ?user=&tz=&range=&at=&size=
        from . import portal as portal_module

        try:
            at, size = (int(arg(n)) if arg(n) else None for n in ("at", "size"))
        except ValueError:
            return handler._error(HTTPStatus.BAD_REQUEST, "at (seconds since 1970) and size are numbers") or True
        if at is not None and not 0 <= at <= 4102444800:  # 1970 to 2100: what a clock can read
            return handler._error(HTTPStatus.BAD_REQUEST, "at: seconds since 1970, up to the year 2100") or True
        if arg("range") and arg("range") not in portal_module.RANGES:
            return handler._error(HTTPStatus.BAD_REQUEST, "range: " + ", ".join(portal_module.RANGES)) or True
        made = app.portal_for(arg("user"), arg("tz") or None, at, server, arg("range") or None, size)
        # Each song by the id of the server the app plays from; a song that server hasn't is left out.
        named = server or app.servers.default_id
        every = app.portal._mixes_of(made)
        ids = app.store.item_ids([s["id"] for m in every for s in m["songs"]] + [p["id"] for p in made["map"]["points"]], named)
        for m in every:
            m["songs"] = [{**s, "id": ids[s["id"]]} for s in m["songs"] if s["id"] in ids]
            m["own"] = sum(1 for s in m["songs"] if s["own"])
        made["map"] = dict(made["map"], points=[{**p, "id": ids[p["id"]]} for p in made["map"]["points"] if p["id"] in ids])
        made.pop("listeners")
        return handler._json({"schema_version": SCHEMA_VERSION, **made}) or True
    if path == "/api/v1/on-this-day":  # what a listener played a year ago, and lately, as lists to play (1.5): ?user=&tz=&day=
        import datetime

        try:
            day = datetime.date.fromisoformat(arg("day")) if arg("day") else None
        except ValueError:
            day = datetime.date.min
        if day is not None and not listens_module.FIRST_YEAR < day.year <= 2100:
            return handler._error(HTTPStatus.BAD_REQUEST, "day: the date looked back from, as 2026-12-23") or True
        made = app.on_this_day_for(arg("user"), arg("tz") or None, day, server)
        # Each song by the id of the server the app plays from: every one is there, as only that server's are listed.
        ids = app.store.item_ids([s["id"] for m in made["lists"] for s in m["songs"]], server or app.servers.default_id)
        for m in made["lists"]:
            m["songs"] = [{**s, "id": ids[s["id"]]} for s in m["songs"] if s["id"] in ids]
            m["people"] = [{**p, "song": ids[p["song"]]} for p in m["people"] if p["song"] in ids]
            m["own"] = len(m["songs"])
        return handler._json({"schema_version": SCHEMA_VERSION, **made}) or True
    if path == "/api/v1/mixes":  # mixes made for a listener from their own listening (0.53)
        from . import mixes as mixes_module

        def number(name, kind=float):
            return kind(arg(name)) if arg(name) not in (None, "") else None
        try:
            at, size, lat, lon = number("at", int), number("size", int), number("lat"), number("lon")
        except ValueError:
            return handler._error(HTTPStatus.BAD_REQUEST, "at (seconds since 1970), size, lat and lon are numbers") or True
        if (lat is None) != (lon is None) or (lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180)):
            return handler._error(HTTPStatus.BAD_REQUEST, "lat (-90 to 90) and lon (-180 to 180) go together") or True
        part, days = arg("part") or None, arg("days") or None
        if (part and part not in mixes_module.SUITS) or (days and days not in mixes_module.DAYS):
            return handler._error(HTTPStatus.BAD_REQUEST, "part: " + ", ".join(mixes_module.SUITS) + "; days: weekdays or weekend") or True
        # What it's like outside, as the app read it (0.61; only when its weather is on): for the names of the mixes of now.
        weather = arg("weather") or None
        if weather and weather not in mixes_module.WEATHER:
            return handler._error(HTTPStatus.BAD_REQUEST, "weather: " + ", ".join(mixes_module.WEATHER)) or True
        # What the listener is doing and the light they're in, as the app reads them (1.7; each only when its switch is
        # on): the mixes of now lean livelier or calmer by them. Never where they are.
        movement, room = arg("movement") or None, arg("room") or None
        if (movement and movement not in mixes_module.MOVING) or (room and room not in mixes_module.ROOM):
            return handler._error(HTTPStatus.BAD_REQUEST, "movement: " + ", ".join(mixes_module.MOVING) + "; room: " + ", ".join(mixes_module.ROOM)) or True
        if not part and not days and at is None:  # asked for now: this listener's are made ahead the same way (0.54)
            app.mixes.remember(arg("user") or app.default_listener(), arg("tz") or None, lat, lon,
                               app.only(server or app.servers.default_id), size or mixes_module.SIZE, weather)
        made = app.mixes_for(arg("user"), arg("tz") or None, at, server, lat, lon, part, days, size, weather, movement, room)
        # Each song by the id of the server the app plays from; a song that server hasn't is left out.
        named = server or app.servers.default_id
        ids = app.store.item_ids([s["id"] for shelf in made["shelves"] for m in shelf["mixes"] for s in m["songs"]], named)
        for shelf in made["shelves"]:
            for m in shelf["mixes"]:
                m["songs"] = [{**s, "id": ids[s["id"]]} for s in m["songs"] if s["id"] in ids]
                m["own"] = sum(1 for s in m["songs"] if s["own"])
        made.pop("listeners"), made.pop("parts")
        return handler._json({"schema_version": SCHEMA_VERSION, **made}) or True
    if path == "/api/v1/listens/top":  # the most listened songs, artists or albums of a listener in a stretch of time
        kind = arg("kind", "songs")
        if kind not in ("songs", "artists", "albums"):
            return handler._error(HTTPStatus.BAD_REQUEST, "kind is songs, artists or albums") or True
        try:
            start, end = int(arg("from", "0") or 0), int(arg("to", str(2 ** 62)) or 2 ** 62)
            limit = int(arg("limit", "50") or 50)
        except ValueError:
            return handler._error(HTTPStatus.BAD_REQUEST, "from, to (seconds since 1970) and limit are numbers") or True
        user = arg("user")
        return handler._json({"user": user, "kind": kind, "from": start, "to": end, "listens": app.listens.count(app.listens.who(user)),
                              "top": app.listens.top(user, kind, start, end, limit, server or app.servers.default_id)}) or True
    if path == "/api/v1/listens/totals":  # a stretch of a listener's history in numbers (0.33): the app's reports
        try:
            start, end = int(arg("from", "0") or 0), int(arg("to", str(2 ** 62)) or 2 ** 62)
        except ValueError:
            return handler._error(HTTPStatus.BAD_REQUEST, "from and to are numbers: seconds since 1970") or True
        user = arg("user")
        return handler._json({"user": user, "from": start, "to": end, **app.listens.totals(user, start, end, arg("tz"))}) or True
    if path == "/api/v1/listens/since":  # a listener's listens one by one (1.4.6): the copy the app keeps
        try:
            after, limit = max(0, int(arg("after", "0") or 0)), int(arg("limit", "1000") or 1000)
        except ValueError:
            return handler._error(HTTPStatus.BAD_REQUEST, "after (the number of the last listen you have) and limit are numbers") or True
        user = arg("user")
        return handler._json({"schema_version": SCHEMA_VERSION, "user": user,
                              **app.listens.since(user, after, limit, server or app.servers.default_id)}) or True
    if path == "/api/v1/genres":
        return handler._json({"styles": app.styles_status(server), "genres": app.genre_list(server),
                              "rules": app.genre_rules()}) or True
    if path == "/api/v1/songs/genres":  # each song's own genres (0.32): what a mix of them has to offer
        ids = [i for i in (arg("ids") or "").split(",") if i]
        if not ids:
            return handler._error(HTTPStatus.BAD_REQUEST, "ids needed: the songs, separated by commas") or True
        if len(ids) > MAX_IDS:
            return handler._error(HTTPStatus.BAD_REQUEST, f"at most {MAX_IDS} songs at a time") or True
        return handler._json({"schema_version": SCHEMA_VERSION, "minimum": genres_module.HEARD_MIN,
                              "songs": app.genres_of(ids, server)}) or True
    if path == "/api/v1/songs/styles/again":  # hear a few songs' styles again, both ways (0.37.1): a check by eye
        ids = [i for i in (arg("ids") or "").split(",") if i]
        if not ids or len(ids) > 10:
            return handler._error(HTTPStatus.BAD_REQUEST, "ids needed: up to 10 songs, separated by commas") or True
        here = app.store.resolve(ids, server)
        out = {}
        for asked in ids:
            song_id = here.get(asked)
            if song_id is None:
                out[asked] = {"error": "not a song here"}
                continue
            try:
                out[asked] = app.worker.style_both_ways(song_id)
            except Exception as e:
                out[asked] = {"error": str(e)[:200] or e.__class__.__name__}
        checked = getattr(app.worker.style, "checked", None)
        return handler._json({"schema_version": SCHEMA_VERSION, "device": getattr(app.worker.style, "device", None),
                              "checked": checked, "songs": out}) or True
    if path == "/api/v1/songs/families":  # CLAP's view of up to 20 songs' genre families, and the styles it would leave (0.38)
        ids = [i for i in (arg("ids") or "").split(",") if i]
        if not ids or len(ids) > 20:
            return handler._error(HTTPStatus.BAD_REQUEST, "ids needed: up to 20 songs, separated by commas") or True
        try:
            return handler._json({"schema_version": SCHEMA_VERSION, "songs": app.families_of(ids, server)}) or True
        except Exception as e:
            return handler._error(HTTPStatus.SERVICE_UNAVAILABLE, str(e)[:200] or e.__class__.__name__) or True
    if path in ("/api/v1/genre", "/api/v1/genre/about"):
        name = arg("name")
        if not name:
            return handler._error(HTTPStatus.BAD_REQUEST, "name needed: the genre, as a tag (Trance)") or True
        if path.endswith("/about"):
            return handler._json(app.genre_about(name)) or True
        try:
            limit = max(1, int(arg("limit"))) if arg("limit") else None  # none: every song of the genre
        except ValueError:
            return handler._error(HTTPStatus.BAD_REQUEST, "limit is a number") or True
        return handler._json(app.genre_songs(name, limit, server)) or True
    return False


def post(handler, path, body, server=None):
    """Answers a POST of ``/api/v1/…``; False when it isn't one of its paths."""
    if path.startswith(SOUND + "/") and path[len(SOUND):] in SOUND_PATHS:
        return sound_post(handler, SOUND_PATHS[path[len(SOUND):]], body, server)
    if path.startswith(AUDIOMUSE + "/"):  # as apps from before 0.44 ask
        return sound_post(handler, path[len(AUDIOMUSE):], body, server)
    if path == "/api/v1/listens":  # finished listens, from the app ("Scrobble to Siansa Beats")
        rows = body.get("listens")
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            return handler._error(HTTPStatus.BAD_REQUEST, 'listens needed: [{"id", "at", "artist", "title", "album", "duration"}]') or True
        if len(rows) > listens_module.MOST_AT_ONCE:
            return handler._error(HTTPStatus.BAD_REQUEST, f"at most {listens_module.MOST_AT_ONCE} listens at a time") or True
        answer = handler.app.listens.add(body.get("user"), rows, "siansa", server or handler.app.servers.default_id)
        return handler._json(answer) or True
    if path == "/api/v1/skips":  # songs left before they counted as a listen, from the app (0.64): the mixes go by them
        rows = body.get("skips")
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            return handler._error(HTTPStatus.BAD_REQUEST, 'skips needed: [{"id", "at", "heard"}]') or True
        if len(rows) > listens_module.MOST_AT_ONCE:
            return handler._error(HTTPStatus.BAD_REQUEST, f"at most {listens_module.MOST_AT_ONCE} skips at a time") or True
        return handler._json(handler.app.listens.add_skips(body.get("user"), rows, server or handler.app.servers.default_id)) or True
    if path == "/api/v1/mixes/settings":  # {"user", "settings": {name: value}}: only the ones named change (0.56)
        try:
            return handler._json({"schema_version": SCHEMA_VERSION, **handler.app.set_mix_settings(body.get("user"), body.get("settings"))}) or True
        except ValueError as e:
            return handler._error(HTTPStatus.BAD_REQUEST, str(e)) or True
    if path == "/api/v1/discover/hide":  # {"user", "name"}: an artist that isn't for them, never suggested again (0.91)
        name = str(body.get("name") or "").strip()
        if not name:
            return handler._error(HTTPStatus.BAD_REQUEST, "name needed") or True
        handler.app.discover.hide(body.get("user") or handler.app.default_listener(), name)
        return handler._json({"schema_version": SCHEMA_VERSION, "hidden": name}) or True
    if path == "/api/v1/mixes/pick":  # a mix for a sound in words, picked for the listener and the moment (1.8)
        return mix_pick(handler, body, server)
    if path == "/api/v1/mixes/again":  # {"user", "tz"}: their mixes made again now, picked anew (0.60.4)
        return handler._json({"schema_version": SCHEMA_VERSION, **handler.app.mixes_again(body.get("user"), body.get("tz"))}) or True
    if path == "/api/v1/loves":  # a heart from the app: on to Last.fm for a listener who sends listens on
        if not str(body.get("artist") or "").strip() or not str(body.get("title") or "").strip():
            return handler._error(HTTPStatus.BAD_REQUEST, "artist and title needed") or True
        here = _here(handler.app, str(body["id"]), server) if body.get("id") else None
        sent = handler.app.listens.love(body.get("user"), body.get("artist"), body.get("title"),
                                        body.get("loved", True) is not False, here)
        return handler._json({"passed_on": sent}) or True
    if path == "/api/v1/listens/now":  # what's playing now
        here = _here(handler.app, str(body["id"]), server) if body.get("id") else None
        if not handler.app.listens.set_playing(body.get("user"), body, here):
            return handler._error(HTTPStatus.BAD_REQUEST, "artist and title needed") or True
        return handler._json({"playing": True}) or True
    if path == "/api/v1/plan":  # {"brief"}: a plan for one of the app's playlists, by the AI set up here (0.57)
        brief = body.get("brief")
        if not isinstance(brief, str) or not brief.strip():
            return handler._error(HTTPStatus.BAD_REQUEST, 'brief needed: what the playlist is for, as text') or True
        if not handler.app.ai.ready:
            return handler._error(HTTPStatus.SERVICE_UNAVAILABLE, "No AI service is set up on Siansa Beats") or True
        handler.app.ready_search()  # its search is what the app asks next
        try:
            return handler._json({"schema_version": SCHEMA_VERSION, **handler.app.ai.plan(brief)}) or True
        except AiError as e:
            return handler._error(HTTPStatus.BAD_GATEWAY, str(e)) or True
    if path == "/api/v1/meet":  # {"from": [ids], "to": [ids]}: how each end meets each start, by fingerprint (0.78)
        answer, problem = meet(handler.app, body, server)
        if problem:
            return handler._error(HTTPStatus.BAD_REQUEST, problem) or True
        return handler._json(answer) or True
    if path == "/api/v1/blend-pick":  # {"options", "facts"}: the AI's pick among blends that fit about as well (0.76)
        options = body.get("options")
        if not isinstance(options, list) or not 2 <= len(options) <= 8 or \
                not all(isinstance(o, dict) and isinstance(o.get("id"), int) for o in options):
            return handler._error(HTTPStatus.BAD_REQUEST, "options needed: 2 to 8, each with an integer id") or True
        facts = body.get("facts") if isinstance(body.get("facts"), dict) else {}
        if not handler.app.ai.ready:
            return handler._error(HTTPStatus.SERVICE_UNAVAILABLE, "No AI service is set up on Siansa Beats") or True
        try:
            picked = handler.app.ai.pick_blend(options, facts)
        except AiError as e:
            return handler._error(HTTPStatus.BAD_GATEWAY, str(e)) or True
        return handler._json({"schema_version": SCHEMA_VERSION, "pick": picked}) or True
    if path == "/api/v1/grid-reports":  # the app's grid check: song ends heard off their grid in a blend (0.80)
        from . import gridfix
        answer, problem = gridfix.add_reports(handler.app, body, server)
        if problem:
            return handler._error(HTTPStatus.BAD_REQUEST, problem) or True
        return handler._json({"schema_version": SCHEMA_VERSION, **answer}) or True
    if path == "/api/v1/bad-blends":
        answer, problem = add_bad_blend(handler.app, body, server)
        if problem:
            return handler._error(HTTPStatus.BAD_REQUEST, problem) or True
        return handler._json(answer) or True
    return False


# ---- what songs sound like (0.25) ----

# Siansa Beats' own paths for what songs sound like (0.44), under SOUND. Each takes the same
# parameters and gives the same answer as the older path beside it, which apps from before 0.44 still ask under
# AUDIOMUSE (kept until no released app asks there).
SOUND = "/api/v1/sound"
SOUND_PATHS = {
    "/similar": "/api/similar_tracks",                 # songs that sound like a song, or like a mood
    "/path": "/api/find_path",                         # a path of songs from one song to another
    "/blend": "/api/alchemy",                          # songs near some songs, away from others
    "/moods": "/api/mood_centroids",                   # the mood centres
    "/yours": "/api/sonic_fingerprint/generate",       # songs near what this listener plays most
    "/songs": "/api/sync",                             # songs' tempo, key, moods, genres and energy
    "/search": "/api/clap/search",                     # songs that sound like a description in words
    "/concepts": "/api/clap/concepts",                 # what a search can be steered by
}
AUDIOMUSE = "/api/v1/audiomuse"
SOUND_ANSWERS = ("/api/similar_tracks", "/api/mood_centroids", "/api/find_path", "/api/alchemy",
                 "/api/sonic_fingerprint/generate", "/api/sync")
# The search by words (0.26), answered when the text model is in the image and songs have the vector it needs.
WORD_ANSWERS = ("/api/clap/search", "/api/clap/concepts")


def _of_server(app, songs, server):
    """An answer's songs (``item_id``: this service's ids) with ``server``'s own ids, without songs it doesn't have."""
    server = server or app.servers.default_id
    ids = app.store.item_ids([s["item_id"] for s in songs], server)
    return [{**s, "item_id": ids[s["item_id"]]} for s in songs if s["item_id"] in ids]


def _here(app, song_id, server):
    return app.store.resolve([song_id], server).get(song_id)


def similar_here(app, kind, asked, server):
    """Similar albums or artists from the songs' sound here; None when the sound of the song (or artist) asked about
    isn't known here."""
    from .sound import Unknown

    song_id = _here(app, asked["track_id"], server) if asked.get("track_id") else None
    try:
        if kind == "albums":
            name, artist, found = app.sound.similar_albums(song_id, app.only(server or app.servers.default_id))
            extra = {"name": name, "artist": artist, "track_id": asked.get("track_id")}
        else:
            name, found = app.sound.similar_artists(song_id, asked.get("artist"), app.only(server or app.servers.default_id))
            extra = {"name": name, "artist_asked": name}
    except Unknown:
        return None
    try:
        limit = max(1, min(50, int(asked.get("limit") or 20)))
    except ValueError:
        limit = 20
    ids = app.store.item_ids([c["track_id"] for c in found], server or app.servers.default_id)
    similar = [{**c, "track_id": ids[c["track_id"]]} for c in found if c["track_id"] in ids][:limit]
    return {"schema_version": SCHEMA_VERSION, "similar": similar, "source": "beats", **extra}


def features(app, ids, server):
    """The analysis of the songs ``ids`` as AudioMuse-AI's ``/api/sync`` gives it, without the vectors.

    ``tempo`` is always Beat This!'s (AudioMuse-AI's is never used, and isn't kept), null for a
    song not analysed here yet. ``key`` and ``scale`` are this service's own measure where there is one, AudioMuse-AI's
    otherwise; moods, genres and energy are AudioMuse-AI's, or made here as AudioMuse-AI makes them
    (``energy_source`` says which, for the energy)."""
    here = app.store.resolve(ids, server)
    rows = app.store.sound_rows(here.values())
    tempos = app.store.tempos(here.values(), app.config.model)
    measured = app.store.measures(here.values())
    arousal = app.arousal.of(here.values())
    traits = app.traits.of(here.values())
    valence = app.arousal.valence_of(here.values())
    # Energies taken over from an older AudioMuse-AI are on its old scale: given on today's (beats.drive.converted).
    from . import drive

    old = app.store.energy_old_scale()
    tracks = []
    for asked in ids:
        r = rows.get(here.get(asked))
        if r is None:
            continue
        own = measured.get(r["song_id"])
        keyed = r if own is None else own  # one measured here with no clear key has none, whatever was taken over
        tempo = tempos.get(r["song_id"])
        tracks.append({"id": asked, "title": r["title"], "artist": r["artist"], "album_artist": r["album_artist"],
                       "album": r["album"], "year": r["year"], "tempo": round(tempo, 2) if tempo else None,
                       "tempo_source": "beat_this" if tempo else None,
                       "key": keyed["key"], "scale": keyed["scale"],
                       "mood_vector": r["moods"],
                       # The energy is AudioMuse-AI's measure, a song's loudness on 0..1. energy_source says where it
                       # is from: "beats" (heard here), "converted" (taken over on AudioMuse-AI's old scale and put
                       # on today's, 0.35: the same scale as "beats"), or "audiomuse" (taken over as it is).
                       "energy": drive.converted(r["energy"]) if old and r["source"] != "beats" else r["energy"],
                       "energy_source": None if r["energy"] is None else
                       ("beats" if r["source"] == "beats" else "converted" if old else "audiomuse"),
                       # How energetic the song is to a listener (0.35, beats.drive): about 1 (calm) to 9. The one to
                       # order and match songs by; null on an image without the model.
                       "arousal": arousal.get(r["song_id"]),
                       # How positive it feels (0.51): the same model's other answer, about 1 (dark) to 9 (bright).
                       "valence": valence.get(r["song_id"]),
                       # Essentia's trained models (0.51, beats.traits), each 0 to 1: voice (0 instrumental, 1 sung),
                       # female (of the voice: 0 a man's, 1 a woman's; read it only where voice is high), acoustic,
                       # aggressive, electronic, happy, party, relaxed, sad, danceable, and MIREX's five moods
                       # (mirex_*, adding up to 1). Null on an image without the models, or a song with no sound yet.
                       "traits": traits.get(r["song_id"]),
                       "other_features": r["other"], "fp": r["fp"]})
    return {"tracks": tracks, "total_tracks": len(tracks), "has_more": False, "next_page": None,
            "provider_type": (app.servers.get(server or app.servers.default_id) or {}).get("kind")}


def sound_get(handler, path, arg, server):
    """AudioMuse-AI's GET ``path`` answered from the songs' sound here."""
    from .sound import Unknown

    app, only = handler.app, handler.app.only(server)

    def number(name, default):
        try:
            return int(arg(name) or default)
        except ValueError:
            return default

    try:
        if path == "/api/mood_centroids":
            return handler._json(app.sound.centre_list()) or True
        if path == "/api/clap/concepts":
            return handler._json(app.words.catalogue()) or True
        if path == "/api/similar_tracks":
            n = number("n", 50)
            if arg("mood") and arg("centroid_index"):
                return handler._json(_of_server(app, app.sound.mood(arg("mood"), number("centroid_index", 0), n, only),
                                                server)) or True
            song_id = _here(app, arg("item_id"), server)
            if not song_id:
                return handler._error(HTTPStatus.NOT_FOUND, "Siansa Beats doesn't know this song") or True
            same_mood = arg("mood_similarity").lower() == "true"
            return handler._json(_of_server(app, app.sound.similar(song_id, n, same_mood, only), server)) or True
        if path == "/api/find_path":
            ends = []
            for song, mood in (("start_song_id", "start_mood"), ("end_song_id", "end_mood")):
                if arg(song):
                    song_id = _here(app, arg(song), server)
                    if not song_id:
                        return handler._error(HTTPStatus.NOT_FOUND, "Siansa Beats doesn't know this song") or True
                    ends.append(song_id)
                elif arg(mood):
                    ends.append(app.sound.centre(arg(mood)))
                else:
                    return handler._error(HTTPStatus.BAD_REQUEST, f"{song} or {mood} needed") or True
            found = _of_server(app, app.sound.path(ends[0], ends[1], number("max_steps", 25), only), server)
            return handler._json({"path": found, "total_distance": None}) or True
        if path == "/api/sync":
            ids = [i for i in dict.fromkeys(p.strip() for p in arg("ids").split(",")) if i]
            if not ids or len(ids) > 500:
                return handler._error(HTTPStatus.BAD_REQUEST, "ids needed: 1 to 500 songs") or True
            return handler._json(features(app, ids, server)) or True
    except Unknown as e:
        return handler._error(HTTPStatus.NOT_FOUND, str(e)) or True
    return False


def mix_pick(handler, body, server):
    """``POST /api/v1/mixes/pick``: the songs nearest ``query`` (with ``steering``, as the search by words takes them),
    picked as a mix is for the listener and the moment (:meth:`beats.mixes.Mixes.pick`). ``exclude`` and the answer's
    songs are in the asking server's ids. Without a ``query`` it's Today's mix (:meth:`beats.mixes.Mixes.today`), which
    also says its ``title`` and what's in it (``about``)."""
    from . import mixes as mixes_module
    from .words import NotThere

    app = handler.app
    query = body.get("query")
    if query is not None and (not isinstance(query, str) or not query.strip()):
        return handler._error(HTTPStatus.BAD_REQUEST, "query is the sound in words; leave it out for Today's mix") or True
    if query is None and body.get("steering"):
        return handler._error(HTTPStatus.BAD_REQUEST, "steering goes with a query") or True

    def whole(name):
        value = body.get(name)
        if value is None or value == "":
            return None
        if isinstance(value, bool) or (isinstance(value, float) and value != int(value)):
            raise ValueError(name)
        return int(value)
    try:
        size, seed, at = whole("size"), whole("seed"), whole("at")
        if at is not None and not 0 <= at < 1 << 33:  # past the year 2200 a clock can't say it
            raise ValueError("at")
    except (TypeError, ValueError, OverflowError):
        return handler._error(HTTPStatus.BAD_REQUEST, "size, seed and at (seconds since 1970) are whole numbers") or True
    weather, movement, room = body.get("weather") or None, body.get("movement") or None, body.get("room") or None
    if not all(isinstance(said_of, str) for said_of in (weather, movement, room) if said_of):
        return handler._error(HTTPStatus.BAD_REQUEST, "weather, movement and room are words") or True
    if weather and weather not in mixes_module.WEATHER:
        return handler._error(HTTPStatus.BAD_REQUEST, "weather: " + ", ".join(mixes_module.WEATHER)) or True
    if (movement and movement not in mixes_module.MOVING) or (room and room not in mixes_module.ROOM):
        return handler._error(HTTPStatus.BAD_REQUEST, "movement: " + ", ".join(mixes_module.MOVING) + "; room: " + ", ".join(mixes_module.ROOM)) or True
    exclude = body.get("exclude") or []
    if not isinstance(exclude, list):
        return handler._error(HTTPStatus.BAD_REQUEST, "exclude is a list of song ids") or True
    left_out = list(app.store.resolve([str(i) for i in exclude], server).values())
    said = {}
    if query is None:
        made = app.mix_today(body.get("user"), body.get("tz") or None, at, server, size, weather, movement, room, left_out, seed)
        if not made["songs"]:
            return handler._error(HTTPStatus.SERVICE_UNAVAILABLE, made["why"]) or True
    else:
        if not app.sound.word_count():
            return handler._error(HTTPStatus.SERVICE_UNAVAILABLE,
                                  "No song has the vector the search by words needs yet: they're made as the "
                                  "songs are heard (Overview shows how far that is)") or True
        steering, warnings = app.words.terms(body.get("steering"))
        if body.get("steering") and not steering and warnings:
            return handler._error(HTTPStatus.BAD_REQUEST, warnings[0]) or True
        try:
            vector = app.words.steer(app.words.embed(query.strip()), steering)
        except NotThere as e:
            return handler._error(HTTPStatus.SERVICE_UNAVAILABLE, str(e)) or True
        said["query"] = query.strip()
        if steering:
            said["steering"] = steering
        if warnings:
            said["steering_warnings"] = warnings
        made = app.mix_pick(body.get("user"), vector, body.get("tz") or None, at, server, size, weather, movement, room, left_out, seed)
    # Each song by the id of the server the app plays from; a song that server hasn't is left out.
    ids = app.store.item_ids([s["id"] for s in made["songs"]], server or app.servers.default_id)
    made["songs"] = [{**s, "id": ids[s["id"]]} for s in made["songs"] if s["id"] in ids]
    made["own"] = sum(1 for s in made["songs"] if s["own"])
    return handler._json({"schema_version": SCHEMA_VERSION, **said, **made}) or True


def sound_post(handler, path, body, server):
    """AudioMuse-AI's POST ``path`` answered from the songs' sound here."""
    from .sound import Unknown
    from .subsonic import ServerError

    app, only = handler.app, handler.app.only(server)
    try:
        n = int(body.get("n") or 50)
    except (TypeError, ValueError):
        n = 50
    try:
        if path == "/api/clap/search":
            from .words import NotThere

            query = body.get("query")
            if not isinstance(query, str) or not query.strip():
                return handler._error(HTTPStatus.BAD_REQUEST, 'Missing "query" in request body') or True
            try:
                limit = max(1, int(body.get("limit") or 50))
            except (TypeError, ValueError):
                return handler._error(HTTPStatus.BAD_REQUEST, '"limit" must be a whole number') or True
            if not app.sound.word_count():
                return handler._error(HTTPStatus.SERVICE_UNAVAILABLE,
                                      "No song has the vector the search by words needs yet: they're made as the "
                                      "songs are heard (Overview shows how far that is)") or True
            steering, warnings = app.words.terms(body.get("steering"))
            if body.get("steering") and not steering and warnings:
                return handler._error(HTTPStatus.BAD_REQUEST, warnings[0]) or True
            try:
                vector = app.words.steer(app.words.embed(query.strip()), steering)
            except NotThere as e:
                return handler._error(HTTPStatus.SERVICE_UNAVAILABLE, str(e)) or True
            found = _of_server(app, app.sound.described(vector, limit, only), server)
            answer = {"query": query.strip(), "results": found, "count": len(found)}
            if steering:
                answer["steering"] = steering
            if warnings:
                answer["steering_warnings"] = warnings
            return handler._json(answer) or True
        if path == "/api/alchemy":
            items = [i for i in body.get("items") or [] if isinstance(i, dict) and i.get("id")
                     and (i.get("type") or "song") == "song"]
            asked = [str(i["id"]) for i in items]
            here = app.store.resolve(asked, server)
            add = [here[str(i["id"])] for i in items if str(i.get("op") or "ADD").upper() == "ADD" and str(i["id"]) in here]
            avoid = [here[str(i["id"])] for i in items if str(i.get("op") or "").upper() == "SUBTRACT" and str(i["id"]) in here]
            if not add:
                return handler._error(HTTPStatus.BAD_REQUEST, "items needed: songs to blend ({id, op: ADD})") or True
            return handler._json({"results": _of_server(app, app.sound.blend(add, avoid, n, only), server)}) or True
        if path == "/api/sonic_fingerprint/generate":
            # The most played songs: the ones the caller names, else the ones this server's user here has played most.
            asked = [str(i) for i in body.get("ids") or []]
            if not asked:
                name = server or app.servers.default_id
                try:
                    asked = app.servers.client(name).most_played(20)
                except ServerError as e:
                    return handler._error(HTTPStatus.BAD_GATEWAY, f"The most played songs couldn't be read: {e}") or True
            here = app.store.resolve(asked, server)
            played = [here[i] for i in asked if i in here]
            if not played:
                return handler._json([]) or True
            return handler._json(_of_server(app, app.sound.yours(played, n, only), server)) or True
    except Unknown as e:
        return handler._error(HTTPStatus.NOT_FOUND, str(e)) or True
    return False


def add_bad_blend(app, body, server=None):
    """Keeps a song change marked as bad in the app: ``({"id"}, None)``, or ``(None, why)`` when it isn't one. The two
    songs are kept by their ids here, whichever server the app plays them from."""
    from_id, to_id = str(body.get("from_id") or "").strip(), str(body.get("to_id") or "").strip()
    if not from_id or not to_id:
        return None, "from_id and to_id needed: the two songs"
    here = app.store.resolve([from_id, to_id], server)
    from_id, to_id = here.get(from_id, from_id), here.get(to_id, to_id)
    details = body.get("details") if isinstance(body.get("details"), dict) else {}
    technique = str(body.get("technique") or "")[:80]
    blend_id = app.store.add_bad_blend(from_id, to_id, technique, details)
    app.tell.blend(technique, details, lambda: [app.store.result(s, app.config.model) for s in (from_id, to_id)])
    names = {s: (app.store.song(s) or {}).get("title", s) for s in (from_id, to_id)}
    app.store.event(f"Bad blend marked in the app: {names[from_id]} into {names[to_id]}"
                    + (f" ({technique})" if technique else ""), "warn")
    return {"id": blend_id}, None


def spec():
    """The OpenAPI description, as a dict (for the tests)."""
    with open(SPEC) as f:
        return json.load(f)



MEET_MOST = 120  # songs on each side of one question: 14,400 pairs at most


def meet(app, body, server=None):
    """How the end of each song in ``from`` meets the start of each in ``to`` (0.78, :func:`beats.fingerprint.meet`):
    ``({"schema_version", "pairs": [{"from", "to", "score", "out_ms", "in_ms"}]}, None)``, or ``(None, why not)``.
    Only pairs both of whose ends have fingerprints; a song with itself is left out. ``out_ms`` is where the best
    window of the first song's end starts, ``in_ms`` where the second's does, both from the start of the song (from
    each song's map, :func:`beats.fingerprint.meet`)."""
    from . import fingerprint

    ids_from, ids_to = body.get("from"), body.get("to")
    if not isinstance(ids_from, list) or not isinstance(ids_to, list) or \
            not all(isinstance(i, str) for i in ids_from + ids_to):
        return None, "from and to: lists of song ids"
    if len(ids_from) > MEET_MOST or len(ids_to) > MEET_MOST:
        return None, f"at most {MEET_MOST} songs on each side"
    resolved = app.store.resolve(list(dict.fromkeys(ids_from + ids_to)), server)
    here = {i: resolved.get(i) for i in ids_from + ids_to}
    stored = app.store.maps({v for v in here.values() if v})
    maps = {k: fingerprint.unpack(v) for k, v in stored.items()}  # once a song, however many pairs it's in
    pairs = []
    for a in ids_from:
        song_a = maps.get(here[a])
        if not song_a:
            continue
        length = float((app.store.song(here[a]) or {}).get("duration") or 0) or \
            (stored[here[a]]["count"] - 1) * stored[here[a]]["hop"] + stored[here[a]]["window"]
        for b in ids_to:
            if b == a or here[b] == here[a] or not maps.get(here[b]):
                continue
            met = fingerprint.meet(song_a, maps[here[b]], length)
            if met:
                pairs.append({"from": a, "to": b, "score": met["score"],
                              "out_ms": round(met["out_s"] * 1000), "in_ms": round(met["in_s"] * 1000)})
    return {"schema_version": SCHEMA_VERSION, "pairs": pairs}, None
