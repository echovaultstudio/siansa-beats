"""A song's key and scale (C# minor), from the samples already decoded for the beats: for the app's blends in key (the
Camelot wheel). Until 0.20 the app had them from AudioMuse-AI through the plugin; Siansa Beats finds them itself now.

A song's key is read in three steps, each there for what it does on real recordings:

1. **Only the notes** (:func:`chroma`): frame by frame, the peaks of the spectrum from ~65 Hz to ~2 kHz that stand out
   from what's around them (a running median). Drums and hiss are spread evenly over the spectrum, so they leave little,
   where a note is a narrow peak. Until 1.10 every frequency counted, and as the FFT gives the upper notes of an octave
   more of its frequencies than the lower ones, drums alone always read as A minor.
2. **Each peak to its note**: its exact frequency (between the FFT's own), less how far the song as a whole is tuned
   from A440, folded onto the twelve pitch classes and averaged over the song.
3. **The best key**: compared with each of the 24 major and minor profiles turned to every tonic (Albrecht and
   Shanahan, 2013). How well the best one matches is the key's strength; under :data:`LEAST_STRENGTH` the song has no
   key worth the name (a drum track), and none is given.
"""

import numpy as np

NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
MAJOR = np.array([.238, .006, .111, .006, .137, .094, .016, .214, .009, .080, .008, .081])
MINOR = np.array([.220, .006, .104, .123, .019, .103, .012, .214, .062, .022, .061, .052])
FRAME = 8192
LOW_HZ, HIGH_HZ = 65.0, 2100.0
MOST_FRAMES = 600  # spread over the song: enough for its key, quick on a long mix
AROUND = 41  # frequencies of the FFT (~110 Hz) whose median is what a peak has to stand out from
AT_ONCE = 100  # frames read together, so a song's spectra are never all in memory
LEAST_STRENGTH = 0.7  # a best profile that matches less well than this is no key


def _notes(frames, rate, top):
    """The peaks of windowed ``frames``: ``(frame, note, height)``, one entry each; ``note`` in semitones from A440, not
    rounded. ``top`` is how many of the FFT's frequencies are read."""
    from scipy.ndimage import median_filter

    # The square root, so a loud bass doesn't drown the rest.
    level = np.sqrt(np.abs(np.fft.rfft(frames, axis=1))[:, :top]).astype(np.float32)
    before, here, after = level[:, :-2], level[:, 1:-1], level[:, 2:]
    above = here - median_filter(level, size=(1, AROUND), mode="nearest")[:, 1:-1]
    frame, at = np.nonzero((here > before) & (here >= after) & (above > 0))
    left, middle, right = before[frame, at], here[frame, at], after[frame, at]
    # Where the peak really is, between the FFT's frequencies: the top of a parabola through the three.
    shift = np.clip(0.5 * (left - right) / (left - 2 * middle + right), -0.5, 0.5)
    hz = (at + 1 + shift) * rate / FRAME
    kept = (hz >= LOW_HZ) & (hz <= HIGH_HZ)
    return frame[kept], 12 * np.log2(hz[kept] / 440.0), above[frame, at][kept]


def chroma(samples, rate):
    """How much of the song is each of the twelve pitch classes (C first), summing to 1; zeros for silence."""
    samples = np.asarray(samples, dtype=np.float32)
    if samples.size < FRAME:
        return np.zeros(12)
    starts = np.arange(0, samples.size - FRAME + 1, FRAME // 2)
    if starts.size > MOST_FRAMES:
        starts = starts[np.linspace(0, starts.size - 1, MOST_FRAMES).astype(int)]
    window = np.hanning(FRAME).astype(np.float32)
    top = min(FRAME // 2 + 1, int(HIGH_HZ * 1.1 * FRAME / rate) + 1)
    found = []
    for i in range(0, starts.size, AT_ONCE):
        frame, note, height = _notes(np.stack([samples[s:s + FRAME] for s in starts[i:i + AT_ONCE]]) * window, rate, top)
        found.append((frame + i, note, height))
    frame, note, height = (np.concatenate(part) for part in zip(*found))
    if not height.size:
        return np.zeros(12)
    # How far the song is tuned from A440, as part of a semitone.
    note = note - np.angle((height * np.exp(2j * np.pi * note)).sum()) / (2 * np.pi)
    nearest = np.round(note).astype(int)
    # A peak between two notes says little about either: the nearer to its note, the more it counts. A440 is class 9.
    weight = height * np.cos(np.pi * (note - nearest)) ** 2
    frames = np.zeros((starts.size, 12))
    np.add.at(frames, (frame, (nearest + 9) % 12), weight)
    loudest = frames.max(axis=1)
    heard = loudest > 0
    total = (frames[heard] / loudest[heard, None]).sum(axis=0)
    s = total.sum()
    return total / s if s > 0 else np.zeros(12)


def matches(c):
    """``[(how well it matches, tonic, scale)]`` of the 24 keys for the chroma ``c``, the best first."""
    scores = []
    for tonic in range(12):
        for scale, shape in (("major", MAJOR), ("minor", MINOR)):
            value = float(np.corrcoef(c, np.roll(shape, tonic))[0, 1]) if np.ptp(c) > 0 else float("nan")
            if np.isfinite(value):
                scores.append((value, tonic, scale))
    return sorted(scores, reverse=True)


def find(samples, rate):
    """``{"key", "scale", "key_strength"}`` (``scale`` "major" or "minor"; the strength, how well the best profile
    matches, 0..1), or ``None`` for silence and for a song without a key (:data:`LEAST_STRENGTH`)."""
    scores = matches(chroma(samples, rate))
    if not scores or scores[0][0] < LEAST_STRENGTH:
        return None
    strength, tonic, scale = scores[0]
    return {"key": NAMES[tonic], "scale": scale, "key_strength": round(min(1.0, strength), 3)}
