"""Beats that follow a changing tempo (0.75): Beat This!'s own frame scores read with a confidence-adaptive
semi-Markov path (CASM, after Zhanhong He, Hanyu Meng and Yaolong Ju), instead of picking every peak on its own.

Beat This! scores every 20 ms frame for "a beat here" and "a downbeat here". Its own reading keeps each local peak
over a threshold, which is right for steady music and loses its way where a live band speeds up, a ballad breathes,
or a beat goes soft: it misses beats there or adds some between. This reads the scores as one path instead:

- **Beats.** The local beat period around every candidate peak comes from the scores' own autocorrelation over
  :data:`WINDOW_SECONDS` (30 to 300 BPM, nudged a little towards the faster of two near-equal periods), with how sure
  that period is: how far the best lag stands above the next one apart from it. Each beat on the path earns its
  peak's score and pays for a gap that isn't the local period (a log-normal cost); the cost is soft where the period
  is unsure, so a tempo that moves is followed, and firm where it's clear, so a beat isn't skipped or doubled. The
  best path through the candidates is found by dynamic programming.
- **A safety net.** A path whose count of beats is far from the plain peaks' (under :data:`FEWEST_SHARE` or over
  :data:`MOST_SHARE` of them) is not trusted, and the plain peaks are kept.
- **Downbeats.** A second path over the beats picks every 2nd to 7th as a bar's first, earning each one's downbeat
  score and paying :data:`METER_CHANGE_COST` to change the bar's length. When it agrees with the model's own downbeat
  peaks (moved to the nearest beat) on under :data:`DOWNBEAT_AGREEMENT` of them (F-measure within
  :data:`DOWNBEAT_TOLERANCE`), those peaks are kept instead.

No weights of its own, only the model's scores: plain numpy and scipy.
"""

import numpy as np

FPS = 50  # Beat This!'s frames a second
LOWEST_BPM, HIGHEST_BPM = 30.0, 300.0
CANDIDATE_LEAST = 0.03  # a peak whose beat probability is under this isn't a candidate
WINDOW_SECONDS = 8.0  # the stretch the local period is read over
SCORE_SCALE = 2.0  # a peak's score is its logit over this…
SCORE_CAP = 6.0  # …kept within ±this
GAP_COST = 4.0  # how much a gap off the local period costs, where the period is sure
GAP_SPREAD = 0.15  # the log-ratio a gap may be off the period at a cost of GAP_COST / 2, where it's sure…
GAP_SPREAD_UNSURE = 0.4  # …and how much wider that is where it isn't
FASTER_NUDGE = 0.15  # a longer lag's score is lowered by (shortest / lag) ** this
FEWEST_SHARE, MOST_SHARE = 0.85, 1.8  # the path's beat count against the plain peaks', to be trusted
BAR_LENGTHS = np.arange(2, 8)  # beats a bar may have
METER_CHANGE_COST = 3.0
DOWNBEAT_SCALE = 4.0
DOWNBEAT_AGREEMENT = 0.6
DOWNBEAT_TOLERANCE = 0.07  # seconds
PEAK_SPAN = 7  # frames a plain peak is the highest of
SMOOTH_KNOTS = 5  # the local periods (and how sure they are) are a running median over this many candidates


def decode(beat_logits, downbeat_logits, fps=FPS):
    """``(beats, downbeats)`` in seconds (numpy arrays) from Beat This!'s frame logits (two arrays of one length)."""
    beat = np.asarray(beat_logits, dtype=np.float64).ravel()
    down = np.asarray(downbeat_logits, dtype=np.float64).ravel()
    if beat.shape != down.shape or not (np.isfinite(beat).all() and np.isfinite(down).all()):
        raise ValueError("Beat This!'s scores must be two arrays of finite numbers, of the same length")
    nothing = np.zeros(0)
    if beat.size == 0:
        return nothing, nothing
    chance = 1.0 / (1.0 + np.exp(-beat))
    candidates = _candidates(chance)
    if candidates.size == 0:
        return nothing, nothing
    period, sure = _periods(chance, candidates, fps)
    frames = _beat_path(beat, candidates, period, sure, fps)
    plain = plain_peaks(beat)
    if plain.size and not FEWEST_SHARE <= frames.size / plain.size <= MOST_SHARE:
        frames = plain
    beats = frames / fps
    from_peaks = _to_nearest(beats, plain_peaks(down) / fps)
    bars = _bar_path(frames, down) / fps
    if _agreement(from_peaks, bars) < DOWNBEAT_AGREEMENT:
        bars = from_peaks
    return beats, bars


