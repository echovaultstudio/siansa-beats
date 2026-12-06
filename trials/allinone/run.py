"""A try-out of the All-In-One music structure analyser (Kim & Nam, 2023; MIT) on about 50 songs (the owner, 6 Dec).

Not part of Siansa Beats: an image of its own, to see what the model makes of a library before anything is built on
it. It takes songs from a folder (``/music``), runs the model on each, one at a time, and writes to ``/out``:

- ``report.html``: every song's parts (intro, verse, chorus, break …) on a timeline, with its tempo, how long the
  model took and how much memory the container held at most. Open it in a browser.
- ``results.json``: the same as data, with each song's beats and downbeats.

A song already in ``results.json`` isn't done again, so a run that was stopped carries on where it was.

Settings (environment):

- ``TRACKS`` (50): how many songs, picked at random from the folder (``SEED`` picks the same ones again).
- ``GENRE``: only songs whose genre tag has one of these words, split by commas (``house,techno``); ``electronic``
  alone stands for every kind of electronic music (:data:`ELECTRONIC`). The folder is gone through in a random order
  and only until enough are found, so a big library isn't read whole.
- ``LIST``: a text file of paths, one a line (under ``/music`` or whole paths), to take those songs instead.
- ``MAX_MINUTES`` (15): longer songs are left out; ``0`` for no limit.
- ``ALLINONE_MODEL`` (``harmonix-all``, the eight models together; ``harmonix-fold0`` is one of them, much faster).
"""

import html
import json
import os
import random
import subprocess
import sys
import time

AUDIO = (".mp3", ".flac", ".m4a", ".ogg", ".opus", ".wav", ".aac", ".wma", ".aiff", ".aif")
LABELS = ("start", "intro", "verse", "chorus", "bridge", "break", "inst", "solo", "outro", "end")
# One colour a part, the same on every song; told apart by lightness too, and named under each bar.
COLOURS = {"start": "#3a3a40", "intro": "#4f8ef7", "verse": "#2bb5a8", "chorus": "#ffb547", "bridge": "#b78cff",
           "break": "#e5508f", "inst": "#7fd17f", "solo": "#f08a4b", "outro": "#6b7fd6", "end": "#3a3a40"}


def setting(environ, name, default):
    """``name`` from the environment as a number, or ``default`` when it isn't set or isn't a number."""
    try:
        return float((environ.get(name) or "").strip() or default)
    except ValueError:
        return float(default)


# What "electronic" stands for in GENRE: a genre tag with any of these words in it.
ELECTRONIC = ("electro", "house", "techno", "trance", "drum and bass", "drum & bass", "drum n bass", "dnb", "jungle",
              "dubstep", "edm", "dance", "garage", "breakbeat", "breaks", "hardstyle", "hardcore", "downtempo", "ambient",
              "idm", "synth", "bass", "club", "rave", "big beat", "trip hop", "trip-hop", "chillout", "psy", "electronica")


def genre_words(text):
    """The words GENRE asks for, in small letters: ``electronic`` alone is every kind of it."""
    words = [w.strip().lower() for w in (text or "").split(",") if w.strip()]
    out = []
    for word in words:
        out.extend(ELECTRONIC if word == "electronic" else (word,))
    return tuple(dict.fromkeys(out))


def genre_of(path):
    """The file's genre tag, in small letters ("" when it has none or can't be read), without decoding the song."""
    try:
        import mutagen

        tags = mutagen.File(path, easy=True)
        value = (tags or {}).get("genre") or []
        return " / ".join(value if isinstance(value, list) else [str(value)]).lower()
    except Exception:  # a file mutagen can't read: no genre known
        return ""


def pick_by_genre(songs, words, count, seed, genre=genre_of):
    """``count`` songs whose genre tag has one of ``words``, found by going through ``songs`` in a random order and
    stopping when there are enough: ``(picked, looked at)``."""
    songs = list(songs)
    random.Random(seed).shuffle(songs)
    picked, looked = [], 0
    for path in songs:
        if count > 0 and len(picked) >= count:
            break
        looked += 1
        tag = genre(path)
        if tag and any(word in tag for word in words):
            picked.append(path)
    return sorted(picked), looked


