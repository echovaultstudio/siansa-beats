# Siansa Beats: Beat This! (CPJKU, 2024) for a test library from Navidrome, with a page to watch and compare it.
#
# Every pip install takes ready-made wheels only (--only-binary :all:), so no package runs a setup script of its own
# while the image is built, and every version is pinned exactly.
#
# Two builds from this file: the CPU one (the default) and, with --build-arg TORCH_INDEX=…/whl/cu126, the cuda one
# for an NVIDIA GPU (it also runs without one, on the CPU). The model's checkpoints are downloaded while the image is
# built and kept in /models, so the service itself needs no internet: only your music server.
# How energetic a song is (0.35): Essentia's emoMusic arousal model (MTG, UPF; CC BY-NC-SA 4.0), published as a
# TensorFlow file, made into ONNX here. TensorFlow is in this stage only: the image itself gets the one small file.
FROM python:3.11-slim-bookworm AS arousal
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10
RUN pip install --only-binary :all: tensorflow-cpu==2.15.1 tf2onnx==1.16.1 numpy==1.26.4
COPY arousal_model.py /tmp/arousal_model.py
RUN python /tmp/arousal_model.py /emomusic-msd-musicnn-2.onnx && ls -la /emomusic-msd-musicnn-2.onnx

# Each end's neural fingerprint (0.78): Araz, Serra and Bogdanov's model (ISMIR 2025; AGPL-3.0), published as a
# TensorFlow checkpoint with its code. Restored here with their code at a fixed commit and written out as plain arrays,
# with a probe of what their model makes of random input; the service runs it with PyTorch and checks the probe.
FROM python:3.11-slim-bookworm AS fingerprint
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10
ARG NMFP_COMMIT=52c6c6df61e3045c78b9009e3f26037c553a0fb0
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
 && git init -q /nmfp-code && git -C /nmfp-code fetch -q --depth 1 https://github.com/raraz15/neural-music-fp "$NMFP_COMMIT" \
 && git -C /nmfp-code checkout -q FETCH_HEAD
RUN pip install --only-binary :all: tensorflow-cpu==2.15.1 numpy==1.26.4 pyyaml==6.0.2
COPY fingerprint_model.py /tmp/fingerprint_model.py
RUN python /tmp/fingerprint_model.py /nmfp-code /nmfp-triplet.npz && ls -la /nmfp-triplet.npz

FROM python:3.12-slim-bookworm

LABEL org.opencontainers.image.source="https://github.com/echovaultstudio/siansa-beats" \
      org.opencontainers.image.description="Siansa Beats: Beat This! beat and downbeat tracking for a Navidrome playlist, with a page to compare it" \
      org.opencontainers.image.licenses="AGPL-3.0-only"

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

# torch for the CPU, or for CUDA 12.6 (NVIDIA driver 525 or newer on the host). 2.13.0 is the first without the known
# security problems of the 2.3.1 that Beat This! names; its CUDA 12.6 wheels still run on every card 2.3.1 did.
# torchaudio 2.11 is its last version, made to go with later torch versions (2.11.0: the one with CUDA 12.6 wheels).
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
# Downloads retry with a longer timeout: GitHub and the mirrors can be slow to answer from CI.
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10
RUN pip install --only-binary :all: --index-url "$TORCH_INDEX" torch==2.13.0 torchaudio==2.11.0 \
 && pip install --only-binary :all: numpy==1.26.4 einops==0.8.0 rotary-embedding-torch==0.6.4 soxr==0.3.7 tqdm==4.70.2 \
# cryptography: what Siansa Beats has to say to other servers is kept encrypted (beats/vault.py, 0.24.0).
# pillow: an animated cover's first frame, for the listening page (beats/art.py, 0.34.1).
 && pip install --only-binary :all: cryptography==51.0.1 tzdata==2026.6 pillow==13.0.0