def plain_peaks(logits):
    """The frames that are the highest within :data:`PEAK_SPAN` and over even odds, neighbours merged into one at
    their mean (Beat This!'s own reading)."""
    from scipy.ndimage import maximum_filter1d

    logits = np.asarray(logits, dtype=np.float64)
    top = maximum_filter1d(logits, size=PEAK_SPAN, mode="constant", cval=-1e3)
    peaks = []
    for frame in np.flatnonzero((logits == top) & (logits > 0.0)):
        if peaks and frame - peaks[-1][-1] <= 1:
            peaks[-1].append(int(frame))
        else:
            peaks.append([int(frame)])
    return np.asarray([float(np.mean(p)) for p in peaks])


def _candidates(chance):
    """Every local maximum of the beat probability over :data:`CANDIDATE_LEAST`, the first and last frame included
    when they're higher than their neighbour."""
    from scipy.signal import find_peaks

    found = list(find_peaks(chance)[0])
    if chance.size == 1:
        found.append(0)
    else:
        if chance[0] >= chance[1]:
            found.append(0)
        if chance[-1] >= chance[-2]:
            found.append(chance.size - 1)
    found = np.unique(np.asarray(found, dtype=np.int64))
    return found[chance[found] >= CANDIDATE_LEAST]


def _periods(chance, candidates, fps):
    """Each candidate's local beat period (frames) and how sure it is (0..1), from the probability's normalised
    autocorrelation over :data:`WINDOW_SECONDS` around it."""
    from scipy.ndimage import median_filter, uniform_filter1d

    shortest = max(2, int(np.ceil(fps * 60.0 / HIGHEST_BPM)))
    longest = min(chance.size - 1, int(np.floor(fps * 60.0 / LOWEST_BPM)))
    if longest < shortest:
        return np.full(candidates.size, float(shortest)), np.zeros(candidates.size)
    lags = np.arange(shortest, longest + 1)
    span = max(3, int(round(WINDOW_SECONDS * fps)))
    energy = uniform_filter1d(chance * chance, size=span, mode="constant")
    table = np.empty((lags.size, candidates.size))
    moved = np.zeros_like(chance)
    for row, lag in enumerate(lags):
        moved[:] = 0.0
        moved[lag:] = chance[:-lag]
        together = uniform_filter1d(chance * moved, size=span, mode="constant")
        moved_energy = uniform_filter1d(moved * moved, size=span, mode="constant")
        table[row] = (together / np.sqrt(energy * moved_energy + 1e-8))[candidates] * (shortest / lag) ** FASTER_NUDGE
    best = np.argmax(table, axis=0)
    top = table[best, np.arange(candidates.size)]
    apart = np.abs(np.arange(lags.size)[:, None] - best[None, :]) > 2  # lags next to the best don't count as rivals
    rival = np.where(apart, table, -np.inf).max(axis=0)
    sure = np.ones(candidates.size)
    known = np.isfinite(rival)
    sure[known] = np.clip((top[known] - rival[known]) / (np.abs(top[known]) + 1e-6), 0.0, 1.0)
    period = lags[best].astype(np.float64)
    if period.size >= SMOOTH_KNOTS:
        period = median_filter(period, size=SMOOTH_KNOTS, mode="nearest")
        sure = median_filter(sure, size=SMOOTH_KNOTS, mode="nearest")
    return period, sure


