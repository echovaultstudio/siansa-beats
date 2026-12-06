"""How a song sounds, second by second, the whole song (0.78): the neural music fingerprint of Araz, Serra and Bogdanov
("Enhancing Neural Audio Fingerprint Robustness to Audio Degradation for Music Identification", ISMIR 2025; their
triplet model, AGPL-3.0, https://github.com/raraz15/neural-music-fp). It's trained so that a second of a song sounds
the same to it whether clean or through a room and a phone, and different from any other second: two ends whose
seconds lie close sound alike where they meet.

- **What's read.** The whole song, at 8 kHz mono, cut into one-second segments every :data:`HOP_SECONDS`. Each is turned into the model's mel patch (:func:`mel_patch`: 256 bands from 160 Hz to 4 kHz,
  1024-sample Hann frames every 256 samples, centred, 33 frames; magnitude, in dB against the segment's own loudest,
  floored at -80 dB and scaled to -1..1, as the authors' Essentia front end does) and then a 128-number fingerprint of
  length one. A silent segment gets none.
- **What's kept: the song's map** (:func:`song_map`). On a grid of :data:`WINDOW_SECONDS` windows every
  :data:`MAP_HOP_SECONDS`: each window's fingerprint (the mean of its seconds', 8 bits a number), how loud it is (dB
  against the song's loudest window) and how much of it is percussion (the share of its sound that's short hits, by
  harmonic/percussive separation of its spectrogram). About 11 KB for a four-minute song. It's what the DJ mixes go
  by: how the end of one song meets the start of the next (:func:`meet`), and, for mixing at any point of two songs,
  where one can leave and the other come in (:mod:`beats.cues`).
- **The model** runs in PyTorch from the authors' weights (written out at build time, :file:`fingerprint_model.py`),
  on the GPU when there is one. Its reading is checked against what their own TensorFlow model made of a probe before
  it's used: a mismatch, and no fingerprints are made.
"""

import logging
import os
import threading

import numpy as np

_log = logging.getLogger(__name__)

VERSION = 1  # of the fingerprints kept: a newer one makes them again
RATE = 8000
SEGMENT = RATE  # one second
HOP_SECONDS = 1.0  # a segment every second
EDGE_SECONDS = 30.0  # a song's start and end, for how one ends into the next starts
WINDOW_SECONDS = 4.0
MAP_HOP_SECONDS = 3.0  # windows every 3 s: a cue snaps to the song's bars anyway
FLOOR_DB = -60.0  # a window this far under the song's loudest, or quieter, counts as this
N_FFT, STFT_HOP, BANDS, FRAMES = 1024, 256, 256, 33
F_MIN, F_MAX = 160.0, 4000.0
AMIN, DYNAMIC_RANGE = 1e-5, 80.0
SIZE = 128
SILENT = 1e-4  # a segment whose loudest sample is under this is silence
BATCH = 64
WEIGHTS_FILE = "nmfp-triplet.npz"
PROBE_TOLERANCE = 1e-3


def _slaney_mel(hz):
    hz = np.asarray(hz, dtype=np.float64)
    linear = hz / (200.0 / 3)
    log_start = 1000.0 / (200.0 / 3)
    return np.where(hz >= 1000.0, log_start + np.log(np.maximum(hz, 1e-9) / 1000.0) / (np.log(6.4) / 27.0), linear)


def _slaney_hz(mel):
    mel = np.asarray(mel, dtype=np.float64)
    log_start = 1000.0 / (200.0 / 3)
    return np.where(mel >= log_start, 1000.0 * np.exp((np.log(6.4) / 27.0) * (mel - log_start)), mel * (200.0 / 3))