# Beat This! itself: version 1.1.0, the authors' own wheel on PyPI, the very file pinned by its hash. Its code is the same,
# file for file, as their commit b95c8ab (28 May 2026) that this image took from GitHub until 0.101 (as a source archive,
# which pip had to build). Without its dependencies: they're the ones above, at Beat This!'s own versions.
RUN printf 'beat-this==1.1.0 --hash=sha256:3f2b2d1e027c6dac380bf80c71555e3c28a4036a7f1af20129a945915a72a645\n' > /tmp/beat-this.txt \
 && pip install --only-binary :all: --no-deps --require-hashes -r /tmp/beat-this.txt && rm /tmp/beat-this.txt \
 && python -c "import beat_this.inference; print('Beat This! 1.1.0 installed')"

# The checkpoints: final0 (the full model, the default) and small0 (smaller and faster, a little less exact).
# They're asked of this repository's own release first (a copy kept by .github/workflows/models.yml), then of the
# authors' host: a build stopped whenever that host didn't answer. Either way the file must be
# the one expected (its SHA-256), and must load.
ARG CHECKPOINTS="final0 small0"
ARG CHECKPOINT_SHA256="final0=8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331 small0=6074be2c4d490c5f6101fcc374a1ec72ae93456e23bb6019783b849f5dc7d47b"
RUN mkdir -p /models && for name in $CHECKPOINTS; do \
      want=""; for pair in $CHECKPOINT_SHA256; do [ "${pair%%=*}" = "$name" ] && want="${pair#*=}"; done; \
      ok=""; \
      for from in "https://github.com/echovaultstudio/siansa-beats/releases/download/models-1" \
                  "https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp"; do \
        for try in 1 2 3; do \
          python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
            "$from/${name}.ckpt" "/models/${name}.ckpt" \
            && [ -n "$want" ] && echo "$want  /models/${name}.ckpt" | sha256sum -c - \
            && { ok=yes; break; } || { echo "$name from $from: try $try failed"; rm -f "/models/${name}.ckpt"; sleep 10; }; \
        done; \
        [ -n "$ok" ] && break; \
      done; \
      [ -n "$ok" ] || { echo "$name.ckpt couldn't be downloaded from either place"; exit 1; }; \
      python -c "import sys, torch; torch.load(sys.argv[1], map_location='cpu'); print(sys.argv[1], 'loads')" \
        "/models/${name}.ckpt" || exit 1; \
    done

# The style model (each song's genre from its sound): Essentia's Discogs-EffNet (MTG, UPF; CC BY-NC-ND 4.0), as ONNX
# with any batch size, and its metadata (the 400 Discogs styles in its order). It runs on the CPU with ONNX Runtime.
# On a GPU it runs through PyTorch instead, converted with onnx2torch (checked below against ONNX Runtime).
# onnx2torch without its dependencies, so torch stays at the version above; torchvision (its converters import it)
# from the same index, matching torch 2.13.0.
# ml_dtypes and protobuf come with onnx: ml_dtypes from 0.6 on needs numpy 2, and everything here goes with 1.26.4.
RUN pip install --only-binary :all: onnxruntime==1.19.2 onnx==1.22.0 ml_dtypes==0.5.4 protobuf==7.37.1 numpy==1.26.4 \
 && pip install --only-binary :all: --index-url "$TORCH_INDEX" torchvision==0.28.0 \
 && pip install --only-binary :all: --no-deps onnx2torch==1.5.15 \
 && python -c "import torch, torchaudio, torchvision, onnx2torch; assert torch.__version__.startswith('2.13.0'), torch.__version__; print('torch', torch.__version__, 'torchvision', torchvision.__version__)"