def _beat_path(logits, candidates, period, sure, fps):
    """The best path through the candidates (frames): each beat earns its score and pays for its gap from the one
    before against the local period."""
    shortest = int(np.ceil(fps * 60.0 / HIGHEST_BPM))
    longest = int(np.floor(fps * 60.0 / LOWEST_BPM))
    own = np.clip(logits[candidates] / SCORE_SCALE, -SCORE_CAP, SCORE_CAP)
    total = own.copy()
    before = np.full(candidates.size, -1)
    first = 0
    for at in range(candidates.size):
        while first < at and candidates[at] - candidates[first] > longest:
            first += 1
        options = np.arange(first, at)
        options = options[candidates[at] - candidates[options] >= shortest]
        if options.size == 0:
            continue
        gaps = (candidates[at] - candidates[options]).astype(np.float64)
        trust = np.sqrt(sure[at] * sure[options])
        spread = GAP_SPREAD + (1.0 - trust) * GAP_SPREAD_UNSURE
        off = np.log(np.maximum(gaps, 1.0) / np.sqrt(period[at] * period[options]))
        reach = total[options] - GAP_COST * trust * 0.5 * (off / spread) ** 2
        pick = int(np.argmax(reach))
        if reach[pick] > 0:  # joining a path only when it adds to this beat's score
            total[at] += reach[pick]
            before[at] = options[pick]
    path, at = [], int(np.argmax(total))
    while at >= 0:
        path.append(at)
        at = int(before[at])
    return candidates[path[::-1]].astype(np.float64)


def _bar_path(frames, down):
    """Each bar's first beat (frames): the path over the beats that picks every 2nd to 7th, earning each pick's
    downbeat score and paying :data:`METER_CHANGE_COST` for a change of bar length."""
    if frames.size == 0:
        return frames
    at = np.clip(np.rint(frames).astype(np.int64), 0, down.size - 1)
    gain = np.clip(down[at] / DOWNBEAT_SCALE, -SCORE_CAP, SCORE_CAP)
    lengths = BAR_LENGTHS
    best = np.full((frames.size, lengths.size), -np.inf)
    came = np.full(best.shape, -1)
    for beat in range(frames.size):
        for col, length in enumerate(lengths):
            if beat < length:
                if beat < lengths.max():  # the first bar may start on any of the first beats
                    best[beat, col] = gain[beat]
                continue
            prior = best[beat - length] - METER_CHANGE_COST * (lengths != length)
            pick = int(np.argmax(prior))
            if np.isfinite(prior[pick]):
                best[beat, col] = gain[beat] + prior[pick]
                came[beat, col] = pick
    tail = max(0, frames.size - lengths.max())  # the last bar's first beat is among the last few
    beat, col = np.unravel_index(int(np.argmax(best[tail:])), best[tail:].shape)
    beat += tail
    picks = []
    while beat >= 0:
        picks.append(beat)
        prior_col = came[beat, col]
        beat -= lengths[col]
        if prior_col < 0:
            break
        col = int(prior_col)
    return frames[np.asarray(picks[::-1], dtype=np.int64)]


def _to_nearest(beats, times):
    """Each of ``times`` moved to the nearest of ``beats``, each beat once."""
    if beats.size == 0 or times.size == 0:
        return np.zeros(0)
    return np.unique([beats[np.argmin(np.abs(beats - t))] for t in times])


def _agreement(reference, estimate):
    """The F-measure of ``estimate`` against ``reference`` (sorted seconds) within :data:`DOWNBEAT_TOLERANCE`."""
    if reference.size == 0 and estimate.size == 0:
        return 1.0
    if reference.size == 0 or estimate.size == 0:
        return 0.0
    i = j = hits = 0
    while i < reference.size and j < estimate.size:
        gap = reference[i] - estimate[j]
        if abs(gap) <= DOWNBEAT_TOLERANCE:
            hits, i, j = hits + 1, i + 1, j + 1
        elif gap < 0:
            i += 1
        else:
            j += 1
    if hits == 0:
        return 0.0
    precision, recall = hits / estimate.size, hits / reference.size
    return 2 * precision * recall / (precision + recall)
