"""Where a DJ mix leaves one song and comes into the next, anywhere in them (0.79, the owner, 4 Dec: "mix songs at any
stage, not only start or finish, if it sounds better"): from each song's map (:mod:`beats.fingerprint`: a
fingerprint, loudness and share of percussion every few seconds), its beat grid and phrases, and its drops.

The song going out (``a``) can be left at a phrase start from a quarter of the way in; the next (``b``) come into at a
phrase start in its first half, or its first downbeat. Each pair of the two is scored (:func:`plan`):

- **They sound alike there:** the best pair of windows over the blend's stretch of each (their fingerprints'
  cosine), spread over the pairs looked at: two songs are never alike in themselves, so what counts is where they're
  most alike.
- **The energy carries on:** the two stretches about as loud (each against its own song's loudest).
- **Nothing is cut before it comes:** leaving ``a`` before it builds (louder within the next minute) or before one of
  its drops costs, so a song with energy and build-up still to come plays on; a long stretch of percussion can be
  left after a third.
- **The next song lifts:** coming into ``b`` where it builds next is worth a little.
- **Percussion on both sides** is worth a little: a long blend of the two works best there.
- **What's skipped costs:** the share of ``a`` left out after the blend and of ``b`` before it, so a song's own end
  and the next one's start win unless somewhere else sounds clearly better.

The answer has the natural change's score too (``a``'s end into ``b``'s start, the same scoring): the app takes a cue
only when it's better by :data:`BETTER_BY`. Songs without a steady grid, or without a map, get none.
"""

import numpy as np

from . import fingerprint

BLEND_SECONDS = 16.0  # the stretch of each song the blend is judged over
AHEAD_SECONDS = 60.0  # how far ahead a build is looked for
EARLIEST_LEAVE = 0.25  # of the song going out: never left before this share of it
LATEST_ENTER = 0.5  # of the next song: never come into after this share of it
PHRASE_BARS = 8  # the phrase assumed when a song has none found
BUILD_DB = 3.0  # a song this much louder ahead builds
ENERGY_GAP_DB = 3.0  # two stretches this close in loudness carry on
WEIGHTS = {"alike": 0.45, "energy": 0.02, "build": 0.04, "drop": 0.25, "lift": 0.02, "percussion": 0.1, "skip": 0.5}
LIFT_MOST_DB = 6.0
BETTER_BY = 0.08  # a cue elsewhere is taken over the natural change only when this much better
PERCUSSIVE = 0.45  # a stretch with this share of percussion or more counts as percussive


def grid_of(result, duration):
    """``{"bar", "first", "phrases": [s]}`` of a song's beat grid (from its result), or ``None`` without a steady one:
    its bar length (s), first downbeat and phrase starts across the whole song."""
    bpm = result.get("grid_bpm") if result else None
    if not bpm or not duration:
        return None
    per_bar = result.get("beats_per_bar") or 4
    bar = 60.0 / float(bpm) * per_bar
    first = (result.get("first_downbeat_ms") or 0) / 1000.0
    phrase_bars = result.get("phrase_bars") or PHRASE_BARS
    start = (result.get("phrase_first_ms") / 1000.0) if result.get("phrase_first_ms") is not None else first
    step = bar * phrase_bars
    start -= np.floor((start - first) / step) * step if start > first else 0
    phrases = list(np.arange(start, duration, step))
    return {"bar": bar, "first": first, "phrases": [round(float(p), 3) for p in phrases]}


def _span(starts, t0, t1):
    return np.flatnonzero((starts >= t0 - 1e-6) & (starts <= t1 + 1e-6))