ARG ESSENTIA_MODELS=https://essentia.upf.edu/models/feature-extractors/discogs-effnet
RUN for file in discogs-effnet-bsdynamic-1.onnx discogs-effnet-bs64-1.json; do \
      for try in 1 2 3 4 5; do \
        python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
          "${ESSENTIA_MODELS}/${file}" "/models/${file}" && break || { echo "download $try failed, trying again"; sleep 15; }; \
      done; \
    done \
 && printf '%s  /models/%s\n' a280825b334797cf677939db8cd5762c0392aedd0ca6415dbc1cd083f045e43c discogs-effnet-bsdynamic-1.onnx a35003202384735c33154e20264267f9941705218a7b93202b655a1d408d4ff6 discogs-effnet-bs64-1.json | sha256sum -c - \
 && python -c "import json, numpy, onnxruntime; \
s = onnxruntime.InferenceSession('/models/discogs-effnet-bsdynamic-1.onnx', providers=['CPUExecutionProvider']); \
print('inputs', [(i.name, i.shape) for i in s.get_inputs()], 'outputs', [(o.name, o.shape) for o in s.get_outputs()]); \
out = s.run(None, {s.get_inputs()[0].name: numpy.zeros((2, 128, 96), numpy.float32)}); \
labels = json.load(open('/models/discogs-effnet-bs64-1.json'))['classes']; \
assert any(o.shape == (2, len(labels)) for o in out), [o.shape for o in out]; print(len(labels), 'styles')" \
 && python -c "import numpy, torch, onnxruntime; from onnx2torch import convert; \
path = '/models/discogs-effnet-bsdynamic-1.onnx'; x = numpy.random.RandomState(0).rand(4, 128, 96).astype(numpy.float32) * 4; \
s = onnxruntime.InferenceSession(path, providers=['CPUExecutionProvider']); ref = s.run(None, {s.get_inputs()[0].name: x}); \
m = convert(path).eval(); out = m(torch.from_numpy(x)); out = out if isinstance(out, (list, tuple)) else (out,); \
diff = max(float(numpy.abs(a - b.detach().numpy()).max()) for a, b in zip(ref, out)); \
assert diff < 1e-3, diff; print('onnx2torch matches ONNX Runtime within', diff)"

# MAEST (0.39): the same group's 2023 transformer, the same 400 styles, markedly more accurate; the one to choose in
# Setup beyond electronic music. Essentia's ONNX (350 MB; CC BY-NC-SA 4.0, as EffNet), with its labels. Its scores
# are the output within 0 and 1 (its logits come too); checked here through onnx2torch for the GPU, as EffNet is.
ARG MAEST_MODELS=https://essentia.upf.edu/models/feature-extractors/maest
RUN for file in discogs-maest-30s-pw-1.onnx discogs-maest-30s-pw-1.json; do \
      for try in 1 2 3 4 5; do \
        python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
          "${MAEST_MODELS}/${file}" "/models/${file}" && break || { echo "download $try failed, trying again"; sleep 15; }; \
      done; \
    done \
 && printf '%s  /models/%s\n' f40d1511828c1842f1d387cb14d879ba9d5578478f9f4301dce3b8603d0b549e discogs-maest-30s-pw-1.onnx c515bcda704a4010aaef381c1214ee6c2384b38b505dae17846ff3802cb4796c discogs-maest-30s-pw-1.json | sha256sum -c - \
 && python -c "import json, numpy, onnxruntime, torch; from onnx2torch import convert; \
path = '/models/discogs-maest-30s-pw-1.onnx'; x = numpy.random.RandomState(0).rand(1, 1876, 96).astype(numpy.float32) * 4 - 2; \
s = onnxruntime.InferenceSession(path, providers=['CPUExecutionProvider']); ref = s.run(['activations'], {'melspectrogram': x})[0]; \
labels = json.load(open('/models/discogs-maest-30s-pw-1.json'))['classes']; effnet = json.load(open('/models/discogs-effnet-bs64-1.json'))['classes']; \
assert labels == effnet, 'MAEST and EffNet name different styles'; assert ref.shape == (1, 400), ref.shape; \
m = convert(path).eval(); out = m(torch.from_numpy(x)); out = out if isinstance(out, (list, tuple)) else (out,); \
act = next(o for o in out if tuple(o.shape) == (1, 400) and float(o.min()) >= 0 and float(o.max()) <= 1); \
diff = float(numpy.abs(ref - act.detach().numpy()).max()); assert diff < 1e-3, diff; print('MAEST: 400 styles, onnx2torch matches ONNX Runtime within', diff)"

