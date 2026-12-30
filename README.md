# <img src="beats/brand/siansa-beats-icon.svg" alt="" width="40" height="40" align="top"> Siansa Beats

**The companion for [Siansa](https://github.com/echovaultstudio/Siansa), the music app for Navidrome, Emby and
Jellyfin.** Siansa plays your music on your phone and TV. Siansa Beats is made for it, and runs on your own server: one
Docker container that listens to every song in your library once and tells Siansa what it heard. The app's DJ mixes,
even volume, genres, radios and similar music come from that. It also keeps your listening history, and makes mixes
from it.

New here? Start with the app: **[get Siansa](https://siansa.app/#get)**, then add Siansa Beats beside your music server.

Your music server keeps doing what it does (your library, playback). Nothing leaves your home, and nothing is ever
changed on the server or in your files.

**[Try the demo](https://siansa.app/beats-demo)**: Siansa Beats' own page in your browser, on made-up music. Nothing to
install, and nothing you change there is kept.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/your-sound.jpg" alt="Portal, Your Sound: the kinds of music you play most, a map of every song you played, and where your listening is heading"><br><sub><b>Your Sound</b>: your sides, a map of what you play, where you're heading</sub></td>
<td width="50%"><img src="docs/screenshots/mixes.jpg" alt="Mixes for the evening and Made for you, each mix with a cover Siansa Beats drew for it"><br><sub><b>Mixes</b> from your listening, each with a cover of its own</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/time-machine.jpg" alt="The Time Machine on one month: its plays, hours, artists and albums, and a chart of each day"><br><sub><b>Time Machine</b>: any month or year you played</sub></td>
<td><img src="docs/screenshots/listening.jpg" alt="Listening: this month so far, with its plays, top artists and songs"><br><sub><b>Listening</b>: this month, and your profile</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/discover.jpg" alt="Discover: artists like the ones you play, with new releases and missing albums beside them"><br><sub><b>Discover</b>: music you don't have yet</sub></td>
<td><img src="docs/screenshots/overview.jpg" alt="Overview: beats, loudness and key, genres, sound, voice and mood, each done for every song"><br><sub><b>Overview</b>: how far it is with your library</sub></td>
</tr>
</table>

<sub>The pictures are of the demo: every artist, album and song in them is made up.</sub>

> ⭐ **Like Siansa Beats? A star helps others find it.** It takes one click, at the top of this page. Ideas and problems
> are just as welcome, in the [issues](https://github.com/echovaultstudio/siansa-beats/issues). Thank you!

## What it does

- **Beats and bars.** Every beat and downbeat of each song ([Beat This!](https://github.com/CPJKU/beat_this)),
  so the app can mix one song into the next on the beat (DJ mixes), and each song's tempo.
- **Loudness, fades and key.** How loud each song is (EBU R128) for levelling, how it starts and ends for smooth
  crossfades, and its key for mixing.
- **How songs sound.** Similar songs, albums and artists, song paths, blends, mood radios, "your sound", and
  finding music by describing it in words (vibes and their sliders, sound cards). Siansa Beats hears every song
  itself, with MusiCNN for each song's sound and a distilled CLAP for the search by words (see the
  [credits](beats/README.md#credits)); it needs no other service.
- **Genres from the sound.** Each song's genres from what it sounds like (400 styles, from Progressive Trance to
  Boom Bap), for the app's genre list, genre pages and genre radios, with a short description of each genre.
- **Voices and moods.** Whether a song is sung or instrumental, by a woman or a man, how it feels (happy, sad,
  relaxed, party). Switch on Find vocals and it also finds where in each song the singing is, so a DJ blend never
  lays two voices over each other.
- **Your listening history.** Siansa sends it your listens ("Scrobble to Siansa Beats"); its page has your
  month, your profile, and a Time Machine of any month or year: top songs, artists and albums, hours, when you listen,
  records. It takes in exports of Koito, Last.fm and ListenBrainz, and can send your listens on to Last.fm
  and ListenBrainz.
- **Your Sound.** The kinds of music you play most as your sides, a sound map with a dot for every song you played, and
  where your listening is heading, with a mix to take you there.
- **Mixes from your listening.** For now, Made for you and More of you, made from what you play, the part of the day
  and whether it's dark outside. **On this day** brings back what you played a year ago and last month. Each gets a
  cover Siansa Beats draws from its own album covers and artist pictures. They show on Siansa's Home, on the phone and on
  the TV.
- **Discover.** Once a night it works out artists like the ones you play most, their new releases and the albums of
  theirs you don't have. Deezer is asked about artists by name, and after that only by its own ids; your listening and
  your library stay home.
- **A key for each phone and TV.** Add a phone with one button in the app, and a TV when you set it up from the
  phone. Each gets a key of its own, which you can take away again on the page.
- **Other apps.** Any OpenSubsonic app can sign in to Siansa Beats instead of the music server and get the same
  library with Siansa Beats' similar songs, song paths and mixes
  ([how](beats/README.md#other-apps-siansa-beats-as-an-opensubsonic-server)).
- **Yours alone.** What goes wrong stays with you too, unless you switch on Help improve Siansa Beats: it then tells its
  makers about errors, slow answers and bad blends, without your music or names
  ([what is sent](beats/README.md#help-improve-siansa-beats)).
- **Housekeeping.** Songs removed from the server are forgotten; new ones are analysed as they arrive.

It reads Navidrome, Emby and Jellyfin, several servers and several users of one, without changing anything on them
or in your music files. It runs on a CPU or an NVIDIA GPU, and everything is set up on its own web page (port 8090).

## Quick start

One file on a Docker server, with nothing to fill in:

```
mkdir -p ~/siansa-beats && cd ~/siansa-beats
curl -fsSLO https://raw.githubusercontent.com/echovaultstudio/siansa-beats/main/beats/docker-compose.yml
docker compose up -d
```

Then open `http://<the server>:8090`. The page's **Get started** card walks through the rest: add your music server,
choose the libraries to analyse, and connect the Siansa app (Settings › Services › Siansa Beats).

- **What you need:** Docker, about 3 GB of disk, 2–3 GB of memory while it works. An NVIDIA GPU makes it many times
  faster; it isn't needed.
- **Images:** `ghcr.io/echovaultstudio/siansa-beats` (`:latest` for the CPU, `:cuda` for an NVIDIA GPU; `:dev` and
  `:dev-cuda` to try what's coming).
- **Everything else** (a GPU, TrueNAS, several servers and users, every page, the settings, the API, a forgotten
  password): [`beats/README.md`](beats/README.md).

## How it works, in short

| What | Worked out by |
|---|---|
| Beats, bars and tempo | [Beat This!](https://github.com/CPJKU/beat_this) |
| Loudness and fades | The broadcast standard (ITU-R BS.1770 / EBU R128); no AI model |
| Key | Albrecht–Shanahan key profiles on the notes' peaks; no AI model |
| Genres | Discogs-EffNet or MAEST (your choice, under Settings) |
| How songs sound, moods, search by words | MusiCNN and CLAP |

Everything is kept in one SQLite file in the container's volume (`/data/beats.db`). A copy of it is made every day
([how to put one back](beats/README.md#copies-of-the-database)).
Nothing is ever written to your music server or your files.

## Good to know

- **Siansa never needs it.** The app plays from a music server alone; Siansa Beats adds DJ mixes, similar music,
  genres from the sound, mixes and the listening history.
- **In the app:** [Siansa's page about Siansa Beats](https://github.com/echovaultstudio/Siansa/blob/main/docs/siansa-beats.md).
- **On the web:** [siansa.app/beats](https://siansa.app/beats).

## License

[GNU Affero General Public License v3.0](LICENSE).