def plan(a, b):
    """The best place to leave song ``a`` and come into song ``b``. Each is ``{"map", "duration", "grid", "drops"}``:
    its stored map, length (s), :func:`grid_of`, and drops (s). ``{"leave_s", "enter_s", "score", "natural",
    "better", "why"}``: where the blend starts in ``a`` and where ``b`` comes in, their score and the natural
    change's, and whether the cue is better by :data:`BETTER_BY`; ``None`` when either can't be planned."""
    if not a or not b or not a.get("map") or not b.get("map") or not a.get("grid") or not b.get("grid"):
        return None
    sa, va, ea, pa = fingerprint.unpack(a["map"])
    sb, vb, eb, pb = fingerprint.unpack(b["map"])
    if not sa.size or not sb.size:
        return None
    da, db = float(a["duration"]), float(b["duration"])
    leaves = [p for p in a["grid"]["phrases"] if EARLIEST_LEAVE * da <= p <= da - BLEND_SECONDS]
    natural_leave = max([p for p in a["grid"]["phrases"] if p <= da - BLEND_SECONDS] or [max(0.0, da - BLEND_SECONDS)])
    if natural_leave not in leaves:
        leaves.append(natural_leave)
    enters = sorted({b["grid"]["first"], *[p for p in b["grid"]["phrases"] if p <= LATEST_ENTER * db]})
    drops_a = sorted(a.get("drops") or [])

    def stretch(starts, t):
        return _span(starts, t, t + BLEND_SECONDS - fingerprint.WINDOW_SECONDS)

    def mean(values, rows, empty=0.0):
        return float(np.mean(values[rows])) if rows.size else empty

    raw, parts = {}, {}
    for leave in leaves:
        ra = stretch(sa, leave)
        ahead_a = _span(sa, leave + BLEND_SECONDS, leave + BLEND_SECONDS + AHEAD_SECONDS)
        energy_a = mean(ea, ra, fingerprint.FLOOR_DB)
        build = max(0.0, (float(ea[ahead_a].max()) if ahead_a.size else energy_a) - energy_a - BUILD_DB)
        dropped = any(leave + BLEND_SECONDS < d <= leave + BLEND_SECONDS + AHEAD_SECONDS for d in drops_a)
        for enter in enters:
            rb = stretch(sb, enter)
            if not ra.size or not rb.size:
                continue
            alike = float((va[ra] @ vb[rb].T).max())
            energy_b = mean(eb, rb, fingerprint.FLOOR_DB)
            ahead_b = _span(sb, enter + BLEND_SECONDS, enter + BLEND_SECONDS + AHEAD_SECONDS)
            lift = min(LIFT_MOST_DB, max(0.0, (float(eb[ahead_b].max()) if ahead_b.size else energy_b) - energy_b))
            both = mean(pa, ra) >= PERCUSSIVE and mean(pb, rb) >= PERCUSSIVE
            skipped = max(0.0, da - (leave + BLEND_SECONDS)) / da + enter / db
            raw[(leave, enter)] = alike
            parts[(leave, enter)] = {
                "energy": -WEIGHTS["energy"] * max(0.0, abs(energy_a - energy_b) - ENERGY_GAP_DB),
                "build": -WEIGHTS["build"] * build, "drop": -WEIGHTS["drop"] * dropped,
                "lift": WEIGHTS["lift"] * lift, "percussion": WEIGHTS["percussion"] * both,
                "skip": -WEIGHTS["skip"] * skipped, "both_percussive": both,
                "build_db": round(build + (BUILD_DB if build else 0), 1), "drop_ahead": dropped,
            }
    if not raw:
        return None
    low, high = min(raw.values()), max(raw.values())

    def score(key):
        alike = 0.5 if high - low < 1e-9 else (raw[key] - low) / (high - low)
        p = parts[key]
        return WEIGHTS["alike"] * alike + p["energy"] + p["build"] + p["drop"] + p["lift"] + p["percussion"] + p["skip"]

    scored = {key: score(key) for key in raw}
    best = max(scored, key=scored.get)
    natural_key = (natural_leave, enters[0]) if (natural_leave, enters[0]) in scored else best
    natural = scored[natural_key]
    leave, enter = best
    p = parts[best]
    why = [f"leaves at {_clock(leave)} of {_clock(da)}", f"comes in at {_clock(enter)}",
           f"sounds alike there {raw[best]:.2f}"]
    if p["both_percussive"]:
        why.append("both percussive")
    if leave < natural_leave - 1:
        why.append("nothing builds after it" if not p["build_db"] and not p["drop_ahead"] else "")
    return {"leave_s": round(leave, 3), "enter_s": round(enter, 3), "score": round(scored[best], 3),
            "natural": round(natural, 3), "better": best != natural_key and scored[best] - natural >= BETTER_BY,
            "both_percussive": bool(p["both_percussive"]), "why": ", ".join(w for w in why if w)}


def _clock(seconds):
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"