# The search by words (0.26): AudioMuse-AI's own models, so a description lands among the songs as it does there.
# LAION CLAP's text tower as ONNX (500 MB) and the two small models its concept steering uses (a sparse autoencoder
# over CLAP's space), from AudioMuse-AI's releases; RoBERTa's tokenizer is in the repository (beats/roberta-tokenizer.json).
ARG AUDIOMUSE_MODELS=https://github.com/NeptuneHub/AudioMuse-AI/releases/download/v5.0.0-model
ARG AUDIOMUSE_SAE=https://github.com/NeptuneHub/AudioMuse-AI-SAE/releases/download/v1
RUN pip install --only-binary :all: tokenizers==0.20.3 \
 && for url in "${AUDIOMUSE_MODELS}/clap_text_model.onnx" "${AUDIOMUSE_SAE}/dclap_sae_k20_d1024_best_encoder.onnx" \
               "${AUDIOMUSE_SAE}/dclap_sae_k20_d1024_best_decoder.onnx"; do \
      for try in 1 2 3 4 5; do \
        python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
          "$url" "/models/$(basename "$url")" && break || { echo "download $try failed, trying again"; sleep 15; }; \
      done; \
      test -s "/models/$(basename "$url")"; \
    done \
 && printf '%s  /models/%s\n' 200d48f3905ff1f272af5006dd9851f94071a7dde4eafd9c07bc09c5ac65a714 clap_text_model.onnx d81723cc7d14566057e8b199f2bc4ea3ea1e2ca7a79529a40f3fcd5399f976f6 dclap_sae_k20_d1024_best_encoder.onnx 7b16ee06c79810664aea026e2b6d29b65db68d756d87bee88a855a1e2cffcbf6 dclap_sae_k20_d1024_best_decoder.onnx | sha256sum -c -

# How a song sounds, heard here (0.27): AudioMuse-AI's own models and its own recipe, so a new song needs no
# AudioMuse-AI and lands where AudioMuse-AI would have put it. MusiCNN (its embedding and its 50 tags) and the distilled
# CLAP audio model (AudioMuse-AI's DCLAP, AGPL-3.0), from AudioMuse-AI's releases; librosa makes the spectrograms, as
# in AudioMuse-AI, so they're the same to the last digit (numba's wheels go with numpy 1.26).
ARG AUDIOMUSE_DCLAP=https://github.com/NeptuneHub/AudioMuse-AI-DCLAP/releases/download/v1
# Everything librosa brings is pinned to versions that go with numpy 1.26.4 (0.27's first build let pip take the
# newest, which brought numpy 2 and broke soxr).
RUN pip install --only-binary :all: numpy==1.26.4 librosa==0.10.2.post1 soundfile==0.12.1 scipy==1.13.1 scikit-learn==1.5.2 \
      numba==0.60.0 llvmlite==0.43.0 soxr==0.3.7 \
 && python -c "import numpy, librosa, soxr; assert numpy.__version__ == '1.26.4', numpy.__version__; print('librosa', librosa.__version__)" \
 && for url in "${AUDIOMUSE_MODELS}/musicnn_embedding.onnx" "${AUDIOMUSE_MODELS}/musicnn_prediction.onnx" \
               "${AUDIOMUSE_DCLAP}/model_epoch_36.onnx" "${AUDIOMUSE_DCLAP}/model_epoch_36.onnx.data"; do \
      for try in 1 2 3 4 5; do \
        python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
          "$url" "/models/$(basename "$url")" && break || { echo "download $try failed, trying again"; sleep 15; }; \
      done; \
      test -s "/models/$(basename "$url")"; \
    done \
 && printf '%s  /models/%s\n' a48ad887950a557aefbb4dcddf58ad4802213ff5fc6fb51eda3507cd797bb9b0 musicnn_embedding.onnx 0d4e78dd43c610aec88c099e41f4a8969797da5ac2612ea6ca21faa9e1a428f3 musicnn_prediction.onnx 17860403f8fc90aff8ac0632a0741eb5e58d8c0b0ad2fce5ced967274b0ea971 model_epoch_36.onnx 2a735b23c2aad7b12d9ffc85334cebcc659c07696d2ff60e2e378da28b6df657 model_epoch_36.onnx.data | sha256sum -c -

