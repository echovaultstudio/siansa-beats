# <img src="beats/brand/siansa-beats-icon.svg" alt="" width="40" height="40" align="top"> Siansa Beats

**The companion for [Siansa](https://github.com/echovaultstudio/Siansa), the music app for Navidrome, Emby and
Jellyfin.** Siansa plays your music on your phone and TV. Siansa Beats is the complete package for everything smart
around it, in one Docker container on your own server: mixes made from your listening, DJ mixes on the beat, radios and
similar music, search by sound, genres, even volume and new music to discover. It's also your own scrobbler, with your
whole listening history.

It listens to every song in your library once, remembers what you play, and tells Siansa what it knows.

New here? Start with the app: **[get Siansa](https://siansa.app/#get)**, then add Siansa Beats beside your music server.

Your music server keeps doing what it does (your library, playback). Siansa Beats only reads it for its analysis and
never changes your files. Your listening stays home unless you connect Last.fm or ListenBrainz; Discover asks Deezer about artists by name.

> 💬 **The forum is open, and everyone is invited!** Ask a question, share an idea or show your setup at
> [forum.siansa.app](https://forum.siansa.app).

> 💬 **The forum is open, and everyone is invited!** Ask a question, share an idea or show your setup at
> [forum.siansa.app](https://forum.siansa.app).

**[Try the demo](https://siansa.app/beats-demo)**: Siansa Beats' own page in your browser, on made-up music. Nothing to
install, and nothing you change there is kept.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/your-sound.jpg" alt="Portal, Your Sound: the kinds of music you play most, a map of the songs you play most, and where your listening is heading"><br><sub><b>Your Sound</b>: your sides, a map of what you play, where you're heading</sub></td>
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

- **DJ mixes on the beat.** It finds every beat and bar of a song, so the app can mix one into the next.
- **Even volume and smooth crossfades**, from each song's loudness, its key, and how it starts and ends.
- **Music by how it sounds.** Similar songs, albums and artists, song radios, song paths, moods, and searching in your own
  words.
- **Genres** for the app's genre list and radios, from your files' tags and from the sound itself.
- **Your own scrobbler.** Turn on **Scrobble to Siansa Beats** in the app, and it keeps every play. [Other apps](docs/scrobbling.md)
  can send theirs too. It takes in exports of Koito, Last.fm and ListenBrainz, and can
  [send your listens on](docs/page.md#listening) to Last.fm and ListenBrainz.
- **Your listening history.** Your month, your profile, and a Time Machine of any month or year.
- **Your Sound.** The kinds of music you play most, a map of your songs, and where your listening is heading.
- **Mixes** made from what you play, for this part of the day and for your taste, each with a cover of its own. **On this
  day** brings back what you played a year ago.
- **Discover.** Artists like the ones you play, their new releases, and the albums you don't have yet. Deezer is asked
  about artists by name; your listening and your library stay home.
- **Backups** of your Siansa apps, [locked with your own password](docs/backups.md).
- **Other apps.** Any OpenSubsonic app can [sign in to Siansa Beats](docs/other-apps.md) and get its mixes and similar songs.

It reads Navidrome, Emby and Jellyfin, several servers and several users of one, and its analysis changes nothing on them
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

- **What you need:** Docker, about 3 GB of disk and about 4 GB of memory while it works. An NVIDIA GPU makes it many times
  faster; it isn't needed.
- **Images:** `ghcr.io/echovaultstudio/siansa-beats` (`:latest` for the CPU, `:cuda` for an NVIDIA GPU; `:dev` and
  `:dev-cuda` to try what's coming).
- **Everything else** (a GPU, TrueNAS, several servers and users, every page, the settings, the API, a forgotten
  password): [the guides](https://siansa.app/docs/beats).

## How it works, in short

| What | Worked out by |
|---|---|
| Beats, bars and tempo | [Beat This!](https://github.com/CPJKU/beat_this) |
| Loudness and fades | The broadcast standard (ITU-R BS.1770 / EBU R128); no AI model |
| Key | Albrecht–Shanahan key profiles on the notes' peaks; no AI model |
| Genres | Discogs-EffNet or MAEST (your choice, under Settings) |
| How songs sound, moods, search by words | MusiCNN and CLAP |

Siansa Beats runs all of these itself. Whose work they are: [credits](beats/README.md#credits).

Everything is kept in one SQLite file in the container's volume (`/data/beats.db`). A copy of it is made every day
([how to put one back](docs/backups.md#copies-of-the-database)).
Siansa Beats never changes your files, and nothing on your music server by itself. What you change in an app connected
through it, such as a playlist, goes on to your music server.

Nothing about you is sent to us, unless you switch on **Help improve Siansa Beats**. It then sends errors and slow answers,
without your music or names ([what is sent](docs/settings.md#help-improve-siansa-beats)).

## License

[GNU Affero General Public License v3.0](LICENSE).
