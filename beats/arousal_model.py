"""Essentia's emoMusic arousal and valence model (TensorFlow) as ONNX, for the image (Dockerfile, the "arousal"
stage). Its metadata says its input and output; the usual names are the fallback."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request

BASE = "https://essentia.upf.edu/models/classification-heads/emomusic/emomusic-msd-musicnn-2"
# The files expected (SHA-256): a download that differs stops the build.
SHA256 = {".pb": "fcfb486510213b35e0a691975325f58170f648ad4a02d749bce790da13ded43b",
          ".json": "fe393417b709080582201f15624460882702d596b534344d00f7a256db87c5a8"}


def fetch(address, to, sha256):
    for attempt in range(5):
        try:
            urllib.request.urlretrieve(address, to)
            break
        except OSError as e:
            print(f"download {attempt + 1} of {address} failed: {e}", flush=True)
    else:
        raise SystemExit(f"couldn't download {address}")
    with open(to, "rb") as f:
        found = hashlib.sha256(f.read()).hexdigest()
    if found != sha256:
        raise SystemExit(f"{address} isn't the file checked: sha256 {found}")


def main(out):
    # In a folder of its own that only this run can read or write, not under a name anyone could have made first. The
    # converter writes there too, so nothing typed on the command line is ever one of its arguments; the model is
    # then moved to where it was asked for (a tool run while the image is built: it writes where it's told).
    with tempfile.TemporaryDirectory() as folder:
        made = os.path.join(folder, "model.onnx")
        convert(os.path.join(folder, "model.pb"), os.path.join(folder, "model.json"), made)
        shutil.move(made, os.path.abspath(out))  # NOSONAR


def convert(graph, facts, out):
    fetch(BASE + ".pb", graph, SHA256[".pb"])
    fetch(BASE + ".json", facts, SHA256[".json"])
    with open(facts, encoding="utf-8") as f:
        schema = json.load(f).get("schema") or {}
    inputs = [i["name"] for i in schema.get("inputs") or []] or ["model/Placeholder"]
    outputs = [o["name"] for o in schema.get("outputs") or [] if o.get("output_purpose", "predictions") == "predictions"] \
        or ["model/Identity"]
    print("inputs", inputs, "outputs", outputs, flush=True)
    subprocess.run([sys.executable, "-m", "tf2onnx.convert", "--graphdef", graph, "--inputs", f"{inputs[0]}:0",
                    "--outputs", f"{outputs[0]}:0", "--opset", "13", "--output", out], check=True)


if __name__ == "__main__":
    main(sys.argv[1])