# Sung or not, whose voice, moods, danceable (0.51): eleven of Essentia's small classifiers (MTG, UPF; CC BY-NC-SA 4.0;
# 82 KB each, already ONNX, pinned here) that read the MusiCNN vector kept for every song (beats/traits.py).
ARG ESSENTIA_HEADS=https://essentia.upf.edu/models/classification-heads
ARG TRAIT_SHA256="voice_instrumental/voice_instrumental-msd-musicnn-1.onnx=dd054410fa4f9fcb0086b4223a9a5c66dd098c5d4cef485c03af0b0500443b73 \
    gender/gender-msd-musicnn-1.onnx=6149f3cc61a3625acb2577b89dcca39a2b912925945819f31dadfe2be7cc42e9 \
    mood_acoustic/mood_acoustic-msd-musicnn-1.onnx=9be58be7362d67ad685b84586ad5e7cf6f0144ae76335584f26e8beadd3a973f \
    mood_aggressive/mood_aggressive-msd-musicnn-1.onnx=28121d76b36549584f99d3ab2f2ea11561dd5a2617ae15c2d83b9a4cd96ae9a8 \
    mood_electronic/mood_electronic-msd-musicnn-1.onnx=7897d6782608e4dd271812850bd88a4af5f23111b04ba923ddf9c7a36ce8ac34 \
    mood_happy/mood_happy-msd-musicnn-1.onnx=250db7b11d058af80c13cec62f3b2e3712cd241d9a07c5a2f42239fe4362d9ac \
    mood_party/mood_party-msd-musicnn-1.onnx=7c241f230d8ac259de3a4763bdd60673977ffc2459478e355858eaa3731b42d2 \
    mood_relaxed/mood_relaxed-msd-musicnn-1.onnx=0f80db5cbbb4913687875a03174d734f49acdcce02b7247aaeade8463d18e04a \
    mood_sad/mood_sad-msd-musicnn-1.onnx=3861d5611dcaad31f1377875a58b92d9673486cbc2776ad4e3194462a751a894 \
    danceability/danceability-msd-musicnn-1.onnx=c38f0d428bc02dfec79b50dbe6044c5371fe766340b9f6c1b43e1c5b0d5ef278 \
    moods_mirex/moods_mirex-msd-musicnn-1.onnx=7415f08c509cbb569616b4f5d72c6f5181f82ef5a137cbccf5283b8868edcd4b"
RUN for pair in $TRAIT_SHA256; do \
      file="${pair%%=*}"; want="${pair#*=}"; to="/models/$(basename "$file")"; ok=""; \
      for try in 1 2 3 4 5; do \
        python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" "${ESSENTIA_HEADS}/${file}" "$to" \
          && echo "$want  $to" | sha256sum -c - && { ok=yes; break; } || { echo "download $try failed, trying again"; rm -f "$to"; sleep 15; }; \
      done; \
      [ -n "$ok" ] || { echo "$file couldn't be downloaded"; exit 1; }; \
    done

# Vocal separation (0.60, beats.vocals): Hybrid Demucs, Meta's weights (MIT) as torchaudio publishes them
# (HDEMUCS_HIGH_MUSDB_PLUS), through the torchaudio Beat This! already brings. Must load into the model.
RUN for try in 1 2 3 4 5; do \
      python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
        "https://download.pytorch.org/torchaudio/models/hdemucs_high_trained.pt" /models/hdemucs_high_trained.pt \
        && break || { echo "download $try failed, trying again"; rm -f /models/hdemucs_high_trained.pt; sleep 15; }; \
    done \
 && echo "a004b2790d73ffeaa535db458a1a79b539dfdbafbccc31f275d07e632ebd7816  /models/hdemucs_high_trained.pt" | sha256sum -c - \
 && python -c "import torch, hashlib; from torchaudio.models import hdemucs_high; \
m = hdemucs_high(sources=['drums', 'bass', 'other', 'vocals']); m.load_state_dict(torch.load('/models/hdemucs_high_trained.pt', map_location='cpu', weights_only=True)); \
print('vocal separation model loads:', sum(p.numel() for p in m.parameters()), 'parameters, sha256', hashlib.sha256(open('/models/hdemucs_high_trained.pt', 'rb').read()).hexdigest())"