def songs_in(folder):
    """Every audio file under ``folder``, sorted, so the same seed picks the same songs."""
    found = []
    for where, _, names in os.walk(folder):
        for name in names:
            if name.lower().endswith(AUDIO) and not name.startswith("."):
                found.append(os.path.join(where, name))
    return sorted(found)


def listed(path, folder):
    """The songs a list file names: whole paths, or paths under ``folder``; empty lines and ``#`` lines left out."""
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            out.append(line if os.path.isabs(line) else os.path.join(folder, line))
    return out


def pick(songs, count, seed):
    """``count`` of ``songs`` at random (all of them when there aren't more), in the order they'll be worked on."""
    songs = list(songs)
    if count <= 0 or len(songs) <= count:
        return songs
    return sorted(random.Random(seed).sample(songs, int(count)))


def about(path):
    """``{"title", "artist", "seconds"}`` from the file's tags, by ffprobe; the file's name when it has none."""
    out = {"title": os.path.splitext(os.path.basename(path))[0], "artist": "", "seconds": None, "genre": genre_of(path)}
    try:
        done = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags=title,artist", "-of", "json", path],
            capture_output=True, timeout=60)
        data = json.loads(done.stdout or b"{}").get("format") or {}
        tags = {k.lower(): v for k, v in (data.get("tags") or {}).items()}
        out["title"] = tags.get("title") or out["title"]
        out["artist"] = tags.get("artist") or ""
        out["seconds"] = float(data["duration"]) if data.get("duration") else None
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return out


def held_mb(paths=("/sys/fs/cgroup/memory.peak", "/sys/fs/cgroup/memory/memory.max_usage_in_bytes")):
    """The most memory the container has held so far (MB), the models' own work in other processes included; where
    the system doesn't say, the most this process and those it started held."""
    for path in paths:
        try:
            with open(path, encoding="ascii") as f:
                return round(int(f.read().strip()) / (1024.0 * 1024.0))
        except (OSError, ValueError):
            continue
    try:
        import resource

        kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss + resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        return round(kb / 1024.0)
    except (ImportError, ValueError):
        return None


def clock(seconds):
    """``75.4`` as ``1:15``."""
    seconds = int(round(seconds or 0))
    return f"{seconds // 60}:{seconds % 60:02d}"


