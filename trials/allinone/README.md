# All-In-One try-out

A test image, apart from Siansa Beats: it runs the
[All-In-One music structure analyser](https://github.com/mir-aidj/all-in-one) (Kim & Nam, 2023; MIT) on about 50
songs from a folder and writes a report of what it found. Nothing is sent anywhere, and your music is only read.

For each song the model gives its parts (intro, verse, chorus, bridge, break, inst, solo, outro), its tempo, beats and
downbeats. The report shows the parts on a timeline, how long each song took, and the most memory the container held:
the three things to judge it by before anything is built on it.

## Run it

```
docker run --rm \
  -v /path/to/your/music:/music:ro \
  -v /path/to/a/folder/for/the/report:/out \
  ghcr.io/echovaultstudio/siansa-beats:allinone-trial
```

Then open `report.html` from the report folder in a browser. The folder for the report must be writable by user
1000 (or add `--user 0`). The image is for the CPU; with every model of the eight together a song takes a while.
A run that's stopped carries on where it was when it's started again.

| Setting | Default | What it does |
|---|---|---|
| `TRACKS` | `50` | How many songs, picked at random from the folder. |
| `SEED` | `1` | Another number picks other songs. |
| `LIST` | | A text file of paths, one a line (under `/music`), to take those songs instead: `-e LIST=/out/songs.txt`. |
| `MAX_MINUTES` | `15` | Longer songs are left out; `0` for no limit. |
| `ALLINONE_MODEL` | `harmonix-all` | `harmonix-fold0` is one model of the eight: much faster, a little less sure. |

`results.json` beside the report has the same as data, with every beat and downbeat.

## What to look for

- **Are the parts right?** Play a few songs you know and check where the report says the chorus, the break and the
  outro start.
- **How long a song takes**, and against its own length (the report's first line).
- **Memory**: the most the container held. Siansa Beats' own models hold 2.5 to 3 GB.
