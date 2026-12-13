"""Essentia's emoMusic arousal and valence model (TensorFlow) as ONNX, for the image (Dockerfile, the "arousal"
stage). Its metadata says its input and output; the usual names are the fallback."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request

BASE = "https://essentia.upf.edu/models/classification-heads/emomusic/emomusic-msd-musicnn-2"


def fetch(address, to):
    for attempt in range(5):
        try:
            urllib.request.urlretrieve(address, to)
            return
        except OSError as e:
            print(f"download {attempt + 1} of {address} failed: {e}", flush=True)
    raise SystemExit(f"couldn't download {address}")


def main(out):
    # In a folder of its own that only this run can read or write, not under a name anyone could have made first. The
    # converter writes there too, so nothing typed on the command line is ever one of its arguments; the model is
    # then moved to where it was asked for (a tool run while the image is built: it writes where it's told).
    with tempfile.TemporaryDirectory() as folder:
        made = os.path.join(folder, "model.onnx")
        convert(os.path.join(folder, "model.pb"), os.path.join(folder, "model.json"), made)
        shutil.move(made, os.path.abspath(out))  # NOSONAR


def convert(graph, facts, out):
    fetch(BASE + ".pb", graph)
    fetch(BASE + ".json", facts)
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
