# <img src="brand/siansa-beats-icon.svg" alt="" width="40" height="40" align="top"> Siansa Beats

The service itself, for people who run it or work on it. New here? Start with [the front page](../README.md) or
[the guides](../docs/README.md).

It runs in its own container and reads your music servers; its analysis changes nothing on them. It analyses the songs, keeps the
listening history, makes the mixes, and tells the Siansa app what it knows.

| | |
|---|---|
| **Reads** | The libraries you choose on Navidrome, Emby and Jellyfin, on several servers and for several users. A song two servers have is analysed once. |
| **Finds** | Beats, bars and tempo, loudness and fades, the key, genres, how a song sounds, its moods and voices. See [what it finds](../docs/analysis.md). |
| **Makes** | Mixes with their covers, radios, and Discover's new artists and releases, from what it found and what you play. |
| **Keeps** | Every listen it's sent: by Siansa, with **Scrobble to Siansa Beats** on, and by [other apps](../docs/scrobbling.md) you set up. Also the apps' [backups](../docs/backups.md). One database, `/data/beats.db`, in the container's volume, with [a copy made every day](../docs/backups.md#copies-of-the-database). Each song is downloaded to `/data` while it's read, then deleted. |
| **Shows** | [Its own page](../docs/page.md) at port 8090. |

[What changed](CHANGELOG.md) has notes on each version and how things work inside.

## Set it up

One file on a Docker server, with nothing to fill in, then a **Get started** card on its page:
[Set up Siansa Beats](../docs/set-up.md).

## On TrueNAS with a GPU

[On TrueNAS, or with a graphics card](../docs/graphics-card.md).

## Use it

[The page, part by part](../docs/page.md). Each page has its own address (`#songs`, `#loudness` and so on), so Back and
bookmarks work.

### Several music servers, and several users of one

[Several music servers and users](../docs/servers.md).

### Other apps: Siansa Beats as an OpenSubsonic server

[Siansa Beats with other music apps](../docs/other-apps.md).

### Scrobbling from other apps (ListenBrainz)

[Scrobbling from other apps](../docs/scrobbling.md).

## Help improve Siansa Beats

[Help improve Siansa Beats: what is sent, and what never is](../docs/settings.md#help-improve-siansa-beats).

## Settings

[Settings of the container](../docs/settings.md#settings-of-the-container).

### Secrets

[How secrets are kept](../docs/settings.md#how-secrets-are-kept).

### Reaching it from outside your home

[Reaching it from outside your home](../docs/outside.md).

### Copies of the database

[Backups and copies](../docs/backups.md#copies-of-the-database).

### A forgotten password

[A forgotten password](../docs/settings.md#a-forgotten-password).

## The app's API (v1)

[The app's API](../docs/api.md#the-apps-api-v1).

## The page's API

[The page's API](../docs/api.md#the-pages-api).

## Test it

Each test file runs on its own, and none of these needs Docker or a model. They need Python 3.12, ffmpeg, Node.js (the
page's own tests are left out without it) and a few packages, in the versions CI uses (`.github/workflows/beats.yml`):

```
python3 -m pip install numpy==1.26.4 scipy==1.13.1 cryptography==51.0.1 pillow==13.0.0
cd beats
python3 -P tests/test_grid.py                       # one file
python3 -P tests/run_all.py                         # all of them
```

To see the page on a few made-up songs, with a stand-in for the model:

```
python3 tests/make_test_songs.py /tmp/songs         # needs ffmpeg
python3 tests/preview.py /tmp/songs                 # http://127.0.0.1:8090
```

GitHub Actions runs more on every change to the service (`beats/`) or to how it's checked (`.github/workflows/beats.yml`):

- **Real servers** (`tests/real_servers.py`): real Navidrome, Emby and Jellyfin with the same music, in their newest and
  their oldest supported releases.
- **Real models** (`tests/e2e.py`): both images are built, and songs of a known tempo go through the service. The steady
  dance songs must read within 1.5 % of it.

### The demo of the page

`demo/build.py` makes [the demo](https://siansa.app/beats-demo): the real page, with made-up music and no service behind it.
It runs the service for a moment on an invented library, records every answer the page can ask for, and writes the page
out with `demo/shim.js`, which answers from those.

    pip install --only-binary :all: -r demo/requirements.txt    # numpy, cryptography and Pillow, locked: no models
    python3 demo/build.py <out folder>      # beats-demo.html and its three scripts, as plain files
    python3 demo/build.py --serve 8091      # the made-up service itself, to look at

A new address in the page has to be taught to `demo/shim.js` and named in `ADDRESSES` (`demo/build.py`):
`tests/test_demo.py` fails until it's named there; that the shim answers it is yours to check.

## Building the image

`docker build beats` from the repository's folder. The models are downloaded while it builds. Beat This! comes from this
repository's release `models-1` first, then from its authors' host, and must have the SHA-256 written in the Dockerfile. The
**Model files** workflow, run by hand, makes that release.

## Credits

Siansa Beats is built on other people's work, each under its own licence:

- **Beats and bars:** Beat This! by Francesco Foscarin, Jan Schlüter and Gerhard Widmer (ISMIR 2024), MIT licence.
- **Genres:** Discogs-EffNet and MAEST by Pablo Alonso-Jiménez, Xavier Serra and Dmitry Bogdanov (MTG, Universitat
  Pompeu Fabra), from [Essentia's models](https://essentia.upf.edu/models.html), CC BY-NC-ND 4.0 and CC BY-NC-SA 4.0.
- **How energetic a song is:** Essentia's emoMusic model (MTG, UPF), CC BY-NC-SA 4.0.
- **How songs sound and moods:** MusiCNN by Jordi Pons and Xavier Serra (MTG, Universitat Pompeu Fabra), for each
  song's sound vector and its tags.
- **The search by words:** a distilled CLAP (Contrastive Language-Audio Pretraining) model, with concept models for
  the sliders that steer it.
- These two models, the mood centres (`beats/mood_centroids.json`), the concept catalogue
  (`beats/sound_concepts.json`) and the way they're used come from NeptuneHub's
  [AudioMuse-AI](https://github.com/NeptuneHub/AudioMuse-AI), under AGPL-3.0 as this repository. Siansa Beats runs
  them itself and is not affiliated with that project.
- **The letters on the mix covers:** Roboto by The Roboto Project Authors, cut down to the letters used
  (`beats/fonts`), under the SIL Open Font License 1.1.
- **The letters on the pages:** Poppins by The Poppins Project Authors, cut down to its Latin letters and given digits of
  one width (`brand/poppins.py`), under the SIL Open Font License 1.1 (`beats/fonts/OFL-poppins.txt`).
- **Where the vocals are:** Hybrid Demucs by Alexandre Défossez (Meta, 2021), the weights torchaudio publishes as
  `HDEMUCS_HIGH_MUSDB_PLUS` (trained on MUSDB-HQ and 150 more songs), MIT licence.
- **Genre descriptions:** Wikipedia (CC BY-SA), named and linked wherever one is shown.