def median(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    half = len(values) // 2
    return values[half] if len(values) % 2 else (values[half - 1] + values[half]) / 2.0


def summary(rows):
    """What the run came to: songs done and failed, the time a song took and against its own length, memory."""
    done = [r for r in rows if not r.get("error")]
    rates = [r["took"] / r["seconds"] for r in done if r.get("seconds") and r.get("took") is not None]
    return {"songs": len(rows), "done": len(done), "failed": len(rows) - len(done),
            "median_took": median([r.get("took") for r in done]), "median_rate": median(rates),
            "slowest": max([r["took"] for r in done if r.get("took") is not None], default=None),
            "memory_mb": max([r["memory_mb"] for r in rows if r.get("memory_mb")], default=None)}


def timeline(row):
    """One song's parts as a bar: each part as wide as it is long, coloured and named."""
    segments = row.get("segments") or []
    total = max([s["end"] for s in segments], default=0) or row.get("seconds") or 1
    bars, names = [], []
    for s in segments:
        share = max(0.0, (s["end"] - s["start"]) / total * 100.0)
        label = html.escape(s["label"])
        colour = COLOURS.get(s["label"], "#888888")
        bars.append(f'<span class="part" style="width:{share:.3f}%;background:{colour}" '
                    f'title="{label} {clock(s["start"])}–{clock(s["end"])}">{label if share > 6 else ""}</span>')
        if s["label"] not in ("start", "end"):
            names.append(f'<span class="at"><b style="color:{colour}">{label}</b> {clock(s["start"])}</span>')
    return f'<div class="bar">{"".join(bars)}</div><div class="names">{" ".join(names)}</div>'


def report(rows, model, started=None):
    """The whole report as one page: no scripts and nothing fetched, so it opens from the folder as it is."""
    s = summary(rows)
    said = [f'{s["done"]} of {s["songs"]} songs done' + (f', {s["failed"]} failed' if s["failed"] else "")]
    if s["median_took"] is not None:
        said.append(f'a song took {s["median_took"]:.0f} s (the middle one; the slowest {s["slowest"]:.0f} s)')
    if s["median_rate"] is not None:
        said.append(f'{s["median_rate"] * 60:.0f} s of work for each minute of music')
    if s["memory_mb"]:
        said.append(f'the container held at most {s["memory_mb"] / 1024.0:.1f} GB')
    key = " ".join(f'<span class="at"><b style="color:{COLOURS[name]}">■</b> {name}</span>'
                   for name in LABELS if name not in ("start", "end"))
    songs = []
    for r in rows:
        name = html.escape((r.get("artist") + " – " if r.get("artist") else "") + (r.get("title") or r["path"]))
        if r.get("error"):
            songs.append(f'<section><h2>{name}</h2><p class="bad">Failed: {html.escape(r["error"])}</p>'
                         f'<p class="path">{html.escape(r["path"])}</p></section>')
            continue
        facts = ([html.escape(r["genre"])] if r.get("genre") else []) + [f'{clock(r.get("seconds"))} long', f'{r.get("bpm") or "?"} BPM', f'{len(r.get("beats") or [])} beats',
                 f'{len(r.get("downbeats") or [])} bars', f'took {r["took"]:.0f} s']
        if r.get("downbeats"):
            facts.append(f'first downbeat at {r["downbeats"][0]:.2f} s')
        songs.append(f'<section><h2>{name}</h2><p class="facts">{" · ".join(facts)}</p>{timeline(r)}'
                     f'<p class="path">{html.escape(r["path"])}</p></section>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>All-In-One try-out</title>
<style>
body{{margin:0;padding:24px 16px;background:#0a0a0b;color:#f4f4f5;font:15px/1.45 system-ui,sans-serif}}
main{{max-width:980px;margin:0 auto}}
h1{{font-size:26px;margin:0 0 6px}} h2{{font-size:16px;margin:0 0 4px}}
.sum{{color:#c9d6e8;margin:0 0 6px}} .key{{margin:0 0 20px;color:#d4d4d8}}
section{{background:#161618;border-radius:14px;padding:14px 16px;margin:0 0 12px}}
.facts{{margin:0 0 10px;color:#a1a1aa;font-size:13px}} .path{{margin:8px 0 0;color:#8b8b93;font-size:12px;word-break:break-all}}
.bar{{display:flex;height:30px;border-radius:8px;overflow:hidden;background:#0f0f11}}
.part{{display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;color:#0a0a0b;
border-right:1px solid #0a0a0b;box-sizing:border-box;overflow:hidden;white-space:nowrap}}
.names{{margin-top:8px;font-size:13px;color:#d4d4d8}} .at{{display:inline-block;margin-right:12px}}
.bad{{color:#ff9d8f;margin:0}}
</style></head><body><main>
<h1>All-In-One try-out</h1>
<p class="sum">Model {html.escape(model)} on {html.escape(where())}{" · " + html.escape(started) if started else ""} · {html.escape("; ".join(said))}.</p>
<p class="key">{key}</p>
{"".join(songs)}
</main></body></html>
"""


def analyse(path, model, work):
    """The model on one song: ``{"bpm", "beats", "downbeats", "segments"}``. Its stems and spectrograms are written
    under ``work`` and removed again by the model itself."""
    import allin1

    result = allin1.analyze(path, model=model, device="cpu" if not _cuda() else "cuda",
                            demix_dir=os.path.join(work, "demix"), spec_dir=os.path.join(work, "spec"),
                            keep_byproducts=False, multiprocess=False)
    return {"bpm": result.bpm, "beats": [round(float(b), 3) for b in result.beats],
            "downbeats": [round(float(d), 3) for d in result.downbeats],
            "segments": [{"start": round(float(s.start), 2), "end": round(float(s.end), 2), "label": s.label}
                         for s in result.segments]}


def _cuda():
    try:
        import torch

        return torch.cuda.is_available()
    except ImportError:
        return False


def where():
    """``the GPU (its name)`` or ``the CPU``: what the model runs on here."""
    try:
        import torch

        if torch.cuda.is_available():
            return f"the GPU ({torch.cuda.get_device_name(0)})"
    except Exception:  # no torch (the tests), or a GPU that can't be asked
        pass
    return "the CPU"


def save(out, rows, model, started):
    os.makedirs(out, exist_ok=True)
    for name, text in (("results.json", json.dumps({"model": model, "started": started, "summary": summary(rows),
                                                    "songs": rows}, indent=1)),
                       ("report.html", report(rows, model, started))):
        with open(os.path.join(out, name + ".part"), "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(os.path.join(out, name + ".part"), os.path.join(out, name))


def run(environ=None, analyse_song=analyse, say=print):
    environ = os.environ if environ is None else environ
    music, out = environ.get("MUSIC") or "/music", environ.get("OUT") or "/out"
    model = environ.get("ALLINONE_MODEL") or "harmonix-all"
    most = setting(environ, "MAX_MINUTES", 15) * 60.0
    started = time.strftime("%Y-%m-%d %H:%M")
    words = genre_words(environ.get("GENRE"))
    if environ.get("LIST"):
        songs = listed(environ["LIST"], music)
    elif words:
        everything = songs_in(music)
        songs, looked = pick_by_genre(everything, words, setting(environ, "TRACKS", 50), int(setting(environ, "SEED", 1)))
        say(f"Genre {environ.get('GENRE')}: {len(songs)} songs found in the first {looked} of {len(everything)} looked at")
    else:
        songs = pick(songs_in(music), setting(environ, "TRACKS", 50), int(setting(environ, "SEED", 1)))
    if not songs:
        say(f"No songs found under {music}: give the container your music folder as /music")
        return 1
    rows = []
    try:
        with open(os.path.join(out, "results.json"), encoding="utf-8") as f:
            kept = json.load(f)
        if kept.get("model") == model:
            rows = [r for r in kept.get("songs") or [] if not r.get("error")]
    except (OSError, ValueError):
        pass
    have = {r["path"] for r in rows}
    say(f"{len(songs)} songs, model {model}, on {where()}" + (f"; {len(have)} done before" if have else ""))
    for n, path in enumerate(songs, 1):
        if path in have:
            continue
        row = {"path": path, **about(path)}
        label = (row["artist"] + " – " if row["artist"] else "") + row["title"]
        if most and row["seconds"] and row["seconds"] > most:
            say(f"[{n}/{len(songs)}] {label}: left out, {row['seconds'] / 60:.0f} min long")
            continue
        began = time.monotonic()
        try:
            row.update(analyse_song(path, model, environ.get("WORK") or "/tmp/allinone"))
            row["took"] = round(time.monotonic() - began, 1)
            parts = ", ".join(f"{s['label']} {clock(s['start'])}" for s in row["segments"] if s["label"] not in ("start", "end"))
            say(f"[{n}/{len(songs)}] {label}: {row['bpm']} BPM in {row['took']:.0f} s · {parts}")
        except Exception as e:  # one song failing never stops the run
            row["error"] = f"{e.__class__.__name__}: {e}"[:400]
            row["took"] = round(time.monotonic() - began, 1)
            say(f"[{n}/{len(songs)}] {label}: failed, {row['error']}")
        row["memory_mb"] = held_mb()
        rows.append(row)
        save(out, rows, model, started)
    save(out, rows, model, started)
    s = summary(rows)
    say(f"Done: {s['done']} of {s['songs']} songs" + (f", {s['failed']} failed" if s["failed"] else "")
        + (f"; at most {s['memory_mb'] / 1024.0:.1f} GB of memory" if s["memory_mb"] else "")
        + f". Open {os.path.join(out, 'report.html')}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
