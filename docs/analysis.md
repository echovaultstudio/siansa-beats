# What Siansa Beats finds in your songs

Each song is downloaded from your music server, heard once, and deleted again. What's found is kept in Siansa Beats' own
database. Every part runs on your own server; no song is sent anywhere.

| It finds | The app uses it for |
|---|---|
| Every beat and bar, and the tempo | DJ mixes and blends that stay on the beat |
| Loudness, and how a song starts and ends | Even volume, smooth crossfades |
| The key | Blends of songs that fit together |
| How a song sounds | Song radio, similar music, song paths, search by words, mixes |
| Genres | The genre list, genre pages and genre radios |
| Voice and mood | Moods, and vibes asked for in words |
| Where someone sings (optional) | DJ blends that never lay two voices over each other |

## Beats and tempo

Open a song under **Browse** and play it with **Clicks on the beats**. If the clicks sit on the kick drum, the beats are
right. If they drift or fall between, choose **Analyse again** on that page.

- A song's tempo is the one it spends most of its time at. Each end also has a tempo of its own, as that's where songs
  are blended.
- Drum & bass read at 87 BPM is fine: the app counts half and double as the same tempo.
- For bands that speed up or ballads that breathe, switch on **Follow tempo changes** under Settings › Analysis. It
  applies to songs analysed from then on.

## Genres

A song with genre tags keeps them: of the tags the model knows, the ones it can hear in the song are its genres, and if
it hears none of them, all of them stay. Tags no model can hear, such as Christian or Comedy, always stay. A song
without tags gets its genres from its sound.

**Your music › Genres › How genres are picked** changes how sure it must be, or leaves the tags out. A change shows at
once, and nothing is heard again.

Two models can do the listening, chosen under Settings › Analysis:

- **Discogs-EffNet**: small and quick, about a second a song without a graphics card. It's the one in use unless you
  choose another.
- **MAEST**: clearly more accurate, and better beyond electronic music. It's slow without a graphics card.

You can change it later, but every song is then heard again. The old genres stay in use until a song's turn comes.

## Vocals

Off until you switch it on, under **Settings › Analysis › Vocals for DJ blends › Find vocals**. It takes much longer than
the rest of the analysis, above all without a graphics card, so it runs when nothing else is being analysed.
**Only songs with vocals** leaves out the ones that are all but surely instrumental.

DJ mixes work without it.

## Similar music and search by words

Similar songs, albums and artists are the ones that sound most alike, found among the music of the server you're using.
Search by words ("calm piano for a rainy evening") uses a text model that's loaded at the first search: it needs about
600 MB of memory for as long as it's used.

## Before it starts

**Start analysis** runs six checks first and shows each one: ✓ is fine, ! goes ahead but is worth a look, and ✕ stops it
and says why. They cover the music server, the libraries, the database, free disk space (it stops under 500 MB), the
models and the safety of your set-up.

## Analyse again

- **One song:** open it under Browse and choose what to do beside **Analyse again**.
- **Many songs:** **Settings › Maintenance › Start over** does one kind of analysis again, or everything, for every song,
  one library, or only the songs it failed for. For every song or one library, **Everything again** leaves the vocals
  out: **Vocals again** does those. What's known stays in use until each song is done.

After an update there's nothing to press. What changed is done again by itself, in the background.

## Songs that failed

A song that failed for a passing reason (a full disk, or a server that broke off) is tried again by itself, up to three
times. A file that can't be read stays failed; its page says why. **Download failed songs** saves the list.
