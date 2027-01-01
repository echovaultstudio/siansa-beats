# Siansa Analysis: the AudioMuse-AI plugin for Siansa

A plugin for [AudioMuse-AI](https://github.com/NeptuneHub/AudioMuse-AI) that measures your songs for the Siansa app.

**It's no longer worked on and gets no fixes.** What's installed keeps working. [Siansa Beats](../../README.md) does all of
this and more for Navidrome, Emby and Jellyfin, and doesn't need AudioMuse-AI. It doesn't work with Lyrion or Plex.

## What it does

| Part | What Siansa gets from it |
|---|---|
| **Volume & fade profiles** | Each song's loudness, how it starts and ends, and its beats at each end: for even volume, crossfades and blends on the beat |
| **Similar albums & artists** | The ones that sound most alike, from AudioMuse-AI's own analysis |

A new song is measured right after AudioMuse-AI analyses it. Older songs are done a few at a time, every 15 minutes, and
songs you're about to play come first.

## Install

You need AudioMuse-AI 3.6.4 or later.

1. In AudioMuse-AI, open **Plugins › Repositories** and add
   `https://raw.githubusercontent.com/echovaultstudio/siansa-beats/main/manifest.json`
2. Install **Siansa Analysis** from the Catalog tab, and apply the restart.

Then connect the app: [AudioMuse-AI in Siansa](https://siansa.app/docs/beats-audiomuse).

## Settings

**Plugins › Siansa Analysis › Settings** shows how far each part is, and has buttons to measure or build now.

- **Measure all songs** does the whole library in one go. That reads every song in full, so it can take hours or days, and
  AudioMuse-AI starts no jobs of its own meanwhile. Set **Measure all runs** to rounds to leave it a gap.
- **Stop now** ends a run after the song it's on.
- **Beat grids** has its own progress, and lists the songs that failed, with why.

Older songs are fetched from Navidrome, Jellyfin, Emby or Lyrion. Plex songs are measured when AudioMuse-AI analyses them.

## For developers

The calls the app makes, and their answers, are in
[Siansa's API page](https://github.com/echovaultstudio/siansa/blob/main/docs/api.md#the-siansa-analysis-plugin). The versions
are in `plugin.json` and the zips AudioMuse-AI installs in `dist/`. A published zip never changes: installed copies check its
checksum.

The tests need NumPy, SciPy, PyAV and Flask:

```sh
pip install numpy scipy av flask
cd plugins/SiansaAnalysis && python3 -m unittest discover -s tests
```
