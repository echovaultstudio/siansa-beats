# The Siansa Beats page, part by part

Siansa Beats has a web page at `http://<the server>:8090`. The menu is on the left; on a phone it's behind the ☰ button.
The button at the top right says whether everything works: a green dot means it does, and a tap shows your music
servers, the models and how the app connects.

You can look around without installing anything in [the demo](https://siansa.app/beats-demo), which plays with made-up
music.

## Overview

What's being done now, and a card for each thing that's analysed, with how far it is. **Start analysis** checks
everything, reads your libraries for new songs, and analyses what's missing. It also runs by itself every 6 hours.

## Libraries

A row for each library. Switch it on to analyse it, and tap what it should get: Beats, Loudness & key, Sound, Genres
or Vocals. A crossed-out one is left out. A library of two-hour mixes, for example, can keep its loudness and skip the
beats, which take long on such songs.

## Browse

Find a song by artist, album or title. A song's page plays it with a click on every beat, so you can hear whether the
beats are right, and shows its loudness, fades, key and genres. **Only what needs a look** shows the artists and albums
with a song that failed.

## Portal

- **Your Sound** holds your mixes and, below them, what your listening is made of.
- **Time Machine** shows any year or month: the most played artists, albums and songs, and the days.

## Mixes

Siansa Beats makes mixes from your listening. They're all on **Portal › Your Sound**:

- **For now**: for this part of the day and the week, and whether it's dark outside. The buttons above them show another
  time of day.
- **Daily mixes**: one for each kind of music you play most, the same all day. The cover shows one of the artists you
  play in it, and changes from day to day.
- **More of you**: On repeat, Rediscover, New for you, Your sound, Deep cuts and Forgotten artists.
- **On this day**: what you played a year ago and last month.

Each mix has some songs you know and, around them, songs that sound alike that you haven't played for a while. A song
you skip counts for less.

**Your listening**, below them, is made from the last 90 days, the last year or all of it, as you pick there: your sides
(the kinds of music you play most), a map of your songs, where you're heading, then and now, forgotten favourites,
your times and your charts.

**Mix settings**, at the top, opens the settings in the mixes' place. Press it again to go back to the mixes. They change
what goes into the mixes, for each listener: which mixes are made and how many, how many songs you
already know, genres and artists to leave out, and how often new ones come. **Make the mixes again** makes them again
at once. You can change the same settings from the Siansa app. A mix stays playable for 7 days, so one from the app's
recent plays still opens; **Keep a mix playable for** changes that.

The names come from the sound of the songs. With an AI service set up under [Settings › AI](#settings), it writes the
names and a short line for each mix.

## Listening

- **This month** beside the last one, with your top artists, albums and songs.
- **My profile**: how you listen, over all your history.
- **Discover**: artists like the ones you play, their new releases, and albums of theirs you don't have. It's worked out
  once a night. Deezer is asked about artists' names only; your listening and your library stay home.

The cog opens the listeners, [other apps' scrobbles](scrobbling.md), bringing in a history from Koito, Last.fm or
ListenBrainz, and sending your listens on to Last.fm and ListenBrainz.

To send them on, open **On to Last.fm** or **On to ListenBrainz** there. ListenBrainz needs your user token, from
[your account's settings](https://listenbrainz.org/settings). For a Koito of your own, give its address too; outside your
home it must start with `https://`. That's the safer choice at home as well: with `http://` your token isn't encrypted on
the way. Only new listens are sent. One that's on ListenBrainz already isn't sent again, but a Koito can't be asked
which ones it has: if the Siansa app sends to the same Koito itself, turn that off there.

To fill it from the Siansa app, turn on **Scrobble to Siansa Beats** in the app, under Settings › Scrobbling.

## Your music

What Siansa Beats found, in five tabs: **Loudness**, **Keys**, **Genres**, **Voice and mood** and **Similar music**. The
app reads all of it by itself. [What it finds in your songs](analysis.md) explains each.

## Settings

- **Servers**: your [music servers and users](servers.md).
- **Analysis**: the genre model, songs whose tempo changes, and finding vocals.
- **AI**: a service that names your mixes and helps the app's vibes. It works with OpenRouter, OpenAI, Anthropic, Google
  Gemini, Mistral, Groq, Ollama, or any other with an OpenAI-style address. Only a mix's genres, energy, mood and three of its
  artists are sent for its name, never your listening. With it on, the app needs no AI service of its own.
- **Access**: the page's password, a key for each phone, TV and app, and the apps' [backups](backups.md).
- **Connect apps**: the address for the Siansa app and for [other music apps](other-apps.md).
- **Maintenance**: Clean database, Debug details, [Help improve Siansa Beats](settings.md#help-improve-siansa-beats) and
  [Start over](analysis.md#analyse-again).

## Activity

What was done, newest first. **Show detail** is the full log. **Debug report** saves one file to send when you ask for
help; it holds addresses, but never passwords or tokens.
