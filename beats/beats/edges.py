"""How a song starts and ends, for ordering a DJ mix (0.74): the key and the sound of its first and last 30 seconds.

A DJ mix joins the end of one song to the start of the next, and a song's ends can differ from its middle: a quiet
piano intro to a dance song, a key change in the last chorus, an outro of drums alone. So besides the whole song's
key (:mod:`beats.key`), each end gets its own, and a short description of how it sounds, which the app compares
between the end of one song and the start of another (the cosine of the two).

- **Keys** (``intro_key``, ``intro_scale``, ``outro_key``, ``outro_scale``): the same key profiles as the whole song's,
  over the end alone. Only a clear one is kept: the best key has to beat every key that isn't its relative major or
  minor (which shares its notes) by :data:`KEY_MARGIN` in correlation; else the end has no key (null), and the app
  uses the song's.
- **Sound** (``intro_sound``, ``outro_sound``): :data:`BANDS` mel bands from 40 Hz to 16 kHz, each band's mean level in
  dB over the end, less the mean of all bands (so a quieter end of the same sound reads the same), rounded to
  0.1 dB. It's the end's spectral shape: bass-heavy or bright, full or thin. Two ends whose shapes point the same way
  sound alike where they meet.

An end is :data:`EDGE_SECONDS` long, or half a song shorter than twice that. Silence is left out of both (frames
more than :data:`SILENT_DB` under the end's loudest), so a song's digital silence after it ends, or before it
starts, doesn't make its end look empty.
"""

import numpy as np

from . import key as key_module

EDGE_SECONDS = 30.0
BANDS = 24
LOW_HZ, HIGH_HZ = 40.0, 16_000.0
FRAME = 2048
HOP = 1024
SILENT_DB = 50.0  # a frame this far under the end's loudest is silence
FLOOR_DB = 60.0  # a band this far under the end's strongest counts as this far, however empty
KEY_MARGIN = 0.06  # how much better the best key has to match than any key that isn't its relative
MIN_SECONDS = 4.0  # an end with less than this of sound has nothing to say

_FILTERS = {}


def _mel(hz):
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _hz(mel):
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _filters(rate):
    """Triangular mel filters, :data:`BANDS` of them, over the FFT bins of a :data:`FRAME` at ``rate``."""
    if rate in _FILTERS:
        return _FILTERS[rate]
    high = min(HIGH_HZ, rate / 2.0)
    edges = _hz(np.linspace(_mel(LOW_HZ), _mel(high), BANDS + 2))
    freqs = np.fft.rfftfreq(FRAME, 1.0 / rate)
    bank = np.zeros((BANDS, freqs.size))
    for b in range(BANDS):
        lo, mid, hi = edges[b], edges[b + 1], edges[b + 2]
        up = (freqs - lo) / max(mid - lo, 1e-9)
        down = (hi - freqs) / max(hi - mid, 1e-9)
        bank[b] = np.clip(np.minimum(up, down), 0.0, None)
    _FILTERS[rate] = bank
    return bank


def _frames(samples):
    starts = np.arange(0, max(0, samples.size - FRAME) + 1, HOP)
    window = np.hanning(FRAME).astype(np.float32)
    return np.stack([samples[s:s + FRAME] * window for s in starts]) if starts.size else np.zeros((0, FRAME))


def sound(samples, rate):
    """The end's spectral shape: :data:`BANDS` levels in dB about their mean, or ``None`` with too little sound."""
    samples = np.asarray(samples, dtype=np.float32)
    frames = _frames(samples)
    if frames.shape[0] == 0:
        return None
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    bands = power @ _filters(rate).T  # frames x BANDS
    level = 10.0 * np.log10(bands.sum(axis=1) + 1e-12)
    heard = level >= level.max() - SILENT_DB
    if heard.sum() * HOP / rate < MIN_SECONDS or level.max() < -100:
        return None
    shape = 10.0 * np.log10(bands[heard].mean(axis=0) + 1e-12)
    shape = np.maximum(shape, shape.max() - FLOOR_DB)  # a band with next to nothing in it: as deep as it counts
    shape -= shape.mean()
    return [round(float(v), 1) for v in shape]


def clear_key(samples, rate):
    """``(key, scale)`` of a stretch when one key clearly fits it (:data:`KEY_MARGIN`), else ``None``."""
    c = key_module.chroma(samples, rate)
    if not c.any():
        return None
    scores = []
    for tonic in range(12):
        for scale, shape in (("major", key_module.MAJOR), ("minor", key_module.MINOR)):
            value = float(np.corrcoef(c, np.roll(shape, tonic))[0, 1])
            if np.isfinite(value):
                scores.append((value, tonic, scale))
    if not scores:
        return None
    scores.sort(reverse=True)
    best, tonic, scale = scores[0]
    # Its relative shares its notes: C major's is A minor (3 down), A minor's C major (3 up).
    relative = ((tonic + 9) % 12, "minor") if scale == "major" else ((tonic + 3) % 12, "major")
    rival = next((v for v, t, s in scores[1:] if (t, s) != relative), None)
    if rival is not None and best - rival < KEY_MARGIN:
        return None
    return key_module.NAMES[tonic], scale


def _span(samples, rate):
    """How many samples an end is: :data:`EDGE_SECONDS`, or half the song when it's shorter than two of them."""
    return int(min(EDGE_SECONDS * rate, samples.size / 2))


def measure(samples, rate):
    """``{"intro_key", "intro_scale", "outro_key", "outro_scale", "intro_sound", "outro_sound"}`` of a song's
    ``samples`` (mono at ``rate``); a value that can't be told is ``None``."""
    samples = np.asarray(samples, dtype=np.float32)
    out = dict.fromkeys(("intro_key", "intro_scale", "outro_key", "outro_scale", "intro_sound", "outro_sound"))
    span = _span(samples, rate)
    if span < MIN_SECONDS * rate:
        return out
    for name, part in (("intro", samples[:span]), ("outro", samples[samples.size - span:])):
        found = clear_key(part, rate)
        if found:
            out[f"{name}_key"], out[f"{name}_scale"] = found
        out[f"{name}_sound"] = sound(part, rate)
    return out


def measure_ends(intro, outro, rate):
    """:func:`measure`'s fields from a song's first and last :data:`EDGE_SECONDS` read on their own (0.77: songs
    measured before, so the whole song isn't decoded again)."""
    out = dict.fromkeys(("intro_key", "intro_scale", "outro_key", "outro_scale", "intro_sound", "outro_sound"))
    for name, part in (("intro", intro), ("outro", outro)):
        part = np.asarray(part, dtype=np.float32)
        if part.size < MIN_SECONDS * rate:
            continue
        found = clear_key(part, rate)
        if found:
            out[f"{name}_key"], out[f"{name}_scale"] = found
        out[f"{name}_sound"] = sound(part, rate)
    return out


def flow(outro, intro):
    """How alike an end and a start sound, -1..1 (the cosine of their shapes); ``None`` when either isn't known."""
    if not outro or not intro or len(outro) != len(intro):
        return None
    a, b = np.asarray(outro, dtype=np.float64), np.asarray(intro, dtype=np.float64)
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    return float(a @ b / norm) if norm > 0 else None
