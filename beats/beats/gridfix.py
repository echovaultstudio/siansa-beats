"""Grid fixes from the app's grid check (0.80).

During a DJ blend the app listens to each song's kicks and measures how far they land off the beat grid it was sent
(its ``GridCheck``). A grid more than :data:`OFF_MS` off over at least :data:`MIN_KICKS` kicks is reported here, for
the end of the song it blended at (``intro`` or ``outro``) and the song it blended with.

Each end of a song gets one fix, never more, so nothing loops:

1. Once it's been reported off in blends with :data:`PARTNERS` different songs (so it's this song's grid, not the
   other's), it's fixed: when the reports agree within :data:`AGREE_MS`, its grid is moved by their middle offset
   (``shifted``); when they don't, the song is analysed again (``redone``).
2. Reported off again after that, in blends with :data:`PARTNERS` different songs, it's ``untrusted``: its end is
   sent as not steady, so the app blends there without beat-matching. Nothing is tried again.

A report made against an older grid than the one now sent (the app keeps profiles for hours) is left out: it says
nothing about the fixed grid.
"""

import statistics

OFF_MS = 20  # the app's GridCheck.OFF_MS: kicks further than this from the grid are heard as out
MIN_KICKS = 8  # the app's GridCheck.MIN_KICKS
PARTNERS = 2  # blends with this many different songs before an end is fixed, or given up on
AGREE_MS = 10  # reports this close together are one offset: the grid is moved by it
SAME_GRID_MS = 5  # a report whose grid was further than this from the one now sent was made against an older one
ENDS = ("intro", "outro")
MOST = 50  # reports in one request
GRID_FIELDS = ("beat_ms", "bar_ms", "phrase_ms", "lock_ms")  # each end's times, moved with a shift


def add_reports(app, body, server=None):
    """Keeps the app's reports (``{"reports": [{"id", "partner", "end", "off_ms", "kicks", "beat_ms"}]}``) and fixes
    the ends that now call for it: ``({"kept", "fixed"}, None)``, each fixed song by the id it was reported by, or ``(None, why)`` when it isn't a list of reports."""
    reports = body.get("reports")
    if not isinstance(reports, list) or not reports:
        return None, "reports needed: a list of {id, partner, end, off_ms, kicks}"
    if len(reports) > MOST:
        return None, f"at most {MOST} reports at a time"
    store = app.store
    asked = [str(r.get(k) or "").strip() for r in reports if isinstance(r, dict) for k in ("id", "partner")]
    here = store.resolve([i for i in asked if i], server)
    kept, touched = 0, {}
    for r in reports:
        if not isinstance(r, dict):
            continue
        song, partner = str(r.get("id") or "").strip(), str(r.get("partner") or "").strip()
        end = str(r.get("end") or "")
        try:
            off, kicks = float(r.get("off_ms")), int(r.get("kicks"))
        except (TypeError, ValueError):
            continue
        if not song or not partner or end not in ENDS or kicks < MIN_KICKS or abs(off) <= OFF_MS:
            continue
        given, song, partner = song, here.get(song, song), here.get(partner, partner)
        used = r.get("beat_ms")
        now_at = current_beat(app, song, end)
        if isinstance(used, (int, float)) and now_at is not None and abs(float(used) - now_at) > SAME_GRID_MS:
            continue  # against a grid that has been fixed since
        store.add_grid_report(song, end, partner, off, kicks)
        kept += 1
        touched[song, end] = given
    fixed = [{**f, "id": touched[song, end]} for song, end in sorted(touched) if (f := decide(app, song, end))]
    return {"kept": kept, "fixed": fixed}, None


def current_beat(app, song_id, end):
    """The ``<end>_beat_ms`` the app is sent for ``song_id`` now, its shift taken in; None without one."""
    grid = app.store.ends([song_id], app.config.model).get(song_id)
    beat = (grid or {}).get(f"{end}_beat_ms")
    if beat is None:
        return None
    fix = app.store.grid_fixes([song_id]).get(song_id, {}).get(end)
    shifted = fix is not None and fix["state"] == "shifted"
    return beat + ((fix["shift_ms"] or 0.0) if shifted else 0.0)


def decide(app, song_id, end):
    """What ``song_id``'s ``end`` needs now, from its reports: ``{"id", "end", "state", "shift_ms"}`` when it was fixed
    or given up on just now, else None."""
    store = app.store
    fix = store.grid_fixes([song_id]).get(song_id, {}).get(end)
    if fix and fix["state"] == "untrusted":
        return None
    since = fix["at"] if fix else 0.0
    if fix and fix["state"] == "redone":
        # Only reports against the grid it was analysed again to: none until that analysis is in.
        analysed = store.analysed_at(song_id, app.config.model)
        if analysed is None or analysed <= fix["at"]:
            return None
        since = analysed
    latest = {}
    for r in store.grid_reports(song_id, end, since):
        latest[r["partner"]] = r["off_ms"]  # oldest first: each partner's latest
    if len(latest) < PARTNERS:
        return None
    name = (store.song(song_id) or {}).get("title", song_id)
    if fix:
        store.set_grid_fix(song_id, end, "untrusted", None)
        store.event(f"Grid of {name} ({end}) still off after it was fixed: it's blended there without beat-matching",
                    "warn")
        return {"id": song_id, "end": end, "state": "untrusted", "shift_ms": None}
    offsets = list(latest.values())
    if max(offsets) - min(offsets) <= AGREE_MS:
        shift = round(statistics.median(offsets), 1)
        store.set_grid_fix(song_id, end, "shifted", shift)
        store.event(f"Grid of {name} ({end}) moved {shift:+.0f} ms: its kicks landed there in {len(offsets)} blends")
        return {"id": song_id, "end": end, "state": "shifted", "shift_ms": shift}
    store.set_grid_fix(song_id, end, "redone", None)
    store.queue(song_id, force=True)
    store.event(f"Grid of {name} ({end}) off by different amounts in {len(offsets)} blends: analysed again", "warn")
    return {"id": song_id, "end": end, "state": "redone", "shift_ms": None}


def apply(profile, fixes):
    """Puts ``fixes`` (one song's ``{end: fix}``) into its ``profile``: a shifted end's times moved by its shift, an
    untrusted end sent as not steady (``<end>_steady`` 0, ``<end>_grid_trusted`` false), so the app doesn't beat-match
    there."""
    for end, fix in (fixes or {}).items():
        if f"{end}_beat_ms" not in profile:
            continue
        if fix["state"] == "shifted" and fix["shift_ms"]:
            for field in GRID_FIELDS:
                key = f"{end}_{field}"
                if isinstance(profile.get(key), (int, float)):
                    profile[key] = round(profile[key] + fix["shift_ms"], 1)
            profile[f"{end}_grid_shift_ms"] = fix["shift_ms"]
        elif fix["state"] == "untrusted":
            profile[f"{end}_steady"] = 0.0
            profile[f"{end}_grid_trusted"] = False
    return profile
