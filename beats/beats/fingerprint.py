"""How each end of a song sounds, second by second (0.78): the neural music fingerprint of Araz, Serra and Bogdanov
("Enhancing Neural Audio Fingerprint Robustness to Audio Degradation for Music Identification", ISMIR 2025; their
triplet model, AGPL-3.0, https://github.com/raraz15/neural-music-fp). It's trained so that a second of a song sounds
the same to it whether clean or through a room and a phone, and different from any other second: two ends whose
seconds lie close sound alike where they meet.

- **What's read.** The first and last :data:`EDGE_SECONDS` of a song, at 8 kHz mono, cut into one-second segments every
  :data:`HOP_SECONDS`. Each is turned into the model's mel patch (:func:`mel_patch`: 256 bands from 160 Hz to 4 kHz,
  1024-sample Hann frames every 256 samples, centred, 33 frames; magnitude, in dB against the segment's own loudest,
  floored at -80 dB and scaled to -1..1, as the authors' Essentia front end does) and then a 128-number fingerprint of
  length one. A silent segment gets none.
- **What's kept.** Each end's fingerprints, averaged over :data:`WINDOW_SECONDS` windows every
  :data:`WINDOW_HOP_SECONDS` (:func:`windows`), rounded to 8 bits a number: about 27 windows, 3.5 KB, an end. The app's question, how well the end of one
  song meets the start of another, is answered by Siansa Beats (:func:`meet`): the best pair of windows, the outro's
  against the intro's, by cosine, and where each window starts, which is where the one song can leave and the other
  come in.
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
HOP_SECONDS = 0.5
EDGE_SECONDS = 30.0
WINDOW_SECONDS = 4.0
WINDOW_HOP_SECONDS = 1.0  # windows kept every second: close enough for a cue, and half the room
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


def windows(starts, prints, length=None):
    """Each :data:`WINDOW_SECONDS` window's start (seconds, from the end's start) and its fingerprint: the mean of its
    segments' fingerprints, of length one again; windows every :data:`WINDOW_HOP_SECONDS` whose segments were all
    heard."""
    starts = np.asarray(starts, dtype=np.float64)
    prints = np.asarray(prints, dtype=np.float32)
    if starts.size == 0:
        return [], np.zeros((0, SIZE), np.float32)
    span = int(round((WINDOW_SECONDS - SEGMENT / RATE) / HOP_SECONDS)) + 1  # segments a window holds
    at = {round(s / HOP_SECONDS): i for i, s in enumerate(starts)}
    last = int(round(starts.max() / HOP_SECONDS)) if length is None else int(round((length - WINDOW_SECONDS) / HOP_SECONDS))
    out_starts, out = [], []
    step = max(1, int(round(WINDOW_HOP_SECONDS / HOP_SECONDS)))
    for first in range(0, last - span + 2, step):
        rows = [at.get(first + k) for k in range(span)]
        if any(r is None for r in rows):
            continue
        mean = prints[rows].mean(axis=0)
        norm = np.linalg.norm(mean)
        if norm > 0:
            out_starts.append(round(first * HOP_SECONDS, 2))
            out.append(mean / norm)
    return out_starts, (np.stack(out).astype(np.float32) if out else np.zeros((0, SIZE), np.float32))


def pack(starts, vectors):
    """``{"starts": [...], "codes": bytes}``: each window's numbers rounded to 8 bits (-1..1 as -127..127)."""
    vectors = np.asarray(vectors, dtype=np.float32)
    codes = np.clip(np.rint(vectors * 127), -127, 127).astype(np.int8)
    return {"starts": [float(s) for s in starts], "codes": codes.tobytes()}


def unpack(packed):
    """``(starts, vectors)`` back from :func:`pack`, each of length one again."""
    if not packed or not packed.get("codes"):
        return [], np.zeros((0, SIZE), np.float32)
    vectors = np.frombuffer(packed["codes"], dtype=np.int8).astype(np.float32).reshape(-1, SIZE) / 127.0
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return list(packed.get("starts") or []), vectors / np.maximum(norms, 1e-9)


def meet(outro, intro):
    """How the end of one song (``outro``, packed) meets the start of another (``intro``): ``{"score", "out_s",
    "in_s"}``, the cosine of the best pair of windows and where each starts (seconds into that end), or ``None`` when
    either isn't known."""
    out_starts, out_vectors = unpack(outro)
    in_starts, in_vectors = unpack(intro)
    if not len(out_starts) or not len(in_starts):
        return None
    scores = out_vectors @ in_vectors.T
    i, j = np.unravel_index(int(np.argmax(scores)), scores.shape)
    return {"score": round(float(scores[i, j]), 3), "out_s": out_starts[i], "in_s": in_starts[j]}