# Everything that doesn't change with Beats' own code comes before it, so an update is the layers from here on only.
COPY --from=arousal /emomusic-msd-musicnn-2.onnx /models/emomusic-msd-musicnn-2.onnx
COPY --from=fingerprint /nmfp-triplet.npz /models/nmfp-triplet.npz
RUN useradd --uid 1000 --create-home beats && mkdir -p /data && chown beats /data

WORKDIR /app
COPY beats/ /app/beats/
# A song heard for real: a made-up one, read through librosa and through ffmpeg, twice the same.
RUN ffmpeg -v error -f lavfi -i "sine=frequency=220:duration=14,aformat=channel_layouts=stereo" -f lavfi -i "anoisesrc=d=14:c=pink:a=0.2" \
      -filter_complex amix=inputs=2 -ar 44100 /tmp/heard.flac \
 && python -c "import numpy; from beats.hear import Hearer; from beats.words import Words; \
h = Hearer('/models', Words('/models')); assert h.available; a = h('/tmp/heard.flac'); b = h('/tmp/heard.flac'); \
assert len(a['musicnn']) == 800 and len(a['clap']) == 2048, (len(a['musicnn']), len(a['clap'])); \
assert a['musicnn'] == b['musicnn'] and a['clap'] == b['clap']; \
c = numpy.frombuffer(a['clap'], numpy.float32); assert abs(float(numpy.linalg.norm(c)) - 1) < 1e-4; \
assert a['moods'].count(':') == 5 and a['other'].startswith('danceable:0.') and 0 < a['energy'] < 1, a; \
print('heard:', a['moods'], '|', a['other'], '| energy', round(a['energy'], 3), '| models loaded in', h.load_seconds, 's')" \
 && rm /tmp/heard.flac
# The fingerprint model for real (0.78): its reading of the weights matches the authors' model on the probe, and a
# made-up song's end gets its windows.
RUN python -c "import numpy; from beats import fingerprint as fp; m = fp.Fingerprinter('/models', 'cpu'); m.load(); \
t = numpy.arange(40 * fp.RATE) / fp.RATE; x = (0.3 * numpy.sin(2 * numpy.pi * 330 * t)).astype(numpy.float32); \
s = fp.song_map(m, x); st, v, e, p = fp.unpack(s); assert s['count'] == 13 and v.shape == (13, 128), (s['count'], v.shape); \
assert abs(float(numpy.linalg.norm(v[0])) - 1) < 0.02 and e.max() == 0, (numpy.linalg.norm(v[0]), e); \
print('song map:', s['count'], 'windows of', v.shape[1], '| percussive', round(float(p.mean()), 2))"
# The text model for real: words that mean alike land together, and steering moves a query towards its concept.
RUN python -c "import numpy; from beats.words import Words; w = Words('/models'); assert w.available and w.steers; \
a, b, c = w.embed('calm quiet soft piano'), w.embed('gentle peaceful piano music'), w.embed('aggressive heavy metal'); \
assert abs(float(numpy.linalg.norm(a)) - 1) < 1e-4 and a.shape == (512,), a.shape; \
assert float(a @ b) > float(a @ c) + 0.2, (float(a @ b), float(a @ c)); \
terms, problems = w.terms([{'term': 'piano', 'direction': 'more'}]); assert terms and not problems, problems; \
q, p = w.embed('electronic music'), w.embed('solo piano'); s = w.steer(q, terms); \
assert float(s @ p) > float(q @ p), (float(s @ p), float(q @ p)); \
print('text model ok: alike', round(float(a @ b), 3), 'unlike', round(float(a @ c), 3), 'steered towards piano', round(float(s @ p) - float(q @ p), 3), 'in', w.load_seconds, 's')"
RUN python -c "import torch, beat_this.inference, beats.server; print('imports ok, torch', torch.__version__, 'cuda', torch.version.cuda)" \
 && python -c "import numpy, beats.style as s; m = s.StyleModel('/models'); assert m.available; \
r = m(numpy.zeros(16000 * 5, numpy.float32)); assert len(r) == 400 and 0 <= r[0][1] <= 1, r[:3]; print('style model ok:', r[0])"