def _mel_filters():
    """Triangles on the Slaney mel scale over the FFT bins, each of unit area (Essentia's ``unit_tri``)."""
    edges = _slaney_hz(np.linspace(_slaney_mel(F_MIN), _slaney_mel(F_MAX), BANDS + 2))
    freqs = np.arange(N_FFT // 2 + 1) * (RATE / 2) / (N_FFT // 2)
    bank = np.zeros((BANDS, freqs.size))
    for b in range(BANDS):
        lo, mid, hi = edges[b], edges[b + 1], edges[b + 2]
        rising = (freqs - lo) / (mid - lo)
        falling = (hi - freqs) / (hi - mid)
        bank[b] = np.maximum(0.0, np.minimum(rising, falling)) * (2.0 / (hi - lo))
    return bank.astype(np.float32)


_FILTERS = None
_WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)).astype(np.float32)  # periodic Hann


def mel_patch(segment):
    """The model's input for one second at :data:`RATE`: ``(BANDS, FRAMES)``, -1..1."""
    global _FILTERS
    if _FILTERS is None:
        _FILTERS = _mel_filters()
    segment = np.asarray(segment, dtype=np.float32)
    padded = np.concatenate([np.zeros(N_FFT // 2, np.float32), segment, np.zeros(N_FFT, np.float32)])
    starts = np.arange(FRAMES) * STFT_HOP
    frames = np.stack([padded[s:s + N_FFT] for s in starts]) * _WINDOW
    magnitude = np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32)
    mel = np.maximum(magnitude @ _FILTERS.T, AMIN)  # frames x bands
    db = np.maximum(20.0 * np.log10(mel / mel.max()), -DYNAMIC_RANGE)
    return (1.0 + db / (DYNAMIC_RANGE / 2)).T.astype(np.float32)


def segment_starts(n_samples):
    """Where each one-second segment of ``n_samples`` starts, every :data:`HOP_SECONDS`."""
    hop = int(HOP_SECONDS * RATE)
    if n_samples < SEGMENT:
        return np.zeros(0, dtype=np.int64)
    return np.arange(0, n_samples - SEGMENT + 1, hop)


def _tf_same(size, kernel, stride):
    """TensorFlow's "SAME" padding (before, after) along one axis."""
    out = -(-size // stride)
    total = max((out - 1) * stride + kernel - size, 0)
    return total // 2, total - total // 2


def _build(weights, device):
    """The fingerprinter as a PyTorch function over ``(batch, BANDS, FRAMES)`` from the checkpoint's arrays (TF's
    NHWC: frequency, time, channels)."""
    import torch
    import torch.nn.functional as F

    def w(name):
        return torch.from_numpy(np.ascontiguousarray(weights[name])).to(device)

    strides = [((1, 2), (2, 1)), ((1, 2), (2, 1)), ((1, 2), (2, 1)), ((1, 2), (2, 1)),
               ((1, 1), (2, 1)), ((1, 2), (2, 1)), ((1, 1), (2, 1)), ((1, 2), (2, 1))]
    layers = []
    for i, (s13, s31) in enumerate(strides):
        base = f"front_conv/layer_with_weights-{i}"
        layers.append({
            "k13": w(f"{base}/conv2d_1x3/kernel").permute(3, 2, 0, 1).contiguous(),  # HWIO -> OIHW
            "b13": w(f"{base}/conv2d_1x3/bias"),
            "g13": w(f"{base}/BN_1x3/gamma").permute(2, 0, 1).contiguous(),  # FTC -> CFT
            "be13": w(f"{base}/BN_1x3/beta").permute(2, 0, 1).contiguous(),
            "k31": w(f"{base}/conv2d_3x1/kernel").permute(3, 2, 0, 1).contiguous(),
            "b31": w(f"{base}/conv2d_3x1/bias"),
            "g31": w(f"{base}/BN_3x1/gamma").permute(2, 0, 1).contiguous(),
            "be31": w(f"{base}/BN_3x1/beta").permute(2, 0, 1).contiguous(),
            "s13": s13, "s31": s31,
        })
    # The 128 small heads, one per number of the fingerprint, stacked to run at once.
    heads = range(SIZE)
    d1 = torch.stack([w(f"div_enc/split_fc_layers/{q}/layer_with_weights-0/kernel") for q in heads])  # Q,8,32
    d1b = torch.stack([w(f"div_enc/split_fc_layers/{q}/layer_with_weights-0/bias") for q in heads])  # Q,32
    ng = torch.stack([w(f"div_enc/BN/{q}/gamma") for q in heads])
    nb = torch.stack([w(f"div_enc/BN/{q}/beta") for q in heads])
    d2 = torch.stack([w(f"div_enc/split_fc_layers/{q}/layer_with_weights-2/kernel") for q in heads])  # Q,32,1
    d2b = torch.stack([w(f"div_enc/split_fc_layers/{q}/layer_with_weights-2/bias") for q in heads])  # Q,1

    def conv(x, kernel, bias, stride):
        kh, kw = kernel.shape[2], kernel.shape[3]
        top, bottom = _tf_same(x.shape[2], kh, stride[0])
        left, right = _tf_same(x.shape[3], kw, stride[1])
        return F.conv2d(F.pad(x, (left, right, top, bottom)), kernel, bias, stride=stride)

    def norm(x, gamma, beta):  # Keras LayerNormalization over (F, T, C), epsilon 1e-3
        mean = x.mean(dim=(1, 2, 3), keepdim=True)
        var = x.var(dim=(1, 2, 3), unbiased=False, keepdim=True)
        return (x - mean) / torch.sqrt(var + 1e-3) * gamma + beta

    def run(mel):
        x = mel.unsqueeze(1)  # B,1,F,T
        for layer in layers:
            x = norm(F.elu(conv(x, layer["k13"], layer["b13"], layer["s13"])), layer["g13"], layer["be13"])
            x = norm(F.elu(conv(x, layer["k31"], layer["b31"], layer["s31"])), layer["g31"], layer["be31"])
        x = x.permute(0, 2, 3, 1).reshape(x.shape[0], -1)  # TF's flatten order (F, T, C): here 1 x 1 x 1024
        x = x.reshape(x.shape[0], SIZE, -1)  # B,Q,8
        h = F.elu(torch.einsum("bqs,qsu->bqu", x, d1) + d1b)
        mean = h.mean(dim=-1, keepdim=True)
        var = h.var(dim=-1, unbiased=False, keepdim=True)
        h = (h - mean) / torch.sqrt(var + 1e-3) * ng + nb
        out = (torch.einsum("bqu,quo->bqo", h, d2) + d2b).squeeze(-1)  # B,Q
        return out / torch.clamp(out.norm(dim=1, keepdim=True), min=1e-12)

    return run


class Fingerprinter:
    """The model, loaded on first use from ``models_dir``; :attr:`available` is False without its weights, and
    :attr:`problem` says why it can't be used."""

    def __init__(self, models_dir, device="auto"):
        self.path = os.path.join(models_dir, WEIGHTS_FILE)
        self.device_wanted = device
        self._run = None
        self.device = None
        self.problem = None
        self._lock = threading.Lock()

    @property
    def available(self):
        return os.path.exists(self.path) and self.problem is None

    @property
    def loaded(self):
        return self._run is not None

    def load(self):
        with self._lock:
            if self._run is not None:
                return self._run
            import torch

            device = self.device_wanted
            if device in (None, "", "auto"):
                device = "cuda" if torch.cuda.is_available() else "cpu"
            data = np.load(self.path)
            weights = {k[2:]: data[k] for k in data.files if k.startswith("w:")}
            run = _build(weights, device)
            with torch.inference_mode():
                got = run(torch.from_numpy(data["probe"][..., 0]).to(device)).cpu().numpy()
            worst = float(np.abs(got - data["probe_fingerprint"]).max())
            if worst > PROBE_TOLERANCE:
                self.problem = f"its reading of the weights differs from the authors' model by {worst:.1e}"
                raise RuntimeError("The fingerprint model can't be used: " + self.problem)
            _log.info("Fingerprint model loaded on %s (checked against the authors' model: %.1e)", device, worst)
            self.device, self._run = device, run
            return run

    def unload(self):
        """Lets the model go (it loads again when next needed); True when it was loaded."""
        with self._lock:
            was = self._run is not None
            self._run = None
            return was

    def fingerprints(self, samples):
        """``(starts, prints)`` for mono ``samples`` at :data:`RATE`: each segment's start in seconds and its
        fingerprint (``(n, 128)``, length one); silent segments left out."""
        import torch

        samples = np.asarray(samples, dtype=np.float32)
        starts = segment_starts(samples.size)
        heard = [s for s in starts if np.abs(samples[s:s + SEGMENT]).max() >= SILENT]
        if not heard:
            return np.zeros(0), np.zeros((0, SIZE), np.float32)
        run = self.load()
        out = []
        with torch.inference_mode():
            for i in range(0, len(heard), BATCH):
                patches = np.stack([mel_patch(samples[s:s + SEGMENT]) for s in heard[i:i + BATCH]])
                out.append(run(torch.from_numpy(patches).to(self.device)).float().cpu().numpy())
        return np.asarray(heard) / RATE, np.concatenate(out)


PERCUSSION_FFT = 256  # 32 ms at 8 kHz: drum hits stay sharp (0.78.2; 512 with filters of 17 gave the same shares
PERCUSSION_HOP = 128  # within a point of 100, seven times slower)
PERCUSSION_SPAN = 9  # frames and bins the median filters span


def _percussive_shares(samples, count, step, width):
    """How much of each window's sound is percussion, 0..1: ``count`` windows of ``width`` samples every ``step``. The
    song's spectrogram, made once, is split into what's steady in time (harmonic) and what's steady in frequency
    (percussive) by median filters; each window's share is the percussive part's of the energy in its frames."""
    from scipy.ndimage import median_filter

    samples = np.asarray(samples, dtype=np.float32)
    shares = np.zeros(count)
    if count == 0 or samples.size < PERCUSSION_FFT:
        return shares
    frames = np.lib.stride_tricks.sliding_window_view(samples, PERCUSSION_FFT)[::PERCUSSION_HOP] * \
        np.hanning(PERCUSSION_FFT).astype(np.float32)
    power = (np.abs(np.fft.rfft(frames, axis=1)) ** 2).astype(np.float32)  # time x frequency
    harmonic = median_filter(power, size=(PERCUSSION_SPAN, 1), mode="nearest")
    percussive = median_filter(power, size=(1, PERCUSSION_SPAN), mode="nearest")
    mask = percussive ** 2 / (harmonic ** 2 + percussive ** 2 + 1e-20)
    beaten = np.concatenate([[0.0], np.cumsum((power * mask).sum(axis=1), dtype=np.float64)])
    total = np.concatenate([[0.0], np.cumsum(power.sum(axis=1), dtype=np.float64)])
    for w in range(count):
        first = (w * step) // PERCUSSION_HOP
        last = max(first + 1, min(len(frames), (w * step + width - PERCUSSION_FFT) // PERCUSSION_HOP + 1))
        energy = total[last] - total[first]
        shares[w] = (beaten[last] - beaten[first]) / energy if energy > 0 else 0.0
    return shares


def song_map(fingerprinter, samples):
    """The song's map (mono ``samples`` at :data:`RATE`): ``{"hop", "window", "count", "codes", "energy",
    "percussive"}``, one entry a window on a grid of :data:`WINDOW_SECONDS` every :data:`MAP_HOP_SECONDS` from 0. A
    window with silence in it has a zero fingerprint; ``energy`` is dB against the loudest window, as 8 bits
    (:data:`FLOOR_DB` and under as its floor), ``percussive`` a share as 0..100."""
    samples = np.asarray(samples, dtype=np.float32)
    starts, prints = fingerprinter.fingerprints(samples)
    at = {int(round(s / HOP_SECONDS)): i for i, s in enumerate(starts)}
    per_window = int(round((WINDOW_SECONDS - SEGMENT / RATE) / HOP_SECONDS)) + 1
    step = int(round(MAP_HOP_SECONDS / HOP_SECONDS))
    count = max(0, int((samples.size / RATE - WINDOW_SECONDS) // MAP_HOP_SECONDS) + 1)
    vectors = np.zeros((count, SIZE), np.float32)
    loud = np.full(count, -200.0)
    width = int(WINDOW_SECONDS * RATE)
    beats = _percussive_shares(samples, count, int(MAP_HOP_SECONDS * RATE), width)
    for w in range(count):
        rows = [at.get(w * step + k) for k in range(per_window)]
        if all(r is not None for r in rows):
            mean = prints[rows].mean(axis=0)
            norm = np.linalg.norm(mean)
            if norm > 0:
                vectors[w] = mean / norm
        part = samples[int(w * MAP_HOP_SECONDS * RATE):int(w * MAP_HOP_SECONDS * RATE) + width]
        rms = float(np.sqrt(np.mean(part.astype(np.float64) ** 2))) if part.size else 0.0
        loud[w] = 20 * np.log10(rms) if rms > 0 else -200.0
    top = loud.max() if count else 0.0
    energy = np.clip(np.rint(loud - top), FLOOR_DB, 0).astype(np.int8)
    return {"hop": MAP_HOP_SECONDS, "window": WINDOW_SECONDS, "count": count,
            "codes": np.clip(np.rint(vectors * 127), -127, 127).astype(np.int8).tobytes(),
            "energy": energy.tobytes(), "percussive": np.clip(np.rint(beats * 100), 0, 100).astype(np.uint8).tobytes()}


def unpack(song):
    """``(starts, vectors, energy, percussive)`` of a song's map: each window's start (s), its fingerprint (of length
    one, or zero for one with silence), dB against the loudest, percussive share 0..1."""
    if not song or not song.get("count"):
        return np.zeros(0), np.zeros((0, SIZE), np.float32), np.zeros(0), np.zeros(0)
    n = int(song["count"])
    vectors = np.frombuffer(song["codes"], dtype=np.int8).astype(np.float32).reshape(n, SIZE) / 127.0
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    vectors = np.where(norms > 0, vectors / np.maximum(norms, 1e-9), 0.0)
    starts = np.arange(n) * float(song.get("hop") or MAP_HOP_SECONDS)
    energy = np.frombuffer(song["energy"], dtype=np.int8).astype(np.float64)
    percussive = np.frombuffer(song["percussive"], dtype=np.uint8).astype(np.float64) / 100.0
    return starts, vectors.astype(np.float32), energy, percussive


def best_pair(a, b, a_span, b_span):
    """The best pair of windows, one of song map ``a`` starting within ``a_span`` (seconds, (from, to)) and one of
    ``b`` within ``b_span``, by cosine: ``(score, a_start, b_start)``, or ``None`` when either has none there. Each
    map as stored, or already :func:`unpack`-ed (a tuple), when one is asked about many times."""
    a_starts, a_vectors, _, _ = a if isinstance(a, tuple) else unpack(a)
    b_starts, b_vectors, _, _ = b if isinstance(b, tuple) else unpack(b)
    ia = np.flatnonzero((a_starts >= a_span[0]) & (a_starts <= a_span[1]) & (np.abs(a_vectors).sum(axis=1) > 0))
    ib = np.flatnonzero((b_starts >= b_span[0]) & (b_starts <= b_span[1]) & (np.abs(b_vectors).sum(axis=1) > 0))
    if not ia.size or not ib.size:
        return None
    scores = a_vectors[ia] @ b_vectors[ib].T
    i, j = np.unravel_index(int(np.argmax(scores)), scores.shape)
    return float(scores[i, j]), float(a_starts[ia[i]]), float(b_starts[ib[j]])


def meet(a, b, a_seconds):
    """How the end of song ``a`` (its map, ``a_seconds`` long) meets the start of ``b``: ``{"score", "out_s", "in_s"}``,
    the best windows of a's last :data:`EDGE_SECONDS` and b's first, and where each starts (from each song's start), or
    ``None`` when either isn't known."""
    found = best_pair(a, b, (max(0.0, a_seconds - EDGE_SECONDS - WINDOW_SECONDS), a_seconds),
                      (0.0, EDGE_SECONDS - WINDOW_SECONDS))
    if found is None:
        return None
    score, out_s, in_s = found
    return {"score": round(score, 3), "out_s": out_s, "in_s": in_s}
