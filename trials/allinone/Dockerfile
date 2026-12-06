# A try-out of the All-In-One music structure analyser (Kim & Nam, 2023; MIT) on about 50 songs: see run.py.
# Not Siansa Beats' image: its own, with the model's own older PyTorch, so nothing here touches the service.
#
# The versions are the ones the model's attention layers (NATTEN 0.14.6) are published for: PyTorch 2.0.0 on
# Python 3.10, for the CPU. The model's weights and the stem separator's (Hybrid Transformer Demucs) are downloaded
# while the image is built, so a run needs no internet: only your music folder.
FROM python:3.10-slim-bookworm

LABEL org.opencontainers.image.source="https://github.com/echovaultstudio/siansa-beats" \
      org.opencontainers.image.description="A try-out of the All-In-One music structure analyser on a folder of songs" \
      org.opencontainers.image.licenses="AGPL-3.0-only"

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10 HF_HOME=/models/hf TORCH_HOME=/models/torch

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg git build-essential \
 && rm -rf /var/lib/apt/lists/*

# PyTorch from its own index, what it needs from PyPI (its index has no build tools). Held at this version for
# everything installed after it (the constraints file): the model's package would otherwise fetch today's PyTorch,
# which NATTEN, built against this one, can't load.
RUN printf 'torch==2.0.0+cpu\ntorchaudio==2.0.1+cpu\nnumpy==1.26.4\n' > /constraints.txt
ENV PIP_CONSTRAINT=/constraints.txt PIP_EXTRA_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN pip install torch==2.0.0+cpu torchaudio==2.0.1+cpu
# NATTEN, built here from its source on PyPI: the site with its ready-made builds has an expired certificate, and
# that isn't something to switch the check off for.
RUN pip install cmake==3.27.9 && pip install natten==0.14.6 && python -c "import natten; print('NATTEN', natten.__version__)"
# madmom's last release doesn't build on today's Python: its repository does. Built here against the numpy this
# PyTorch works with (its own build asks for numpy 2, which PyTorch 2.0 can't use), so without pip's build sandbox
# and with what it needs installed by hand.
RUN pip install numpy==1.26.4 "cython<3.1" setuptools wheel scipy mido \
 && pip install --no-build-isolation --no-deps git+https://github.com/CPJKU/madmom@27f032e8947204902c675e5e341a3faf5dc86dae \
 && python -c "import madmom; print('madmom', madmom.__version__)"
RUN pip install allin1==1.1.0 mutagen==1.47.0 \
 && python -c "import torch, natten, allin1; assert torch.__version__.startswith('2.0.0'), torch.__version__; print('torch', torch.__version__)"

# The weights, in the image: every fold of the model, and the stem separator.
RUN python -c "import allin1; from allin1.models.loaders import load_pretrained_model; load_pretrained_model('harmonix-all', device='cpu')" \
 && python -c "from demucs.pretrained import get_model; get_model('htdemucs')" \
 && du -sh /models

RUN useradd --uid 1000 --create-home trial && mkdir -p /out /tmp/allinone && chown -R trial /out /tmp/allinone /models
COPY run.py /app/run.py
USER trial
ENV HF_HUB_OFFLINE=1 MUSIC=/music OUT=/out
CMD ["python", "/app/run.py"]