# The vocal separation for real: a made-up song with a "voice" (a sung vowel's harmonics, coming and going) over a beat.
RUN python -c "import numpy; from beats.vocals import Separator, activity, RATE; s = Separator('/models'); assert s.available; \
t = numpy.arange(RATE * 12) / RATE; kick = numpy.sin(2 * numpy.pi * 55 * t) * (numpy.mod(t, 0.5) < 0.08); \
voice = sum(numpy.sin(2 * numpy.pi * 220 * k * t) / k for k in range(1, 8)) * (numpy.mod(t, 4) < 2) * 0.2; \
x = numpy.stack([kick + voice, kick + voice]).astype(numpy.float32) * 0.5; v, m = s.vocals(x); \
assert v.shape == m.shape and len(v) == 120 and numpy.all(numpy.isfinite(v)), (v.shape, m.shape); \
print('vocal separation ok: loaded in', s.load_seconds, 's, sung frames', int(activity(v, m).sum()), 'of', len(v))"

# The arousal model for real: any number of songs at once, the same answer each time, each about 1 to 9.
RUN python -c "import numpy, tempfile, os; from beats.store import Store; from beats.drive import Arousal; \
a = Arousal('/models', Store(os.path.join(tempfile.mkdtemp(), 'beats.db'))); assert a.available; \
v = numpy.random.default_rng(1).normal(0, 1, (5, 200)).astype(numpy.float32); one, again, single = a.score(v), a.score(v), a.score(v[:1]); \
assert one.shape == (5,) and numpy.allclose(one, again) and abs(float(single[0]) - float(one[0])) < 1e-4, (one, single); \
assert numpy.all(numpy.isfinite(one)), one; print('arousal model ok:', numpy.round(one, 3), os.path.getsize('/models/emomusic-msd-musicnn-2.onnx'), 'bytes')"

# The trait models for real: a share from 0 to 1 for each song and trait, the same each time; MIREX's add up to 1.
RUN python -c "import numpy, tempfile, os; from beats.store import Store; from beats.traits import Traits, TRAITS, MIREX; \
t = Traits('/models', Store(os.path.join(tempfile.mkdtemp(), 'beats.db'))); assert t.available; \
x = numpy.random.default_rng(1).normal(0, 1, (5, 200)).astype(numpy.float32); a, b = t.score(x), t.score(x); \
assert set(a) == set(TRAITS) and all(a[n].shape == (5,) and numpy.allclose(a[n], b[n]) and float(a[n].min()) >= 0 and float(a[n].max()) <= 1 for n in TRAITS), a; \
assert numpy.allclose(sum(a[m] for m in MIREX), 1, atol=1e-3); print('trait models ok:', {n: round(float(a[n][0]), 3) for n in TRAITS})"

USER beats
# As the service runs it: the model converted for the GPU, from read-only /models (0.17.0 wrote a temporary file there).
RUN python -c "import onnx; from onnx2torch import convert; \
convert(onnx.load('/models/discogs-effnet-bsdynamic-1.onnx')); print('converts as the service user')"
# NVIDIA's container toolkit gives a GPU to containers that ask with these (harmless without one).
# MALLOC_ARENA_MAX: two pools of memory for the C library, not one a thread: freed memory goes back to the system
# instead of staying with whichever thread had it (beats/memory.py, 0.34).
ENV DATA_DIR=/data MODELS_DIR=/models PORT=8090 NVIDIA_VISIBLE_DEVICES=all NVIDIA_DRIVER_CAPABILITIES=compute,utility \
    MALLOC_ARENA_MAX=2
VOLUME /data
EXPOSE 8090

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/api/health', timeout=4)"

CMD ["python", "-m", "beats.server"]
