"""The neural music fingerprint of Araz, Serra and Bogdanov ("Enhancing Neural Audio Fingerprint Robustness to Audio
Degradation for Music Identification", ISMIR 2025; code https://github.com/raraz15/neural-music-fp, weights
https://doi.org/10.5281/zenodo.15719945, both AGPL-3.0) for the image (Dockerfile, the "fingerprint" stage).

Its TensorFlow checkpoint (the triplet model), checked against its hash, is written out as plain arrays (``.npz``,
float32, by the checkpoint's own names), which Siansa Beats runs with PyTorch (:mod:`beats.fingerprint`). With them go
a probe: random mel input and what the authors' own model, restored in TensorFlow at a fixed commit of their code,
makes of it, so Siansa Beats checks its own reading of the weights before it uses them.

    python fingerprint_model.py <neural-music-fp checkout> <out.npz>
"""

import hashlib
import os
import sys
import tempfile
import urllib.request
import zipfile

WEIGHTS = "https://zenodo.org/records/15719945/files/nmfp-triplet.zip?download=1"
WEIGHTS_SHA256 = "33e6059c0bf3ee3bc1df0479cefeb92dc85f4aa2a66833d430ce771aa0d7dceb"
BANDS, FRAMES, SIZE = 256, 33, 128
PREFIX, SUFFIX = "model/", "/.ATTRIBUTES/VARIABLE_VALUE"


def fetch(address, to):
    for attempt in range(5):
        try:
            urllib.request.urlretrieve(address, to)
            return
        except OSError as e:
            print(f"download {attempt + 1} of {address} failed: {e}", flush=True)
    raise SystemExit(f"couldn't download {address}")


def main(code, out):
    import numpy as np
    import tensorflow as tf
    import yaml

    sys.path.insert(0, code)
    from nmfp.model.utils import get_fingerprinter

    # In a folder of its own that only this run can read or write, not under a name anyone could have made first.
    with tempfile.TemporaryDirectory() as work:
        zipped = os.path.join(work, "nmfp-triplet.zip")
        fetch(WEIGHTS, zipped)
        with open(zipped, "rb") as f:
            found = hashlib.sha256(f.read()).hexdigest()
        if found != WEIGHTS_SHA256:
            raise SystemExit(f"the weights aren't the ones checked: sha256 {found}")
        with zipfile.ZipFile(zipped) as z:
            z.extractall(os.path.join(work, "nmfp"))
        folder = os.path.join(work, "nmfp", "nmfp-triplet")

        reader = tf.train.load_checkpoint(folder)
        arrays = {name[len(PREFIX):-len(SUFFIX)]: reader.get_tensor(name).astype(np.float32)
                  for name in reader.get_variable_to_shape_map()
                  if name.startswith(PREFIX) and name.endswith(SUFFIX) and "OPTIMIZER" not in name}

        with open(os.path.join(folder, "config.yaml"), encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        cfg["TRAIN"]["MIXED_PRECISION"] = False  # trained in mixed precision; its weights are float32
        model = get_fingerprinter(cfg, trainable=False)
        model(tf.zeros([1, BANDS, FRAMES, 1]))  # built at a known size, before its weights are put in
        tf.train.Checkpoint(model=model).restore(tf.train.latest_checkpoint(folder)).expect_partial()
        probe = np.random.default_rng(0).uniform(-1, 1, (4, BANDS, FRAMES, 1)).astype(np.float32)
        expected = model(tf.constant(probe)).numpy()
        if expected.shape != (4, SIZE):
            raise SystemExit(f"the fingerprint is {expected.shape}, not (4, {SIZE})")
        np.savez(out, probe=probe, probe_fingerprint=expected, **{f"w:{k}": v for k, v in arrays.items()})
        print(f"{len(arrays)} weight arrays, {sum(v.size for v in arrays.values()) / 1e6:.1f} M numbers", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
