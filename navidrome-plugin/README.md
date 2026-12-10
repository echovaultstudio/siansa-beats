# Siansa Beats for Navidrome

A Navidrome plugin: Navidrome asks Siansa Beats which songs sound alike. Every app that plays from your Navidrome
then gets Siansa Beats' answers, signed in to Navidrome as it is now.

| An app asks Navidrome for | It gets |
|---|---|
| Instant Mix, a song's radio (`getSimilarSongs`) | Songs that sound like that song |
| An artist's radio (`getSimilarSongs2`) | Songs of the artists who sound like that one, and songs like those |
| Similar artists (`getArtistInfo2`) | Artists who sound like that one |
| `getSonicSimilarTracks`, `findSonicPath` (OpenSubsonic's `sonicSimilarity`, which Navidrome offers once the plugin is on) | Songs that sound like one, with how alike; a path of songs from one to another |

A song or an artist Siansa Beats hasn't heard yet is answered by Navidrome's next agent, as before.

This is one of two ways for other apps to use Siansa Beats. The other needs no plugin: the app signs in to Siansa
Beats itself ([Other apps](../beats/README.md#other-apps-siansa-beats-as-an-opensubsonic-server)), which also gives it
your mixes as playlists. Use this one when you'd rather keep your apps signed in to Navidrome.

## Install

**Download:** [siansabeats.ndp](https://github.com/echovaultstudio/siansa-beats/raw/main/dist/siansabeats.ndp) (the link is in [DOWNLOAD.txt](DOWNLOAD.txt) too).

You need Navidrome 0.64 or later and a running Siansa Beats that has analysed your Navidrome's songs.

1. **Switch plugins on in Navidrome**, and put Siansa Beats first among its agents. With Docker Compose:

   ```
   environment:
     - ND_PLUGINS_ENABLED=true
     - ND_AGENTS=siansabeats,lastfm,deezer
   ```

   (Keep the agents you had after `siansabeats`. Without it in `ND_AGENTS`, Instant Mix and the radios stay as they
   were.)
2. **Put the plugin in Navidrome's plugins folder** (`plugins` in its data folder, unless `ND_PLUGINS_FOLDER` says
   otherwise): [`siansabeats.ndp`](../dist/siansabeats.ndp). Keep that file name: Navidrome names a plugin by its
   file, and `ND_AGENTS` must say the same name (a file called `siansabeats-1.0.0.ndp` is the agent
   `siansabeats-1.0.0`). Restart Navidrome; its log then says `Loaded plugin … plugin=siansabeats`.
3. **In Navidrome, open Plugins** (in the menu at the top right) and then **Siansa Beats**. Enter:
   - **Siansa Beats' address**, as its page shows under Setup (`http://<the server>:8090`). Navidrome must be able
     to reach it.
   - **Key**: the app's key from Siansa Beats (Setup › Access), or its page's password. Empty when it has none.
   - **Music server's name in Siansa Beats**: only when Siansa Beats reads several music servers.

   Switch the plugin on.

To check: in Navidrome's own page, a song's **Instant Mix** now plays songs that sound like it, and Navidrome's log
has a line for each thing it asked Siansa Beats, at its usual log level:
`[Siansa Beats] songs like "Landing" by Bram Example: 5 found`. A problem (Siansa Beats not reached, a wrong key) is a
warning there, in the same words. Navidrome keeps what
it learnt about an artist for a day, so similar artists show a day later for artists you've already opened.

## What it sends

Only to the address you entered: the id of the song (or the name of the artist) asked about, and the plugin's name
and version (`SiansaBeatsNavidrome/1.1.0`, from 1.1.0), so Siansa Beats' log says which requests are the plugin's.
Nothing about who is listening. It changes nothing in Navidrome.

## Build it

```
make test      # the plugin's own checks
make package   # needs TinyGo 0.39 or later: builds plugin.wasm and packs dist/siansabeats.ndp
```

`main.go` is the whole plugin. It uses Navidrome's plugin kit (`github.com/navidrome/navidrome/plugins/pdk/go`), at
the version in `go.mod`.
