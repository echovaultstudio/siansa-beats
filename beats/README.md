# <img src="brand/siansa-beats-icon.svg" alt="" width="40" height="40" align="top"> Siansa Beats

The companion for [Siansa](https://github.com/echovaultstudio/Siansa), the music app (what it does for the app: [the repository's front page](../README.md)). It
reads the songs of the libraries you choose on Navidrome, Emby or Jellyfin and finds every beat and downbeat in each
with [Beat This!](https://github.com/CPJKU/beat_this) (CPJKU, 2024), with each song's loudness, fades, key, genres
and how it sounds. Its page shows it all: each song's tempo and bars next to the file's BPM tag, so misread songs
stand out, and you can play any song with a click on each beat to hear whether they're right.

It runs in its own container, reads your music servers without changing anything, and keeps what it finds in its own
database. Nothing is written to your music files or the servers. The Siansa app talks to it directly (Settings ›
Services › Siansa Beats) for each song's loudness, fades, key and beat grid, the genres and their descriptions, and
what songs sound like: the [app's API](#the-apps-api-v1). It needs no other service.

| | |
|---|---|
| **Reads** | The libraries chosen on its page (all of them, or leaving some out, as compilations) of Navidrome, Emby and Jellyfin, several of them and several users of one: each song's original file, BPM tag and genre. A song two servers have is analysed once. |
| **Finds** | Every beat and downbeat (Beat This!, the `final0` model, on the CPU or an NVIDIA GPU), and from them the tempo of the whole song and of each end (the first and last 30 seconds), how steady it is, the beats a bar and the first downbeat. Each song's loudness (EBU R128) and how it fades in and out, and its key. |
| **Keeps** | `/data/beats.db` (SQLite) in the container's volume. A copy of it is made every day into `/data/db-copies` ([Copies of the database](#copies-of-the-database)). Each song is downloaded to `/data` while it's read, then deleted. |
| **Shows** | A page at port 8090: what it's doing, a table of every song with what the readings say together, and a page per song with its beats, a player with clicks on the beats, and its tempo along the song. |

## Set it up

You need Docker on a machine that can reach your music server (Navidrome, Emby or Jellyfin), about 3 GB of disk
for the image, and about 4 GB of memory free while it works. An NVIDIA GPU makes it many times faster; it isn't needed.

1. **Start it.** One file, with nothing to fill in. The image is public, so no login is needed:

   ```
   mkdir -p ~/siansa-beats && cd ~/siansa-beats
   curl -fsSLO https://raw.githubusercontent.com/echovaultstudio/siansa-beats/main/beats/docker-compose.yml
   docker compose up -d
   ```

   With an NVIDIA GPU (and NVIDIA's container toolkit), get `docker-compose.gpu.yml` from the same place too and
   start it with `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d`. On TrueNAS:
   [below](#on-truenas-with-a-gpu).

2. **Open http://\<the server\>:8090.** The Overview's **Get started** card walks through the rest, and ticks each
   step as it's done:

   - **Add your music server** (Settings › Servers): its address, user name and password, as you sign in to
     Siansa. A Navidrome 0.65 or newer asks for an API key instead (made in Navidrome under your user's menu ›
     Players & API keys, with Report Real Path switched on for it).
   - **Choose what to analyse** (Libraries): switch on the libraries you want and press **Start analysis**. Try one
     small library first: a song takes a few seconds on a GPU, much longer on a CPU. Compilations or audiobooks can
     be left off.
   - **Connect the Siansa app**: in the app, Settings › Services › Siansa Beats, with the address and key shown
     under Settings › Connect apps.

3. **Optional.** A password for the page and a key for the app (Settings › Access); the model, the CPU cores and the
   log's detail in a `.env` next to the compose file ([Settings](#settings), `.env.example` lists them).

To update later: `docker compose pull && docker compose up -d`. What's been analysed is kept. To watch it work:
`docker compose logs -f`.

### Good to know

**How energetic a song is (0.35).** Beside a song's energy (how loud its frames are), every song with a
sound gets its **arousal**: about 1 (calm) to 9, from Essentia's emoMusic model (MTG, UPF; CC BY-NC-SA 4.0), which
reads the vector already kept for the song. So the whole library is scored once in seconds, with no song read again,
and new songs as they come. In a trial on a real library (164 songs, five measures, judged by ear) it matched
what he heard far better than loudness, which once on one scale barely tells songs apart. `/api/v1/sound/songs`
gives it as `arousal`. Energies kept from before 0.35 on an older scale (about 0.05 to 0.4) are given on today's
(`energy_source`: `converted`).

**What a song is like (0.51).** Every song with a sound also gets Essentia's trained traits (MTG, UPF; CC BY-NC-SA
4.0), from eleven small models that read the same kept vector, so the whole library is scored once in seconds with no
song read again, and new songs as they come. Each is a share from 0 to 1: `voice` (0 instrumental, 1 sung), `female`
(of the voice: 0 a man's, 1 a woman's; only worth reading where `voice` is high), `acoustic`, `aggressive`,
`electronic`, `happy`, `party`, `relaxed`, `sad`, `danceable`, and MIREX's five mood groups (`mirex_passionate`,
`mirex_cheerful`, `mirex_bittersweet`, `mirex_humorous`, `mirex_intense`, adding up to 1). Beside the energy's
`arousal` there's now its `valence` too: how positive a song feels, about 1 (dark) to 9 (bright). Their makers
measured the models right for 84 to 98 songs in 100 on their own collections (MIREX's five groups: 67); a song's page
shows what they said, to check on songs you know. `/api/v1/sound/songs` gives them as `traits` and `valence`;
`/api/v1/capabilities` counts them under `traits`. The older feelings stay as `other_features`.

**Mixes made from your listening (0.53).** The app's mixes for the time of day were a fixed list by the clock
("sunshine mixes in Finland at 6:40 am, it's winter and dark outside"). Siansa Beats now makes them itself
(`beats/mixes.py`), from what it keeps: when each listen was (the week in ten parts: early morning, morning, afternoon,
evening and night, on weekdays and at the weekend), what the songs sound like (the songs played in a part fall into a
few kinds that sound alike; each kind is a mix of some of them and of songs like them that weren't played for 45
days), and where the sun is (from the date and the time zone's city, or a latitude and longitude from the app: no
weather service). A recent listen counts for more, and one from this time of year in earlier years for a little more.
In the dark the calmer kinds come first; the less is known of a part of the week, the more the hour and the light
count. A mix is named by its sound ("Calm Indie Rock"), never by the weather, and is the same all day. Beside them:
the listener's all-time kinds ("Made for you"), On repeat, Rediscover and New for you. With too little listening a
part borrows from that time on other days, then from all the listening, then from the library. Skips aren't counted:
the app sends finished listens only. The page has **Mixes** in its menu (any part of the week can be looked at), and
the app reads the same from `GET /api/v1/mixes?user=&tz=&at=&lat=&lon=&part=&days=&size=&weather=&movement=&room=` (`features.mixes` in the
capabilities). The app's own mixes stay as they are.

**Mix names by AI, and mixes made ahead (0.54).** On Setup, **AI for mix names** takes the same AI services as the
Siansa app (OpenRouter, OpenAI, Anthropic, Google Gemini, Mistral, Groq, Ollama, or any other with an OpenAI-style
API; `beats/ai.py`): the mixes of a kind of music are then named by it, like a streaming service's editors would
("Velvet Undertow"), from their genres, energy, mood and three artists only, never the listening. Names that promise
weather or a time of day are thrown away, and the names are kept for the day; until they come a mix shows its sound's
name (`named` on each mix says which). The key is kept encrypted and never shown. And every minute, the mixes of now and
of ten minutes on are made for each listener the app asks for, the way it asked (time zone, place, server): when the
part of the day or the light changes, the app finds the next ones ready. Mixes are kept until the part of the day, the
light or the date changes, or the library or the listening grows by much, not made again at every listen.

**What's in a mix, and how long it's kept (0.55).** Each mix has a short line on its sound (`about`: "Wiry guitars and
restless drums"), from the AI with its name, else from its sound ("Calm ambient, mostly instrumental"); the artists it's
like stay in `why`, for the mix's own page. Every mix given out is kept, by a `key` no other mix has, for 7 days, or as
long as **Keep mixes for** on the Mixes page says (1 to 90 days), so a mix played from the app's recent plays still plays
days later: `GET /api/v1/mixes/kept?user=&key=` gives it back.

**What goes into the mixes (0.56).** Every choice the mixes made by themselves can be changed, per listener, on the
Mixes page (**What goes into your mixes**) or from the Siansa app: which shelves and mixes are made and how many, songs
in a mix, how many of them you know, songs by one artist, how long a song you played stays out, genres and artists to
leave out, whether the part of the day, weekends, the dark and this time of year count, how far back listening counts,
On repeat's and Rediscover's spans, and AI names (`beats/mix_settings.py`, `GET`/`POST /api/v1/mixes/settings`). Left
as they come, the mixes are made as before. After a change, **Make the mixes again** (on the Mixes page, and in the
app's Mix settings) makes them again now, a new pick from the same songs and settings, as many times as wanted that day
(0.60.4; `POST /api/v1/mixes/again` with the `user`; a new day starts afresh).

**Names that match the app, and never the same twice (0.60.5).** The switches on the Mixes page say which row of the
app's Home each mix is in: For now, Made for you, and More of you (On repeat, Rediscover, New for you). No two mixes shown
together share a name: the AI is told the names the listener's other mixes already have, and an AI name that's taken
anyway gives way to the mix's own name from its sound (with a number if that's taken too).

**All the mixes in one row (0.62.0).** Mixes › settings has a new part, *On Siansa's Home*: **All in one row** sends
For now's, Made for you's and More of you's mixes as one row, in For now's place on Home (the other two rows then stay
away), and **How many cards** says how many it has at most (6 unless changed). Off, the three rows are as before.
Which mixes are made and how many of each is still under *Which mixes*.

**Skips count (0.64.0).** The app tells Siansa Beats which songs were left before they counted as a listen
(`POST /api/v1/skips`: `{"user", "skips": [{"id", "at", "heard"}]}`; `features.scrobbling.skips` says it's taken). Only
the song and the time are kept. In the mixes a skip weighs 1 on its day and fades as a listen does (half after the
listener's half-life): each whole skip halves what that song's listens weigh, and a song skipped lately isn't brought as
a new find, in a mix's new songs or in New for you. **Mix settings › Made around › Songs you skip count for less**
switches it off. Removing a listener's whole history removes their skips.

**Leave out really leaves out (0.64.1).** *Mix settings › Leave out › Songs played in the last … days* only kept those
songs from a mix's new songs: one played yesterday still came back as one of the listener's own. For now's and Made
for you's mixes now leave them out altogether, so a mix has fewer songs the listener knows and more around them. Only
a mix that would come out short (a small library, played all through) takes some, the longest unplayed first. On
repeat is what's played lately and keeps them; set to 0 days, nothing is left out.

**Forgotten artists as artists (0.66.0).** The *Forgotten artists* mix also names its artists,
the most played first (`people`: each one's name, plays, when last played, and one of their songs in the mix), so the
app can show the artists themselves instead of the songs, each opening on its own page, with Play for the mix.

**Two more mixes of your sound (0.65.0).** *Your sound* has two more, each with its switch under
*Mix settings*, both in More of you in the app:
- **Deep cuts**: the songs you never played from albums you love (an album with at least three of its songs played,
  six times in all), at most three from one album.
- **Forgotten artists**: artists you played at least ten times and not for *Rediscover*'s days: a few of their most
  played and one you never played, up to eight artists.

**Bars that aren't known aren't sent (0.79.0).** A grid's bars come from a vote of the model's
downbeats, checked against where the music changes. The most voted beat was taken whatever its share, so a song whose
downbeats wander gave the app a bar to blend on that was a guess. The bars now count as known only when 75 % of at
least three downbeats agree, or the sound's changes say where they start (`bar_sure` with each song's ends); otherwise
no bar and no phrase is sent for the song, and the app does what it does without them: a track on a grid is counted
from its first beat, any other is laid beat on beat. From the saved beats: every song is worked out again by itself,
nothing is analysed again.

**Grids fixed from the app's ears (0.80.0).** During a DJ blend the app listens to each song's
kicks and measures how far they land off the grid it was sent. A grid more than 20 ms off over at least 8 kicks is
reported (`POST /api/v1/grid-reports`), for the end it blended at and the song it blended with. Each end of a song
gets **one** fix, never more, so nothing loops:
- After blends with **two** different songs, so it's this song's grid and not the other's: when the reports agree
  within 10 ms, its grid is moved by their middle offset; when they don't, the song is analysed again.
- Still off after that, again in blends with two songs: that end is sent as not steady (`<end>_grid_trusted`
  false), so the app gives it a short blend without beat-matching. Nothing is tried again.

A report made against an older grid than the one sent now (the app keeps profiles for hours) is left out. Each fix
shows in the events.

**Your sound, a mix (0.68.0).** More of you has **Your sound**: one mix around the middle of all
your listening (its 150 most listened-to songs): some of those, and the songs that sound nearest them, with *What's in
a mix* and *Leave out* as for any mix. Made for you is that listening apart, kind by kind; this is all of it as one.
It has its switch under *Mix settings* › *Your sound*, on from the start, and is `sound` in the app's API.

**Your energy, Smooth run and the shape taken out (0.67.0).** 0.65.0 also made *Your energy*
(Your high energy, Your wind down) and *Smooth runs* (ordered by key and tempo), and gave every mix a `shape` for the
app to draw; none of them is made any more. Their settings (`energy`, `smooth`, `smooth_count`) are gone, and one
saved before is let be.

**A quicker Overview (0.67.1).** The Overview's numbers kept ready (genres, loudness, sound, voice and mood, servers) that are worked out again after a change are now worked out together, waiting at most half a second for them all instead of half a second for each: the page opens in well under a second, not about 3.5. The queue is still counted every time.

**The mixes are made again when one kind of music can't be told apart (0.67.2).** With more mixes asked for than the listening falls into, the biggest group of songs is halved; when one half came out too small to be a mix it joined the other, and the one group asked for its own halves without end: every request for the mixes failed (`RecursionError`), and none were made ahead. A group being halved no longer halves itself, and one that can't be told apart is cut in two down its middle, so the mixes asked for are still made.

**Mix settings on a page of their own (0.63.0).** The settings left the foot of the Mixes page: **Mix settings**, at
its top, opens their own page (laid out anew in 0.89, above). Nothing about the settings themselves or
`/api/v1/mixes/settings` changed.

**A name says a genre only when it's true (0.61.5).** A mix is songs that sound alike, whatever their genre: that's
the point. But its name said the genre with the most songs in it, even at well under half ("Clear-sky Drum n Bass" with
hip hop, dubstep and house in it). Now a name or line says a genre only when six in ten of the mix's songs are in it by
their sound; otherwise it's named for its feel or the moment alone ("Clear-sky mix"). The songs in a mix are as before.
Made for you's mixes are named by the songs in them, not by the listening they grew from.

**The same mixes on the app and the page (0.61.3).** The app's asks said the weather and the page's didn't, and the
weather was part of which set of mixes was kept, so each got its own set ("Grey-sky Drum n Bass" on the phone,
"Sunday Drum n Bass" on the page). The weather now only names a set: the word the app said last is kept, and whoever
asks gets the same mixes with the same names. And the AI's names are no longer refused for being ones it gave before
(it's asked not to, which is enough): that left a whole morning's mixes with their own names. When it gives none that
can be used, the log says so.

**Models that think, and Hetzner (0.71 and 0.72).** Some models think before they answer (GLM,
Qwen, Kolibri): with room only for a short answer, all of it went on thinking and no names came. *Other* services are
asked not to think, both ways there are (`reasoning_effort: low`, which Hetzner reads, and `chat_template_kwargs` with
`enable_thinking` off, which vLLM and the like read); one that refuses that is asked again without it. Thinking a model
writes into its answer (`<think>…</think>`) is left out, and a model that thinks anyway and runs out is asked once more
with room for both. One that only ever thinks says so on the page. **Test** lists the models a service offers, to pick
one in the Model box. Hetzner's AI inference is set up as *Other*: address `https://inference.hetzner.com/v1`, an
inference token from its console (it starts with `hit_`), and a model's id, such as `zai-org/GLM-5.3-Flash` (the console's
"GLM 5.3 Flash"), which names mixes best. A name it doesn't know gets Hetzner's "inference error: Unauthorized", which
the page says plainly. Hetzner set up in 0.71 is kept as *Other* at its address.

**AI names that suit the moment, and no artists (0.61.2).** With *Names and lines from the AI service* on, the AI names
For now and Made for you: creative names that suit the music, never a mood word and a genre, never an artist (Artist
radios are for that; a name with one of its own artists is left out), none given in the last two weeks. For now's
mixes tell it what right now is like (the part of the day, the day, the light, the season and the weather when the app
sends it), which their names may draw on; Made for you's never say it. The app's ask waits up to 12 seconds for new
mixes' AI names, so they show at once instead of the next time. With it off, the mixes' own names never name artists
either: for the moment ("Rainy Folk") or for the sound ("Smoky Alternative Rock"). On repeat, Rediscover and New for you
keep their names.

**Vocals done is done (0.61.1).** Songs whose vocals can't be found yet (no voice score, or no beats here) kept the
Overview saying "looking for the next song…" and "46 to go" when every other song was done. They're now counted apart
("✓ all done · 46 can't be done yet"), the Now card doesn't show Vocals for them, and it looks again every ten minutes.

**Names with more to them (0.61.0).** A page no longer says "Hushed" four times. Each mix's name takes a first word
none of the page's other names have, from a bigger choice of words for its sound ("Smoky", "Restless", "Kinetic"…),
and a row takes turns: named for the moment or for its sound (artists left out since 0.61.2). The mixes
of now, which are made again when the part of the day, the light or the weather changes, can say the moment: the
weather when the app sends it (`weather=rain`, one word, never where you are; only when its Weather is on), the dark,
a Friday or the weekend's day, the part of the day or the season ("Rainy Folk", "Dark-morning Metalcore", "Sunday
Piano"). The mixes for all day never do. Names from the AI service are as before.

**As many mixes as you ask for (0.60.6).** For now looked for at most four groups, whatever its count said, and kinds of
music that sound alike were joined to fewer mixes than asked. Now For now and Made for you make as many as their counts
say, where you've played songs enough (about 40 a mix): kinds that sound alike stay apart, and the biggest is halved if
need be.

**How often new mixes come (0.86).** As before, the mixes of now are new at each part of the day. Under Mixes ›
Settings › **How often** you can slow that down:

- **New mixes** (a slider): at each part of the day, or at most every 6 hours up to once a week. A set you have
  stays that long, whatever the part of the day.
- **Only when you come back to listening**: a new set comes only when you're back after a break (no listen for two
  hours) and you've listened to something since the set you have was made. So mixes never change in the middle of
  listening, and none are made while you're away. It reads the times of your listens, which Siansa Beats already
  keeps for Listening.

Both can be on: at most that often, and only after a break. With either on, nothing is made ahead for the next part
of the day, so the AI is asked for names and covers only when a new set comes. **Make again** on the Mixes page
starts a new set at once. Each answer says the moment its mixes are made for (`made_for`).

**Safer item ids for Emby and Jellyfin (0.98.1).** An id that is "." or ".." is refused before anything is asked of
the server, so it can't reach another address there.

**A TV set up from the phone is added by the phone (0.98.0).** When a Siansa TV is set up from the phone with one QR
code and Siansa Beats switched on, the phone adds the TV here itself, with its own key: no page to open and no number
to check, as the phone got the TV's code sealed by the TV. Only a phone added here can do this, only for a TV and only
from your home network. The TV still gets a key of its own, encrypted to it, and is listed under Setup › Access as
added by that phone, where you can remove it. Its key lasts only as long as the phone's: removing the phone removes
the TVs it added too, so a phone's key never leaves a key behind it. An app's key, a TV's key and the one shared key
can't add anything.

**The page opens quicker, and tells the browser what it may do (0.99.0).** The page's styles and script used to be
sent whole on every visit. Now the browser keeps them: only the small page itself is sent fresh, and its styles and
script come again only when a new version changes them. Nothing looks or works differently. Each page is also sent
with rules for the browser: it runs scripts and loads styles only from Siansa Beats itself, sends forms and requests
only back to it, and never shows the page inside another site's frame. So a script hidden in a song's title or a
server's name wouldn't run even if it reached the page. If you show Siansa Beats inside a frame on a dashboard page,
that no longer works: open it in its own tab. For anyone changing the page: its files are under `beats/static/`
(the main page's in parts, one for each area, listed in order in `beats/web.py`), and a script written into the
markup (`onclick=`, an inline `<script>`) won't run, so listen for the event in the script instead.

**An AI address out on the internet gets https, and a clean-up of what SonarCloud found (0.99.1).** An address you type
for your own AI service without `http://` or `https://` in front used to get `http://` always. That is still so at
home (a private number such as `192.168.1.10:11434`, a one-word name such as `ollama`, or a name ending `.lan`,
`.local`, `.home` or `.internal`), where Ollama and LM Studio serve it that way. Any other address now gets
`https://`, so its key isn't sent for anyone on the way to read; type `http://` yourself if you do want it plain.
Also: a tag with a very long run of spaces, commas or brackets no longer holds the analysis up for seconds, and the
two scripts that fetch a model while the image is built work in a folder of their own.

**Navidrome is signed in to with an API key (0.100.0).** Navidrome 0.65 and newer makes API keys: a key is made for one
app alone and can be taken back at any time, and your password is never given out. Where the server offers keys,
Siansa Beats now takes a key and nothing else: under **Settings › Servers** the user name and password boxes make way
for an **API key** box once the address is typed. To make the key, in Navidrome open your user's menu › **Players &
API keys**, make one for Siansa Beats, and switch on **Report Real Path** for it (that tells Siansa Beats where each
file really is, which is how the same song is found on another server; with a password it asked Navidrome's own API,
which takes no key). A server you added with its password before goes on working as it is: its line says **can
change to an API key**, and **Edit** takes the key (the password is then no longer kept). A Navidrome older than
0.65, or another Subsonic server without keys, is signed in to with its user name and password as before: the
Subsonic API's salted MD5 token, the only way it has. Emby and Jellyfin don't change. For apps: `/api/servers` says
`auth` (`key`, `password` or `sign-in`) and `offers_keys` for each server, and `POST /api/servers` takes `api_key`.

**Debug details are switched under Settings › Maintenance (0.100.1).** The switch stood in the log's own toolbar, where
it was ticked in passing and left on. It now has a card of its own under **Settings › Maintenance** that says what it
costs; the log (Activity › Show detail) says whether it's on and where to change it, and so does the pill at the top.

**Siansa Beats 1.0 (1.0.0).** The first stable version: it keeps the Siansa apps' backups, locked with your backup
password, and goes by your own genre tags. Backups now have limits for the whole server too: 25 listeners and 20 GB
together, so one device's key can't fill the disk by sending backups under made-up names. Near 20 GB, a device's new
backup counts its oldest (the one it replaces) as gone: it's kept when it's no bigger than that one plus what's left.

**Without a password, only your home network gets in (1.0.1).** Until the page has a password, Siansa Beats answers
only requests from your home network (and the health check); one from the internet, say through a port left open on
the router, gets "no password yet". Set a password under Settings › Access to reach it from elsewhere. The image's
model files are all checked against their SHA-256 while it's built, so a changed download stops the build.
This goes by the address a request comes from, as the container sees it. With Docker on Linux (TrueNAS included) a
published port keeps the real address. Rootless Docker, Podman without root, Docker Desktop, and a reverse proxy on the
same machine that doesn't pass on `X-Forwarded-For`, make every request look like it comes from inside, so the check
can't tell: there, or whenever the port is open to the internet, set a password.

**Scrobbling from other apps (1.1.0).** Siansa Beats has a ListenBrainz address now: any player or tool that can send
its listens to a ListenBrainz server can send them here, each listener with a token of their own (Listening ›
Settings › Other apps). That brings in Navidrome, Jellyfin with its ListenBrainz add-on, and through Pano Scrobbler
on Android, Spotify, Apple Music and any other app on the phone. See [Scrobbling from other apps (ListenBrainz)](#scrobbling-from-other-apps-listenbrainz).

**The Portal (1.3.0).** A new page, first under Your listening, with two parts. **Your Sound** shows what a stretch
of your listening is made of (the last 90 days, the last year, or all of it) as things to play: your daily mixes; your
**sides**, the few kinds of music you play most, each with its share of your plays, its tempo and when you mostly play
it; a **sound map** of your most played songs, the ones that sound alike together, with where all of it sits and where
the last 30 days do; **where you're heading** (the last 30 days against the stretch before them: tempo, energy and
mood) with **Next steps**, a mix one step further that way, mostly of songs you've played little; **then and now**
(this month beside the same month a year ago); **forgotten favourites**; **your times** (the parts of the week you
listen in most); and **play from your charts** (your most played genres, each as a mix of it nearest your own sound).
Every mix opens its songs, is new each day, and is kept and given a cover as the mixes are. The **Time Machine** is the
Portal's second part: it was a part of Listening, and works as before. Mixes left the menu and opens from the top
of the Portal (All mixes and their settings). The Siansa app reads the same from
`GET /api/v1/portal?user=&tz=&range=&at=&size=` (`features.portal` in the capabilities; `range` is `90`, `year` or
`all`): `beats/portal.py`.

**A copy of the database every day (1.2.0).** Your listens, the mixes' history and everything analysed live in one
file, `beats.db`. Siansa Beats now makes a copy of it once a day into `db-copies` in the data folder, checks the copy,
and keeps the newest three. Nothing waits while it's made. See [Copies of the database](#copies-of-the-database).

**One look for each group of mixes (1.4.0).** Mix covers are drawn anew, from the mix's own pictures: **For now** as
three of its albums' covers cut side by side, **Made for you** as the picture of the artist it has most of, running
into a colour, and **Your sound**, and the Portal's mixes, as their artists in discs, the first one big in the middle. The colour is picked from
the pictures; a black and white one leaves it to the next with a colour. A cover can have the mix's name on it in
large letters, always on plain colour (Latin, Greek and Cyrillic letters; other names go without). There's nothing to
set any more: the **Covers** tab of Mix settings, with its nine cover styles and **Designed by AI**, is gone, and the
AI is no longer asked for covers. What was chosen there is left alone and does nothing. For apps:
`api/mixes/cover/<key>` takes `name=0` as before and now `colour=glow` (all of the pictures' colours) or
`colour=rrggbb-rrggbb` (one or two colours of your own) and `tiny=1` (for a picture shown small: one artist, not a circle), and each mix says `cover_named`, whether its cover can have
its name on it; `covered` is always `beats`. `GET /api/mixes/cover-samples` is gone.

**Fewer waits when the app is opened (1.12.1).** The libraries are read every six hours. Everything made from the songs was
worked out again after each read, even one with nothing new, and the next look at the app waited for it. Now only a read that
changed something does that. And when the mixes of now are made again, as when the light around you changes, their new covers
are drawn ahead too, not only when the app asks for them.

**Vocals for songs whose tempo drifts (1.12.0).** Where someone sings was only found for songs at one exact tempo from
start to end. The app also blends songs whose tempo drifts slowly (a track off a mixed CD, a band that speeds up a
little) and songs with a steady start or end alone, so two singers could be heard at once there. Those songs get their
vocals now too. The ones that couldn't be done for this reason before are looked at again by themselves after the
update, about as long for each as for a new song's vocals; what else is known of them stays as it is. The log also no
longer counts songs that simply hadn't had their turn as songs that can't be done yet.

**No more slow moment when the app is opened after a while (1.11.1).** Siansa Beats sorted every song into its genres
again whenever the last time was more than a minute ago, even with nothing changed, and on a big library everything else
the app asked for waited meanwhile. They're sorted again only when a library, a song's genres or the genre rules changed.

**Choose what is analysed again (1.11.0).** Settings › Maintenance › **Start over** does one kind of analysis again, or
everything, for every song, for one library, or only for the songs it failed for. On a song's page, choose beside
**Analyse again** what to do: its beats, loudness and key, genres, sound or vocals. One song asked for like this goes before
the others waiting for the same thing; songs waiting for their beats are still done before any other part. **Beats again** now works out the beats alone; it did the loudness, genres and sound over too, which took most of
the time. After an update nothing needs to be pressed: what changed is done again by itself.

**Songs' keys are right far more often (1.10.0).** Drums used to pull a song's key towards A minor: a drum track alone
nearly always got it, and so did many dance songs. The key now comes from the notes alone, also when the song is tuned a
little off, and a song or an end with no key to speak of (only drums, say) has none instead of a wrong one. Your songs'
keys are read again by themselves while nothing else is being done, the newest first, which takes a big library most of
a day; their loudness and fades stay as they are, and *Loudness & key* shows how far it is. DJ mixes in the app go by
the new keys as they come.

**Bars of dance songs are no longer cut in half (1.10.0).** About one dance song in 20 was counted in bars of 2 beats,
so its "8 bars" were 4 and a DJ mix could change songs in the middle of a phrase. They're counted in fours now. Your
songs are put right from their saved beats when Siansa Beats starts, without being analysed again; where the vocals of
those songs are is found again in the background.

**Songs with a little singing get their vocals too (1.10.0).** With *Only songs with vocals* ticked, a song the voice model
wasn't fairly sure of was kept as instrumental, so a DJ mix could lay another singer over it. Now only a song that's all
but surely instrumental is left out. The ones left out before are separated in the background.

**Hearing a song takes less work (1.10.0).** One of the two models that hear how a song sounds heard every part twice.
It hears it once now, which takes about a fifth off this step on the processor and gives as good as the same result, so
nothing is analysed again.

**Songs that failed for a passing reason are tried again (1.10.0).** When the graphics card's memory or the disk was
full, or the music server broke off, a song's vocals, loudness, sound, genres or beats were marked as failed for good.
They're now tried again by themselves, up to three times, an hour apart, and those that failed that way before too. A
file that can't be read stays failed. The debug report says why songs failed, and how many for each reason. Start
analysis also clears every kind of temporary file a stopped run left behind; three kinds stayed before.

**Opening the Siansa app is quicker (1.9.1).** The covers of the Portal's mixes are drawn ahead as the app shows them too,
not only as this page does: the app waited while they were drawn one after the other. A cover that's there already no
longer waits behind one being drawn, and more than a few pictures asked for at once no longer wait a second to get in.
And when each phone's key was last used is written down behind its request, so a busy
database doesn't hold up everything the phone asks for as it opens. A write to the database that takes half a second or
more is named in the log.

**Your listens go on to ListenBrainz (1.9.0).** Siansa Beats can send a listener's new listens on to ListenBrainz, as it
does to Last.fm: the Siansa app's, and those of the apps that send to its ListenBrainz address (Navidrome, Jellyfin, Pano
Scrobbler). What's playing now goes too. On the page: **Listening › Settings › On to ListenBrainz**, with your user token;
a Koito of your own works as well. A song your account has already isn't sent again. More under
[Use it](#use-it).

**A music server that's away no longer costs you songs (1.8.3).** When your music server restarted, or your network went
down, while songs were being analysed, every song asked for meanwhile was marked as failed and stayed so. Siansa Beats now
checks whether the server answers at all: while it doesn't, its songs wait in the queue, the activity says so, and they
carry on by themselves once it's back. A song that really can't be read still shows as failed. Work that breaks off for
another reason, such as a full disk, goes on after half a minute instead of at the next restart. An app's or a TV's key
can no longer change or remove the page's password: that takes the password itself, or a browser signed in with it. And
a sign-in page sent in place of a song is no longer taken for the song.

**Quicker after a restart (1.8.1).** The app's first check of Siansa Beats after a restart waited while the library was
counted, and the first search by words while every song's vector was read: two seconds or so each on a big library. Both
are done as Siansa Beats starts now. The text model is loaded while the AI plans a vibe, not once it has answered, so
that search is quicker after a while without one too. An AI model that thinks for its whole first answer is given room
for both at once from then on, so names for mixes don't take two asks each time. And a plan, which waits for the AI, is
called slow from five seconds, not one.

**A mix picked for a sound in words (1.8.0).** An app can now describe a sound and have Siansa Beats pick the mix for
it: `POST /api/v1/mixes/pick` with the words (`query`, and `steering` as the search by words takes it), how many songs
(`size`; your "Songs in a mix" without it) and the moment as the app reads it (`weather`, `movement`, `room`). The
songs it picks from are the ones nearest the words, and the pick among them is made as your mixes are, by your own Mix
settings: genres and artists you left out stay out, songs you played in your "leave out" days and songs you skipped
lately wait, "songs by one artist" holds, and "songs you know" decides how many are ones you've played, the rest new to
you. Siansa Beats knows your listening from every device, so the pick does too. The moment leans it as it does the
mixes of now: livelier for a run, calmer in a dark room, darker for rain, brighter under a clear sky, among the songs
near the words. The hour itself doesn't lean it, since the words already say what the hour wants. `exclude` leaves
songs out (another mix has them), and `seed` gives another pick for another number and the same pick for the same one.
Each song says whether it's one you know (`own`), and `why` says in a line what the pick went by. It needs the search
by words (`features.mixes.pick` in the capabilities says whether it's there); without it the answer is 503 with the
reason.

**Today's mix, made here (1.8.0).** The same call without a `query` makes Today's mix for the Siansa app, so the app
needs no vibe for it. Siansa Beats chooses the sound itself: from what you play at this time of day (weekends apart from
weekdays, as For now does), it takes the three kinds of music that suit the hour, the light outside and the moment best,
and mixes a few songs of each, where every For now mix is of one kind. Your Mix settings hold as in any mix. The answer
has a `title` from the moment ("Rainy Sunday evening", "Friday afternoon run"), a line on what's in it (`about`), `why`
it was picked and the `part` of the day it's for. Another pick for the same moment (a `seed`, as the app's refresh
sends) is titled by how it sounds, "Smoky Sunday evening", never with the word of the one before (1.8.2). It needs only
the songs' sound, not the search by words (`features.mixes.today` in the capabilities); 503 with the reason while too
little of that is known.

**Every mix has its cover (1.7.2).** A mix still shown on Home could lose its cover: Siansa Beats took it for kept
when it wasn't any more, and answered that its cover was not found until it was restarted or made new mixes. For now's
cards were plain grey then. A mix that's shown is now always kept, with its cover.

**Security fixes: update to this one (1.7.1).** The image now has PyTorch 2.13.0 (2.3.1 before) and ONNX 1.22.0 (1.17.0
before): the older versions have known security problems in reading model files. Siansa Beats only reads the models
built into its image, each checked by its SHA-256, but updating is still the safe choice. Nothing needs analysing
again, your settings stay, and the NVIDIA driver asked for is the same (525 or newer). This update downloads most of
the image once.

**The Overview's numbers keep up (1.7.1).** A song given its styles or its loudness, or removed, at the very moment the
page counted the songs could leave the count one behind for half a minute.

**The mixes of now fit the moment (1.7.0).** The Siansa app can say two more things with its ask for your mixes, each
only when its switch is on (Settings › Mixes › Use the moment): whether you're sitting still, walking or running
(`movement=`), and whether the room is dark, dim or bright (`room=`). With the hour, the daylight and the weather's word
that makes the moment, and the mixes of now follow it in two ways. The kinds of music you play at this hour come in
another order: the livelier ones first on a run, the calmer ones in a dark room, the brighter ones under a clear sky. And
each mix takes the songs of its kind that fit: every analysed song has an energy and a mood, and the ones furthest from
what the moment wants are left out, so a sunny morning leaves a kind's darkest songs out and a run its slowest. A song
not analysed yet counts as fitting, and a mix is never shorter for it: when too few fit, the nearest of the rest fill it.
It never brings music you don't play at this time. A walk or a run can name a mix ("Running Indie Rock"). Whoever asks
next, the page too, gets the same set; what the app said of you holds for half an hour, and a sky that wants another mood
makes a new set. Made for you and the mixes of other times of day don't change. Nothing about where you are is sent.

**The AI is left alone when it can't name a mix (1.5.3).** With *Names and lines from the AI service* on, a mix the AI
gave no name that could be used (one with the weather in it, an artist's name, a name another mix has, or no answer at
all) was asked for again at every look at the mixes and at every minute's round in the background: all day, with nobody
looking, so a model run at home was never left to rest. Such a mix keeps its own name and waits before it's asked for
again: ten minutes, then twice as long each time, six hours at most. **Make again** and choosing another AI service or
model ask at once (#308).

**On a phone, the closed menu is really gone (1.5.2).** It left a grey shadow along the page's left edge, plain to see
on a light page, and its links could still be reached with the keyboard.

**The Time Machine's years are a list to open (1.5.1).** They were buttons side by side, and with a long history the
earliest ones were cut off at the edge, out of a mouse's reach. Each year now also says how many plays it has.

**On this day (1.5.0).** What you played **a year ago today**, **this month last year**, **last month** and **all of last
year**, each as a list to play, its most played songs first (50 at most) with how often you played each. They're on the
Portal, under Your Sound, and in the Siansa app: a row of Home and of its Portal, which the phone worked out by itself
before. Each has a cover drawn here from its own artists' pictures, as the daily mixes have: whoever you played most then,
and never the same artist on two of them. They come from your listens alone, so nothing needs to be analysed first; a day
with fewer than 3 songs still in your library, or a month or year with fewer than 5, has none. The day turns on your own
clock. For the app: `GET /api/v1/on-this-day?user=&tz=&day=` (`features.on_this_day` in the capabilities):
`beats/on_this_day.py`.

**The app can keep a copy of your listens (1.4.6).** A Siansa app asks for them one by one, only those it doesn't have
yet, so your phone knows what you played on your TV, on another phone or before you had Siansa, also without a
connection. Listens you remove here, or join to another name's, leave the phone too. For apps:
`GET /api/v1/listens/since`, offered when `features.scrobbling.since` is true.

**Listening is live, and a big library answers quicker (1.4.5).** While Listening is open, a song shows up to three
seconds after it starts and goes by itself once its time is up, and the numbers follow each listen; before, that took up
to 15 seconds, or loading the page again. The page you open asks for what it shows first, and for the rest (the counts,
the libraries, the style models) once that's there. The **Portal** of each stretch is made ahead every day for who looks
at it, and made again behind the one you see when your listening has grown; making one is quicker too (on 47,700 songs and
69,000 listens: 0.3 s instead of 2.3 for all time, 0.2 s instead of 0.9 for the last year). While a page's numbers are
being worked out, a sign at the top of them says what it is, with the last ones faded under it: on the Portal, the Time
Machine, Listening with its settings, My profile, Discover, Mixes and an artist's page. When no answer comes, the page
goes back to the numbers it has and says so. In the Time Machine, a month tapped while its year is still being worked out
is that year's (it was the former one's), and a long listener's name no longer makes the page wider than a phone. And
**similar artists and albums**, which the Siansa app asks for, are answered in 0.03 s instead of 3.5 while songs are
analysed: with each analysed song, the sound of the whole library was read again and every list made anew at the next
ask; now the song is added to what's there. The Overview's counts are worked out less often during an analysis, so they
no longer hold the rest up: on a big library they can be half a minute behind. For apps: `GET /api/listens/now` says
what's playing for each listener.

**A song leaves Playing now sooner (1.4.4).** It goes 10 seconds after the song's length instead of 30 (after 10 minutes
and 10 seconds when the app doesn't say how long the song is). A song stopped halfway still shows until then: scrobbling
has no message for a stop.

**Covers without a colour over them (1.4.3).** The Siansa app paints all its cards itself, so it can now ask for a mix's
pictures alone, `api/mixes/cover/<key>?name=0&colour=none`: the artist of **Made for you** without the colour that ran
into the photo, the three covers of **For now** with plain dark lines between them, and the discs of **Your sound** on a
plain grey, in the same places at every size. The page's own covers look as before. Covers are drawn anew once after the
update.

**What's playing in Navidrome shows (1.4.2).** A song playing in an app that sends its listens to the ListenBrainz
address (Navidrome, Pano Scrobbler and the others) shows under Playing now in Listening while it plays, and is told to
the listener's Last.fm, as the Siansa app's is. Before, nothing showed until the song counted as a listen. The first
message Navidrome sent right after linking could also be refused; it gets in now.

**The address for Navidrome, as copied (1.4.1).** The ListenBrainz address on the page (Listening › Settings › Other
apps) had no `1/` at the end, which Navidrome needs, so linking failed with "Siansa Beats doesn't answer validate-token".
The page now shows and copies it with `1/`, names Navidrome's setting, and has the address without it for Jellyfin and
Pano Scrobbler, which add the `1/` themselves.
Apps already set up keep working.

**Your sound works with an API key (1.1.2).** Signed in to Navidrome with an API key, Siansa Beats couldn't read your
most played songs, so Siansa's Sonic fingerprint, and the mixes made from the sound of what you play most, failed with
"Navidrome's own API takes a password, not an API key". It now finds them on the 60 albums you play most, which a key
can read (a song played a lot from an album you hardly play otherwise can be missed). Nothing to set up again: the
same key works.

**Calmer page changes (1.1.1).** Moving between the page's sections asked Siansa Beats for the same answer twice
each time; now once. Voice and mood, Loudness and Mixes no longer jump down as they fill in: their room is kept, or
their cards show once they're filled.

**Your genre tags count again (0.103.0).** The genres in the Siansa app went by the sound alone, and it got some
wrong: hip-hop as K-pop, Christian rap as Horrorcore, a pop song as House. Now a song with genre tags keeps them, and
the sound only picks which of them it really hears; tags it can't hear, like Christian, stay too. Songs without tags
go by the sound, but only when it's sure. The Genres page has a new **How genres are picked** card to change how sure,
or to leave the tags out. Nothing is analysed again: the genre list changes at once.

**A place for the Siansa apps' backups (0.102.0).** Siansa Beats can keep the backups of the phone and TV apps:
the last 7 of each device, under **Settings › Access › Backups**, with whose each is, when the newest came and how big it
is, and a **Remove**. A backup is locked on the device with a backup password before it leaves it, so nothing
here can read one, the music servers' passwords and keys in it least of all, and anything that isn't locked that
way is refused. The password never comes here: a forgotten one can't be reset, only a new backup made. For the
app: `GET`, `POST` and `DELETE /api/v1/backups` and `GET /api/v1/backups/file`; the apps themselves offer it from a
later version. The page's own list of every listener's backups, and its Remove, are only for who's signed in on the
page: a device's key reaches the backups of the listener it names, never the whole list.

**Built from wheels only, every version pinned (0.101.4).** Every `pip install` in the image and in the checks now
takes ready-made wheels only (`--only-binary :all:`), so no package runs a setup script of its own while it's installed,
and every version is pinned exactly (the two TensorFlow stages took any numpy below 2; now 1.26.4, the one they got).
Beat This! comes from the authors' own wheel on PyPI, pinned by its hash, instead of a source archive from GitHub
that pip had to build: the code is the same, file for file. The demo's requirements are locked with their hashes, and
the Navidrome plugin has its `go.sum`. Nothing changes in what Siansa Beats does. Because the image's first layers
changed, the next update downloads the whole image once.

**The library list and the vocals box no longer count every song at each ask (0.101.3).** On 47,000 songs the
library list (GET /api/libraries) took half a second each time and the page asks for it twice as it opens; the
settings' vocals box (GET /api/vocals) took 0.3 to 0.4 s and was asked four times in three seconds. Both counted
over every song anew. The libraries' song counts are now kept until something is written, and the vocals box uses
the counts the Overview already keeps. Which libraries are ticked and what each is left out of is still read at
each ask, and after a change to the vocals' settings the counts are worked out then and there, as before. On a big
library the counts themselves can be a few seconds behind a change.

**Devices with access: one line each (0.101.3).** Under **Settings › Access** every device was a block of grey
text (what it is, when it was added and by which, when it was last used and by which app) with its Remove in the
middle of it. Each is now its name and **Remove** on one line; tap the name and the rest opens under it. The
paragraph on how a TV, a phone or another app gets its key is folded under **How a device gets access**.

**The artist list, Genres and the style models open without the wait on a big library (0.101.2).** On 47,000 songs
the artist list took 2.2 s at each opening (every song was read three times: for the letters, the total and the
page), Genres 1.5 s and the style models 1.0 s. The artist and album lists are now read once and kept until
something is written; a letter or a next page is taken from the kept list. Where the list takes more than half a
second to read, a change (a song added, analysed or failed) shows a few seconds later, at a look after the one
that set the reading off, not at that look itself. A search, or one artist's albums, is read as
before. The style models' counts are kept as the Overview's are. And a kept number is only waited for when it has
changed and can be there within half a second: one that has merely got old, or takes longer than that to work out,
is handed out as it is and worked out again behind the answer (Genres waited half a second each for two that take
0.8 s and 3.5 s). All of these, and the cover samples, are made ready after a start, before the page is opened.

**The page's status no longer waits behind the counts on a big library (0.101.1).** On a library of 47,000 songs
the Overview's numbers (GET /api/status, asked every few seconds) took 1.2 s each time, and other pages waited with
it. The counts over all songs take a second or so there; anything written anywhere set all of them off again at
each ask, they held the database's readers, and every small read (the settings each request looks at) waited its
turn behind them. Now the settings are answered from memory until something is written, a count that is slow to
work out is worked out again at most every few seconds, no more than two of them at once, and the status doesn't
wait for one known to be slow: it hands out the last numbers and the new ones are in a later answer. On a quick
database nothing changes. A wrong password no longer holds the kept numbers up while it's checked. At debug the log
names each number that took 0.1 s or more to work out.

**The Mixes page's other times of day are ready before you look, and a huge animated cover no longer holds a picture up
(0.101.0).** Tapping another time of day on **Mixes** (Morning, Evening, weekdays or weekend) made its mixes on the
spot, one to four seconds, with the AI's names and covers up to twenty seconds behind. Every time of day is now made
in the background, with its names and its covers, soon after a start and whenever the day, your listening or a
setting changes: a tap shows them at once. With AI names on, that asks the AI for each time of day once a day (about
ten small requests each for names and covers), where before it was only asked for the times you looked at. And an
animated cover (one here is 139 MB) is no longer downloaded whole to show its first frame: Navidrome gives an
animated WebP or PNG as it is whatever size is asked, so Siansa Beats now stops the download once the first frame is
in (about a megabyte of that one).

**Devices with a key of their own, added safely over the network (0.97.0).** A phone is added as a TV is: Siansa's
Settings › Services › Siansa Beats › **Add this phone** opens the page here in its browser. Nothing secret crosses the
network now: the TV or phone puts its **public** key in the code (made for that one code; its private half never
leaves it), the key Siansa Beats makes is encrypted to it (ECDH P-256, HKDF-SHA256, AES-GCM), and only the device itself,
with its new key, can say it has it. The page and the device show the same six-digit number, worked out from that
public key, so a request changed on the way wouldn't match. **Make a key** under Setup › Access now makes a named key
for one app or phone, listed with the TVs and phones: each says when it was last used and by what, and **Remove** stops
only that one. The one key every app shared before is listed too, with when it was last used, until you remove it.
This page's own password still crosses your home network as it's typed unless Siansa Beats is behind HTTPS.

**TVs added from their QR code (0.96.0).** On a Siansa TV, Settings › Siansa Beats shows a QR code. Scan it with your
phone on the home network: it opens **Add this TV** here (sign in first when the page has a password), and one press
gives the TV a key of its own, which the TV picks up within a few seconds (Siansa Beats connects to nothing itself; a
key its device hasn't confirmed having within ten minutes is removed). The TV then uses everything Siansa Beats does
(it has a switch for each), with nothing typed on the TV. Each is listed under Setup › Access with **Remove**. A device
is added, and picks up its key, only from the home network (the request and every proxy it came through on a private
address), and only a browser signed in on the page can add one.

**A log of the apps' requests (0.95.0).** The log has a line for each request an app makes: who, from which app and
phone, what, the answer, its size and how long it took. Pictures are counted once a minute, and the page's own
questions show only with Debug details. A slow request no longer makes a warning each: a request that keeps being slow
does, once. See [Requests in the log](#use-it).

**A quieter start (0.94.1).** Two things done at every start are done once now. Songs whose saved beats were empty
were "worked out again from their saved beats" each time, and never were: each is analysed once more from its sound
(in case the beats went missing), and a song that fails then shows as failed. How often the sound agrees with the
tags' genres is kept, and counted again only when a song's tag or sound genres change; reading the library no longer
rewrites tag genres that didn't change.

**Concerts taken out (0.94.0).** Listening › Discover › Concerts, its settings and `GET /api/v1/concerts` are gone.
On the first start, the concerts kept here, the town and the SerpApi key are removed from the database.

**A quieter status (0.93.3).** The Overview's status no longer waits half a second for its numbers each time (0.2 s at
most), counts the vocals and the songs to hear again behind the answer too, and a slow answer's log line says what the
rest of the time went to.

**A quicker Overview (0.93.2).** Siansa Beats' status, asked every two seconds while its page is open, counted the
queue, the fingerprints and the bad blends anew each time: 2 to 4 seconds an answer on a big library. They're now kept
and worked out again behind the answer, as its other numbers are.

**Each listener's own Last.fm switch (0.92.0).** Under Listening › Settings, a listener connected to Last.fm has a
"Send to Last.fm" switch. Off, nothing of theirs goes to Last.fm (not their listens, what's playing or a heart), and
they stay connected. Listens from while it was off are never sent. So a child's listening can stay here, for their own
mixes, without reaching anyone's Last.fm.

**Mix covers from the listener's own songs (0.91.3).** With more than one music server, mixes are also made ahead
from each server's library, and they had the same names as the listener's own. So a cover could show another
library's albums (another user's, a children's library). Each server's mixes are now kept apart, and a mix made again
later in the day keeps its new songs, so its cover shows them.

**Listening's settings behind a cog (0.91.2).** With Discover, Listening had five tabs, which wrapped onto two lines
on a phone. Settings is now the cog in the corner of Listening's heading (press it again to go back to where you
were), and the four tabs fit on one line.

**Discover, steadier (0.91.1).** Listeners are worked out one after another at Deezer's pace, never side by side.
If Deezer stops answering partway, what was kept stays instead of empty lists, and it isn't tried again for half an
hour. A whole album named after a song you have as a single now counts as missing, and a sequel ("Greatest Hits II",
"Vol. 2") is another album.

**Discover, worked out here (0.91).** The Siansa app's Discover page (artists like yours, new releases and missing
albums) is worked out here instead of on the phone, and shown on **Listening › Discover** too. Once a night, after
3 am on your clock, for each listener whose app asked for Discover in the last two weeks (or who opened it here):

- **Who it goes on:** your 25 most played artists. The last 30 days count most and all your listening a little, so an
  artist you've played a lot this month leads to more suggestions, and old favourites still come.
- **Artists like yours:** the artists Deezer lists as related that the library doesn't have, each scored by how much
  you play the artists it's like and how near it is to them. **Not for me** in the app hides one for good.
- **New releases:** what your 12 most played artists put out in the last 90 days that the library lacks, singles too.
- **Missing albums:** for your 20 most played artists, how many of their albums and EPs the library has, and the
  ones it lacks. A deluxe edition or a remaster is the album you have; a single of a song you have isn't missing.

Each says which music servers its artists' songs are on, so the app can leave one server's music out (the kids') with
nothing worked out again. Deezer is asked only for artists' names and its own ids, about 70 questions a night per
listener; no listens or library leave Siansa Beats. Previews (30 seconds) are asked of Deezer when they're played.
**Look again now** on Listening › Discover works it out at once.

**Covers kept and ready (0.90).** A mix's cover is drawn once and kept in the data folder (`mix-covers`), so a restart
draws none again and a cover asked for again is a file read. The covers of the mixes of now are drawn in the
background as soon as the mixes are made and named, in the sizes the page and the Siansa app ask for, before anyone
looks; another time of day's are drawn when it's looked at. The AI's names and cover designs are kept too, so a restart
doesn't have every mix named and designed again. On the Mixes page a cover waits for the AI's name instead of being
shown, then replaced; it fades in on a plain tile, and a refresh that changes nothing leaves every picture where it
is. Covers are let go of a day after their mixes. A changed cover on the music server shows in the next mixes.

**Quicker looks at other times, a heading of its own, and cleaning that says what it does (0.89.1).** On Mixes, a
tap on another time of day marks it at once and no longer waits for the AI's names (six to nine seconds each): the
mixes show with their own names and take the AI's a few seconds later; a time looked at before shows at once. A cover
is drawn once and given again without its pictures being fetched and read each time. The Mixes heading no
longer shows Listening's artist picture: it has two colours of its own, a different pair for each day of the week.
**Clean database** never says songs go when they don't: for a library kept for part of the analysis (loudness alone,
say) the leftovers of the other analyses are listed under *Leftovers to clear (no song is removed)*, and the button
says **Clear leftovers**.

**Mix settings made easy, and a cover style for each group (0.89; the cover styles until 1.4).** Mixes › **Mix settings** is now five tabs,
*Mixes*, *Covers*, *Songs*, *Timing* and *Siansa app*, each a few cards whose settings are always in view: a switch, a
number with − and + a finger wide, a slider. Nothing has to be opened first, each change is saved as it's made, a
changed card has its own **Reset**, and **Make the mixes again** stays at the foot of the screen. It's made for a small
phone as much as a desktop. Under **Covers**, *For now*, *Made for you* and *Your sound* each have their cover style,
picked by tapping a small picture of it: **Automatic** (the AI's choice, or Siansa Beats' own), **A mix of all** (a
different style for each mix of the group) or one of the nine styles for all of them. *Your sound* starts on **Each its
own**, where On repeat, Rediscover, New for you, Your sound, Deep cuts and Forgotten artists keep the style chosen for
each. A cover choice changes the picture only: the songs of the mix stay. The one style for "every other mix" (0.88) is
For now's and Made for you's now. The small pictures are drawn by Siansa Beats from made-up art
(`GET /api/mixes/cover-samples`).

**A cover style for each mix (0.88, until 1.4).** Under Mixes › Settings › **Covers** each mix that's always there has its own
style, and every other mix shares one. Four styles came with it: **Artist collage** (up to ten artists' pictures as
overlapping discs), **Albums and artists** (albums as tilted cards, artists as discs, on colour and lines), **Black
and white mosaic** (covers in black and white with one tile of colour) and **Cover burst** (covers flying out from
the middle over rays and a star). As set to start with: On repeat an artist collage, Rediscover slices, Your sound
albums and artists, Deep cuts the mosaic, New for you the burst; Forgotten artists and every other mix are "Chosen
for the mix" (the AI's choice, or Siansa Beats' own). A style made of many pictures asks the music server for more
of the mix's songs (up to 40) the first time.

**Covers from the mix's own art (0.87, drawn otherwise since 1.4).** A mix's cover is now made from its own pictures: up to four different
covers of its first songs' albums and its first artist's picture, as your music server has them (fetched once and
kept in the data folder, as for Listening), in colours read from those pictures. Five styles: **duotone** (one picture
in two inks), **collage** (three covers overlapped on bold colour), **backdrop** (a cover on its own blur),
**halftone** (a picture as printed dots) and **slices** (the covers cut into strips). Still no image model: Siansa
Beats draws them with Pillow and numpy, in about a tenth of a second, and the Siansa app only fetches the picture.
The AI's part changed with it: it's told each mix's name, genres, energy and mood, never sees a picture, and chooses
the style, whether the artist or a cover leads, and inks of its own if it wants them. Without AI the style is picked
for the mix here. A mix whose songs have no pictures, or whose server is away, gets the plain shapes cover described
next; mixes kept before 0.87 get a style too.

**Covers for the mixes (0.85, drawn otherwise since 1.4).** Each mix has a cover drawn by Siansa Beats itself: a background, a few colours and
a few plain shapes (circles, rings, bars, waves, lines, triangles), with the mix's name across the bottom. There's no
image model: drawing one takes well under a second on any machine, with no GPU and nothing to download. The design
comes from the AI set up under Settings › AI when there is one (asked once for the mixes it just named, with each
mix's name, genres, energy and mood: never its artists, your name or your listening), and from the mix's own energy
and mood otherwise. Only colours, known shapes and numbers in range are taken from the AI's answer; anything else in
it is ignored. A mix keeps its cover: the design is kept with the mix. **Covers designed by the AI service** under
Mixes › Settings turns the AI's part off. Each mix in `GET /api/v1/mixes` says its `cover`
(`api/mixes/cover/<key>?user=&v=`; add `size=96`, `300` or `640`, and `name=0` for the cover without the mix's name on
it, as the Siansa app asks since 0.86.1: it writes a card's name itself), the page's Mixes shows it, and an OpenSubsonic app
gets it as the playlist's cover (`getCoverArt`), where it got the first song's before.

**The app's plans, by the AI here (0.57).** The Siansa app asks the AI set up under Settings › AI for its own playlists too: the
title, sound search, line and sound words to steer by of its vibes, Today's mix, Flow's words and the mood radios
(`POST /api/v1/plan` with the app's `brief`; `features.plans` in the capabilities says whether it can). The app then
needs no AI service of its own, and switches its own off. Only what the app writes in the brief is sent: the moment,
the time slot or the listener's words, recent plays and the sound words the search knows, never a name.

**The AI's pick for close DJ blends (0.76).** When the app's Smart blends find two or more ways to mix one song into the
next that fit about as well (a bass swap, a drop swap, a long blend, a filter fade), and the listener has switched on
*Let AI pick close blends* in the app, it asks the AI set up here which sounds most natural (`POST /api/v1/blend-pick`;
`features.blend_picks`). Only numbers about where the two songs meet are sent (tempos, how well the keys mix, how sure
the beat is, the bars without bass or voice at each end, how loud each end is) with each way's name, bars and why;
never a song, artist or listener. The AI answers with an id, at temperature 0. The app asks a minute ahead and plays
its own first choice whenever there's no answer in time, or no AI.

**Where the vocals are, for DJ blends (0.60).** So a blend never lets two singers be heard at once, Beats pulls
the voice out of each song's first and last 96 seconds (the whole song when it's short) with Hybrid Demucs, and marks
bar by bar where someone sings. The app gets, with each song's profile (`/api/v1/profiles`): `vocals`
(`separated`, or `none` for a song the voice model calls instrumental), where the first vocals start and the last
end (`intro_vocal_ms`, `outro_vocal_ms`), the bars from each lock to them (`intro_vocal_free_bars`,
`outro_vocal_free_bars`), every sung stretch (`vocal_sections_ms`) and what was heard (`vocal_heard_ms`). A frame
counts as sung when the vocal stem is within 18 dB of the song's loud vocals, over -48 dBFS and at least 6 % of the
music's energy there; breaths are filled and blips dropped; a bar is sung when a quarter of it is. It runs when
nothing else is analysed, a few seconds a song on a GPU (much longer on a CPU), and lets the model go after 10
minutes idle. **It's optional and off until switched on** (0.61.4): **Settings › Analysis › Vocals for DJ blends › Find vocals**,
with a warning that it takes much longer than the rest of the analysis and, once there are any, how long a song has
taken on this machine for its vocals against the rest of its analysis (the medians of the latest 100). It's also a
step of **Get started** on the Overview, marked optional. Switched off, nothing more is separated (a song being
separated finishes first, and Only vocals ends); the vocals found stay in use, and DJ blends work without them.
**Settings › Analysis › Vocals for DJ blends › Only songs with vocals** (ticked by default) separates only the songs
the voice model scores 0.05 or more as sung (0.3 until 1.10.0), and keeps the rest as instrumental without reading them; unticked, every
song is separated (also those kept as instrumental before). Each library has a **Vocals** pill under Libraries to
leave its songs out (a library of podcasts or DJ sets, say; 0.60.1). The Overview has a **Vocals** card like the
others, with the model and how many songs are done, and says in **Now** which song's vocals are being found (0.60.2).
**Only vocals** (in the same box) pauses the rest of the analysis and finds the vocals now; the
rest carries on by itself once every song's vocals are found, or with **Carry on**. **Start over › Vocals again**
finds every song's vocals again, the vocals known staying in use until each song is done. A song without
a steady beat at its start or its end, which the app never blends beat on beat, is kept as failed ("No steady beat, at
the start or the end, to mark the vocals on"), so it doesn't hold up the rest
(0.60.3: such songs, newest first, were asked for again every round ahead of all the others). Songs that can't be
done yet (their beats or voice not known) are stepped past, and looked at again once the list has been gone through.
The Overview's **Now** has one bar for whatever is being worked on: the kind of analysis and how far it is, the song
and its step (for vocals: getting the file, separating the voice, marking the bars), or why the vocals wait.

**Voice and mood on the page (0.52).** The Overview has a card for it (songs scored of the songs with a sound), and
the menu a page: how many songs are sung by a woman, by a man or instrumental, as one bar; each mood, danceable,
acoustic and electronic with its songs against the whole library; and MIREX's five groups by plain names, each song
in the group it fits best. A line opens its songs, the most sure first, 50 at a time; "Least sure" and "Not sure"
(shares from 40 to 60 %, on both sides of the line) show the ones most likely wrong, to check by ear. A song's page
links to the lists it is in.

**Start analysis on the Overview (0.82).** The Overview's button is **Start analysis**, the same one as under
Libraries ("Check what's new" before): it makes the checks, shows each one, then reads the libraries you switched on
and analyses what's missing. One bar shows what's being worked on (it moves while checking and reading, and counts
songs after). Under it is the analysis log, only while something is being analysed (0.88.1). With no library switched on it sends you to Libraries.

**One catch-up job (0.81).** Songs analysed before an update can lack something the update brought: their ends'
key and sound, their map, how they sound. Each of the three had a job of its own that downloaded the song for itself,
and two had to be kept off the same song. Now one job reads what's kept of each song, sees what it lacks, and
downloads it once for all of it; a song that lacks nothing is never downloaded. Nothing is measured differently, and
nothing in the database changes, so an update needs no migration and an older version still reads it. A loudness
that's known is no longer replaced by a failure when the server is away while a song's ends are fetched: the song
keeps what was measured before. Styles and vocals keep their own jobs (they hear songs in groups, on their own
models).

**Running out of memory (0.80.1).** With every model loaded and two songs in hand, Siansa Beats holds 2.5 to 3 GB,
so `docker-compose.yml` now gives it 4 GB (`BEATS_MEMORY` changes it; it was 3 GB, which the system sometimes found
it over, and stopped it). Three more things keep it running where memory is short:

- **One song at a time when memory is tight.** At three quarters of the container's limit, the next song isn't
  decoded and heard while the model has this one; the log says so once.
- **Very long files can be left out.** A two-hour mix in one file is decoded and heard whole, which can take more
  memory than the container has. Every song is analysed unless you set a limit: `BEATS_MAX_MINUTES=60` leaves out
  songs over 60 minutes, which then show under failed with why. Not set, or `0`: no limit.
- **No restart loop.** A song Siansa Beats was stopped on goes back in the queue once. Stopped on it a second time,
  the song is failed with why, and the queue carries on with the next.

The log's first lines say how much the container may hold, and Activity warns when that's under 3 GB.

**Memory (0.34).** The models are loaded by the first song and let go again after 10 minutes without a song to
analyse (the Activity list says so, with the memory held before and after); the next song loads them again in a few
seconds. What a song needed is handed back to the system when it's done. The log says how much memory is held at the
start and each time the models go, and `/api/status` has it as `memory_mb`. On a GPU, the GPU's own libraries stay
with the service once a model has used it (CUDA keeps them until the service restarts), so it rests higher there
than on the CPU.

## On TrueNAS with a GPU

Beat This! runs much faster on an NVIDIA GPU. The **cuda** image (`ghcr.io/echovaultstudio/siansa-beats:cuda`) has
the GPU build of PyTorch; with `BEATS_DEVICE=auto` (the default) it uses the GPU when the container is given one,
and the CPU when it isn't. The page's first pill says which, with the GPU's name.

1. **The NVIDIA driver on TrueNAS** (once): Apps › Configuration › Settings › tick **Install NVIDIA Drivers**,
   Save. `nvidia-smi` in System › Shell should then list the card. (Driver 525 or newer; TrueNAS's is.)
2. **Know your libraries**, as in step 1 above.
3. **Install it:** Apps › Discover Apps › ⋮ › **Install via YAML**. Name it `siansa-beats`, paste
   [`truenas.yml`](truenas.yml) (or [raw](https://raw.githubusercontent.com/echovaultstudio/siansa-beats/main/beats/truenas.yml)), fill in the values marked `<…>` (Navidrome's address, user and password),
   and Save.
4. Open **http://\<TrueNAS\>:8090**. After the first song, the pill says **Model final0 · GPU** and the card's name.
   If it says CPU and a warning appears at the top, the container didn't get the GPU: check step 1, and that
   `deploy: … driver: nvidia` is in the YAML.

**Its icon on TrueNAS (optional).** An app installed from YAML shows TrueNAS's own icon, and the YAML has no place
for one: TrueNAS keeps it in a file of its own. To give Siansa Beats its icon:

1. System › Shell, then `sudo -i`.
2. `vim /mnt/.ix-apps/app_configs/siansa-beats/metadata.yaml` (the folder is the name you gave the app).
3. Press `i`, and under `host_mounts: []`, in line with it (two spaces in), add:
   `icon: https://siansa.app/beats-icon.svg`
4. Press `Esc`, type `:wq`, Enter.
5. In Apps, open Siansa Beats' **Edit**, and **Save** without changing anything: the icon shows from then on.

TrueNAS writes that file again when the app is edited or updated; if the icon goes, add the line again.

On another Docker server with an NVIDIA GPU and NVIDIA's container toolkit:
`docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d`.

- `BEATS_DEVICE`: `auto` (the default), `cpu`, `cuda`, or `cuda:1` for the second GPU.
- `BEATS_FLOAT16=1`: half precision on the GPU. Faster and lighter on memory, but its readings can differ slightly
  from the full precision the model was tested in; compare a few songs before keeping it on.
- The song is decoded on the CPU either way (ffmpeg); only the model runs on the GPU. The GPU's memory is handed
  back after each song.
- GitHub's runners have no GPU, so the cuda image is tested there on the CPU. Its first run on a GPU is on your
  TrueNAS: the Activity list says where the model loaded and how long each song took.

## Use it

The page shows one page at a time, picked from the menu on the left (on a phone, behind the ☰ button; on a wide
screen the ☰ folds the menu away and back, and the choice is remembered), in five groups.
The button at the top right says whether everything works (a green dot, "All working"); tap it for your music
servers, the models and how the app connects. A grey dot there is something not in use (a model not loaded yet):
nothing to look at, and it doesn't count against "All working". With a password set, **Sign out** is there too.
Each page has its own address (`#songs`, `#loudness`…), so Back and bookmarks work:

| Group | Page | What's on it |
|---|---|---|
| Analysis | **Overview** | What's being done now, and a card for each thing analysed (beats, loudness and key, genres, sound, voice and mood, vocals): how far it is and what measures it; **Start analysis** checks everything, shows the checks, then reads the libraries for new songs and analyses what's missing (nothing already analysed is done again), with one progress bar and, while it runs, the analysis log under it |
| | **Libraries** | A row for each library: a switch to analyse it and what it gets (beats, loudness, sound, genres, vocals), and Start analysis (with its checks). Nothing else (0.83) |
| | **Browse** | Find music without a long list (0.84; "Songs" before, every song in one table): **Artists**, **Albums** or **Songs**, by a search or a letter, 25 at a time with **Show more**. An artist opens its albums, an album its songs, and a song its page (its beats, loudness, fades, key and genres). **Only what needs a look** shows the artists or albums with a failed song |
| Your listening | **Listening** | This month beside the last, how you listen over all your history (My profile), and any month or year (Time machine), with charts |
| What Beats found | **Your music** | One page with five tabs (0.83; five pages before). **Loudness**: how loud the songs are and how they start and end. **Keys**: each song's musical key. **Genres**: the genres heard from each song's sound, their descriptions, and every genre by songs. **Voice and mood**. **Similar music**: a song to try, with the albums and artists like it. The Siansa app reads all of it; nothing to set up |
| Service | **Settings** | Six tabs (0.83; "Setup" before, one long page). **Servers**; **Analysis** (the models, the genre model, tempo changes, vocals and Only vocals); **AI**; **Access** (the page's password, the app's key); **Connect apps**; **Maintenance** (Clean database, Debug details, Help improve Siansa Beats and Start over) |
| | **Activity** | What was done, newest first; **Show detail** is the service's log (Debug details are switched under Settings › Maintenance). Tabs: **Bad blends** (the song changes marked as bad in Siansa Dev: a testing tool) and **Debug report** (the one file to send when asking for help) |

The old addresses still open the same thing (`#setup`, `#log`, `#blends`, `#keys`…). The Overview has one feed (the analysis log, only while something is analysed) and, under the tiles, each job in detail with its time left; that list was under Libraries.

### Several music servers, and several users of one

Siansa Beats reads **Navidrome, Emby and Jellyfin**, as many as you have (0.23.0). Add each under
**Settings › Servers**: its kind, a name, its address, a user name and password, or for a Navidrome that offers them
(0.65 and newer) an API key in their place (0.100). **Edit** changes one (its name, or with its password or key its
address, user or sign-in). It's only kept once it answers and takes the login (**Test** asks
without adding, and says why when it can't). Then tick its libraries under **Libraries**: they're read in the
background, and the page shows which library is being read and how far.

- The address can be pasted as the browser shows it (`http://nas:8096/web/index.html#!/home`): it's cut back to the
  server's own, and an Emby that answers under `/emby` only is found there.
- An Emby or Jellyfin user without a password: leave the password empty.
- When a test fails, the page and the log say why: nothing at that port, not that kind of server (Jellyfin chosen
  for an Emby), an untrusted certificate, or the user name or password refused.

- **A listener's mixes and sound are made from their own server (1.5.4).** With two servers (a main login and a kids'
  one), a listener's mixes, Portal, On this day and listening numbers are found among the songs of the server whose
  login has their name, whatever its capitals; when no login has it, of the server that has the most of the songs they
  played. The page does so whichever server it shows; an app that names a server gets that one, and one that names
  none gets the listener's own, where it got the default server's before: a kids' listener then got mixes of the main
  library's songs, and an empty Portal on the page.
- **A song two servers have is analysed once.** When a server's library is read, each song is looked for among the
  songs already here: by its file (the same path, or paths that end alike, as each server has the music folder under
  its own path: `/music/Artist/Album/01 Song.flac` and `/mnt/media/music/Artist/Album/01 Song.flac`), then by its tags
  (title, artists and album), then by title and album when the lengths agree. Lengths more than 3 seconds apart never
  match. A song that can't be placed for sure is analysed as a new one: never guessed. Activity says how many were
  found and by what ("4,012 already analysed from another server (4,012 by their file)"). So pointing Emby or Jellyfin
  at the folder Navidrome has costs a read of the library, not days of analysis.
- **Navidrome's real paths** come from its own API (the one its web page uses), with the same user and password: the
  path in the Subsonic API is made up from the tags unless the player is set to report real paths. Signed in with an
  API key (0.100), that API isn't open to Siansa Beats, so the key's player is the one to set: **Report Real Path** on. A read asks for the
  paths of the songs that have none kept, and for every song's once a week (0.46; asking for all of them at every
  read took most of a read on a big library).
- **Another user of the same server** is added the same way (same kind and address, another user name): it sees the
  libraries that user may, and its songs are the first user's by their ids.
- **The menu's Music server switch** (shown once there are two) picks whose songs the pages show: the overview's
  numbers, the libraries, the table, the genres and the loudness are that server's alone.
- **The default server** is read first and is the one the Siansa app is answered for when it doesn't name one (an app
  from before 0.23). **Make default** changes it.
- **Removing a server** forgets the songs only it had; songs another server has too stay, analysed.
- No password is kept as it's typed (see "Secrets" below), and none is ever shown, logged or put in the debug
  report. Emby's and Jellyfin's token is sent in a header, never in an address. Nothing is ever written to a server.
- What songs sound like (below) is answered for each server in its own ids.
- **Similar albums and artists are found among that server's own music** (0.44.1): a Kids login beside the main one
  gets the Kids library's albums, not the main one's. The Siansa app names the login the songs belong to.
- **Listening** says, beside a listener's name, which music server's login it is (or where its listens came from),
  so two listeners of one name can be told apart.

### Other apps: Siansa Beats as an OpenSubsonic server

Any app that plays from an OpenSubsonic server can use Siansa Beats (0.70). In the app, give **Siansa Beats' address**
as the server (`http://<the server>:8090`) and sign in with the **user name and password of your music server**.
Settings › Connect apps shows the address.

| The app asks for | Answered by |
|---|---|
| Browsing, search, playing, covers, playlists, favourites, ratings, `getUser`, everything else | Your music server: each call is passed on as it came and its answer comes back untouched |
| `getOpenSubsonicExtensions` | The server's list, with `sonicSimilarity` added once songs have their sound here |
| `getSonicSimilarTracks`, `findSonicPath` | Siansa Beats: songs that sound like one (with how alike, 1 the same song), and a path of songs from one to another |
| `getSimilarSongs`, `getSimilarSongs2` for a song | Siansa Beats: the song's radio by its sound. For an album or an artist, or a song not heard yet: the server's own answer |
| `getPlaylists`, `getPlaylist` | The server's playlists, and your mixes of now as playlists (they change with the time of day, and can't be edited: copy a mix's songs to a playlist of your own to keep them) |
| `scrobble` | Passed on, and kept as a listen here, so your mixes and Listening learn from any app |

- **Your music server checks the login on every call.** Siansa Beats keeps no password for this and adds no user of
  its own: whoever can sign in to the music server can sign in here, with what that user may do there. The page's
  password and the app's key are for the page and the Siansa app, and aren't asked for on this side.
- **The music server must speak OpenSubsonic itself** (Navidrome and the like). Emby and Jellyfin aren't answered
  this way yet.
- **Several music servers:** the address alone is the default server; another is
  `http://<the server>:8090/server/<its name>`.
- **Mixes** are made for someone with listens here: from the Siansa app, from an export, or from an app signed in
  this way. A new listener has none until a few songs were played.
- Song entries are the server's own, asked with your login, so favourites, ratings and play counts are yours.
- JSON, JSONP and XML, as the app asks; parameters in the address or in a form (`formPost`).
- Listens from the Siansa app aren't counted twice: it tells Siansa Beats what it played itself.
- To switch this side off: `BEATS_OPENSUBSONIC=off` ([Settings](#settings)).

### Scrobbling from other apps (ListenBrainz)

Siansa Beats takes listens the way a ListenBrainz server does (1.1, issue #274), so a player or tool that can send
to ListenBrainz, and lets you change its address, can send to Siansa Beats instead. The address:

    http://<the server>:8090/apis/listenbrainz/1/

Some tools add the `1/` themselves and want the address without it: the table says which.

**A token for each listener.** On the page, **Listening › Settings › Other apps**: type whose listens they are (the
name the Siansa app scrobbles as, your music server's user name) and **Make a token**. The token is shown once:
paste it into the tool. It says whose listens they are, so each person in the house keeps their own history; make one
per tool, so one can be removed on its own. Only its hash is kept, and it opens nothing else (not the page, not the
app's side).

| Tool | Where to set it |
|---|---|
| **Navidrome** | `ND_LISTENBRAINZ_BASEURL=http://<the server>:8090/apis/listenbrainz/1/` in its settings, and restart it; then in Navidrome, your user's **Personal › ListenBrainz**, paste the token. Every app that plays from Navidrome then counts. |
| **Jellyfin** | The **ListenBrainz** add-on (from its catalogue), in a version that lets you change the server's address: set it to the address above without the `1/` and give each user their token. |
| **Pano Scrobbler** (Android) | Settings › Accounts › add **ListenBrainz (custom)**: the address above without the `1/`, and the token. It sees what any app on the phone plays: **Spotify**, **Apple Music**, YouTube Music, and the rest. |
| **Web Scrobbler** (browser) | Its settings › Accounts › **Custom ListenBrainz**: the address above with `submit-listens` on the end, and the token. Music played in the browser counts. |
| **multi-scrobbler** | A `listenbrainz` client with `url` set to the address and the token. |

- **Songs that aren't in your library** (a Spotify song you don't own) are kept too: they count in Listening (top
  artists, hours, Time Machine), but not in the mixes, which only pick songs you can play. A listen is linked to a
  song in your library by artist and title.
- **A play sent twice is kept once:** the same listener, artist and title within the song's length. So the Siansa app
  and Pano Scrobbler on one phone don't count a song double; Pano Scrobbler can stay on for everything else.
- **On to Last.fm and ListenBrainz:** listens that come this way are sent on to the listener's Last.fm and ListenBrainz
  like the app's, when they're connected.
- **What's playing now** (`playing_now`) shows in Listening while the song plays. It isn't a listen, so it isn't kept:
  the song counts once the tool sends it as played. It leaves 10 seconds after the song's length; no tool says when a
  song was stopped.
- **In Navidrome, each user links their own account.** What a user plays is sent only with a token pasted while signed in
  as that user.
- At most 1,000 listens in one request. Ten wrong tokens from one address in a minute and it must wait.
- Remove a token under **Other apps** and the tool using it can't send any more. To take away the listens that came
  this way: **Remove listens…** › `scrobbler`.
- How it differs from [signing in to Siansa Beats as an OpenSubsonic server](#other-apps-siansa-beats-as-an-opensubsonic-server):
  that way an app plays through Siansa Beats and gets the mixes as playlists; this way only listens are sent, from
  anything that plays, wherever the music comes from.

### What songs sound like

Siansa asks for songs like a song, a path from one song to another, a blend of songs, mood radios, "your sound",
similar albums and artists, and each song's tempo, key, moods and energy. Siansa Beats answers all of them itself.

**It hears every song itself.** Each song's sound is worked out here while it's analysed (two vectors, its moods and
tags, six feelings, its energy); songs analysed before that could be done are caught up on one at a time while
nothing else is running. Nothing is asked of any other service, and nothing needs setting up. A song's tempo is
always the one Beat This! finds here, and its key this service's own measure.

**Music found by describing it.** "Chill relaxed mellow grooves", Siansa's mood radios, its vibes and their sliders,
cards made from a sound: the image holds a text model (500 MB; loaded at the first search, about 600 MB of memory
while in use, let go after 10 minutes without one) and a catalogue of 109 concepts (genre, instrument, vocals, mood,
production, tempo, era) a search can be steered by.

**Your listening history (0.29).** The **Listening** page is a time machine: all time, a year or one of its
months, with the listens, hours, artists, songs and albums of that time, the most played of each, the days or
months as bars (press one to go there), when in the day and the week you listen, records, the artists heard for
the first time, what's playing now and the last listens. Days and hours are your browser's clock's.

**Three ways to look (0.59).** Listening opens on **This month**: its plays, hours, artists, albums, songs and new
artists in coloured boxes beside last month's (the plays against last month's by the same day), the days as bars
with last month's as a dashed line, the top artists, albums and songs (a small picture for each number one, then
the next ones with a bar of their plays), a listening clock, the weekdays, genres, music by decade, who was new and
records. **My profile** is all of your history: your top artists over time (their plays added up month by month, or
their share), your top 40 artists as bubbles, a listening fingerprint (consistency, discovery, variety,
concentration and replay, the last twelve months over the twelve before), when you listen by weekday and hour,
genres over time, new artists month by month and music by decade. **Time machine** is any year or month: the same
boxes and top lists, with a graph to choose (when, the clock, the week, genres or decades). Every chart says what's
under the pointer. The genres are the analysis's (else the file's genre tag); the decades the files' years.

- **Pictures (0.30):** the favourites of a time (top artist, album and song), the number one of each list, the
  lists' rows, what's playing and the last listens show the cover or the artist's picture. An animated cover
  shows as a still, its first frame (0.34.1). They're the music
  server's own, asked through a song of that album or artist in the library and kept in the data folder (`art/`);
  nothing is looked up on the internet (Discover's pictures, 0.91, are Deezer's). Music that isn't on the server shows a tile in its own colour with the
  name's first letters. Navidrome's stand-in picture (its blue disc, its star) is never shown as a picture.
- **An artist's own page (0.31):** press an artist anywhere on Listening (a row, the favourite, what's playing, the
  last listens, the new artists) for everything about them: plays, hours, their share and rank, songs, albums, days,
  their busiest year, year by year, around the clock, first and last listen, their most played songs, their albums
  and the last listens of them. Its address (`#artist=<name>`) can be kept or shared.
- **Every artist of a song (0.47):** a listen of a song by several artists ("Fred V & Grafix feat. Amy J Pryce")
  counts for each of them, as the music server lists the song's artists (your tags), not for the line they're
  written in; its album is its first artist's. The artists come with the next library read (**Start analysis**
  on Overview does one), and listens kept before are split then too; a listen of music that isn't on the server
  is split when a song here is credited the same way, else left as written. Last.fm is told the first artist.
- **Kept in memory (0.47):** a listener's listens are read once and the numbers worked out from there, with all
  time's ready after a start, so a period opens at once also with a long history. It's about 35 MB for 69,000
  listens, and let go when Listening wasn't opened for 30 minutes; **Settings › Memory** changes that (not at all,
  30 minutes, 4 hours, always). The database stays the only copy that counts.
- **Settings (0.47):** a part of the page for who the listeners are, files and Last.fm. **Listeners** lists every
  name with a history; two that are one person's are joined there (**Join into…**, a listen both have is kept
  once, and it can't be undone).
- **From the app:** turn on **Scrobble to Siansa Beats** in Siansa (Settings › Scrobbling). Each listen is kept
  under the name the app scrobbles as (your music server's user name), so two people have a history each; the page
  has a listener switch when there's more than one. A name is the same whatever its capitals (0.46.1: "Max" typed on
  the TV is the phone's "max"), so one person's listens stay together and go on to their Last.fm; listens kept
  apart before are joined at the start.
- **From a file:** an export of Koito (its own JSON), of Last.fm (the JSON or CSV of an export tool, e.g.
  lastfm.ghan.nl/export) or of ListenBrainz. Choose the file and whose listens they are. A listen that's here
  already (the same listener, second, artist and title) is kept once, so a file can be brought in again and two
  services' exports of the same years don't count double. A listen is linked to the song here by artist and title.
  Last.fm's exports don't say how long a song is: the hours then use the song's length from the library or another
  listen, else 3½ minutes, and the page says for how many.
- **On to Last.fm:** per listener, with their own Last.fm API account (key and shared secret) and one sign-in. New
  listens from the app are sent on in the background, and again later when Last.fm can't be reached; listens from a
  file never are, nor ones older than two weeks (Last.fm turns those away). The key, secret and session are kept
  encrypted, the password not at all. Turn the app's own Last.fm scrobbling off then, so nothing is sent twice.
  The app's hearts go on too, as loved tracks (0.29.2).
- **On to ListenBrainz (1.9):** per listener, with the user token from the account's settings page
  (listenbrainz.org/settings). For another server that takes listens the same way (Koito, for one), give its address too.
  New listens from the app and from the apps that send to the ListenBrainz address here are sent on, and what's playing
  now; when the server can't be reached they wait and go later, however old. Not sent: listens from a file, those from
  before it was connected or while it was switched off, and those of apps that play through Siansa Beats' OpenSubsonic
  side (your music server hears of those itself). Before sending, Siansa Beats looks at the account's own listens and
  leaves out a play that's there already, so a song the app or another scrobbler sent isn't counted twice. That needs a
  server that shows its listens, so still turn the app's own ListenBrainz off. Hearts aren't sent. The token is kept
  encrypted.
- **A history brought in without a name** (the "whose listens" box left empty) is offered to the app's listener once
  the app sends something: **Make them max's** joins them (a listen both have is kept once), and sending on to
  Last.fm or ListenBrainz, if it was connected on the unnamed one, moves along, with the app's listens since then.
- **On a phone** the page shows one part at a time (Overview, Top, When, History, Settings; the bar stays in view), long
  lists show their first lines with **Show all**, the Setup cards open by their heading, and **↑ Top** goes back up.

**Songs gone from the server are forgotten (0.27).** When a library is read again (every few hours, or **Read
again**), a song that's no longer on the server goes from here with its analysis, unless another server still has
it. A library that suddenly lists far fewer songs (more than 25 songs and 10% missing at once) is left alone, with a
warning: that's more often a server still scanning or a disk not mounted than a clear-out.

Similar songs are the nearest by cosine distance between their vectors, at most three by one artist and never the
same recording twice. Whose work the models and methods are is said under [Credits](#credits).

1. On **Libraries**, tick the libraries to analyse and press **Start analysis**. It checks everything first (below),
   then reads their songs from Navidrome, queues the new ones and works through them a song at a time; the top shows the song
   and the step (downloading, decoding, loading the model, analysing), and **Activity** what's been done, with the
   time each step took. The first song takes longer while the model loads.
2. **The table**, a row a song:
   - **Tag**: the file's BPM tag.
   - **Beat This!**: the song's tempo, with intro / outro below (the tempo each end holds for most of its 30
     seconds, or **–** when it has no steady beat, as a beatless intro). It's the tempo the song spends most of its time at,
     so a breakdown, a half-time intro or a tempo change doesn't drag it off (the song's page also shows one
     straight line through every beat, as 0.2 gave it). **Bar**: beats a bar, and the share of
     bars that agree. **Steady**: how evenly the beats fall, and the share on a straight grid (a drum machine is
     near 100 %).
   - **Notes**: what the readings say together: whether they agree, or how they relate (**4/3**, **double**,
     **half**…; a misreading is nearly always one of those). An intro or outro at another tempo than the rest of
     the song is noted, not flagged. Genres are only shown: their tags are partly guessed, so they never change a
     reading or a note.
   - **Worth a listen** shows only the songs where readings really disagree (a warning). **Done** shows the songs analysed, **Failed** those that failed.
3. **Tap a song** to open it:
   - play it: **Clicks on the beats** ticks on every beat, higher on each downbeat. If the clicks sit on the kick
     drum, the beats are right; if they drift or fall between, they're not;
   - the clicks come **from the steady grid** when the song is at one tempo: one even grid at the song's tempo,
     lined up with the model's beats, that carries on through breakdowns and quiet intros (as DJ software does).
     Its bars come from a vote of the model's downbeats and then follow every 4 beats, so the phrase can't wander.
     A track off a mixed CD, where the DJ rode the pitch (its tempo creeps, 123.4 to 124.0 BPM, say), gets a grid
     that **follows the drift** instead: its local tempo read every 16 beats and joined smoothly, up to 4 % apart
     (more is a real tempo change, and gets no grid). Its row says "The grid follows a drifting tempo (0.8 %)", each
     end then carries the tempo it plays at there, and the CSV has `grid_drift`. A song whose even grid holds takes
     the following one only when clearly more of its beats sit on it;
   - **a song that really changes tempo** (0.75: a live band that speeds up, a song that slows into its outro) has no
     grid of its own, but each end usually holds one tempo for its 30 seconds: each end then gets **its own grid**
     there (when 80 % of its beats sit on it), so the app can still blend it on the beat. No phrases or lock for
     those ends. Older results get it too, worked out again from their saved beats;
   - **Follow tempo changes** (0.75, Setup, off by default): Beats reads the model's beat scores as one line that
     follows a moving tempo, instead of beat by beat: each beat's place against the local beat length (read from the
     scores themselves), soft where that length is unsure, so a tempo that moves is followed and a soft beat isn't
     lost (CASM, after Zhanhong He, Hanyu Meng and Yaolong Ju). When its count of beats is far from the plain
     reading's, the plain one is kept. The bars are read the same way, every 2nd to 7th beat, with a cost for
     changing the bar's length. It applies to songs analysed from then on; **Start over › Beats again** reads the
     others again;
     Pick **the model's beats** to hear what Beat This! heard; the other set shows as small ticks along the bottom
     of the beat view;
   - **bars and phrases come from the sound too.** While a song is analysed, Siansa Beats measures how loud its sub
     bass, bass, mids and highs are along it (kept small in the database, so it's worked out again without
     downloading the song). In dance music a new section (the bass coming in, the drop, the hats stopping) starts
     on beat 1 of a bar and at the start of a phrase. So the big changes check the model's downbeats: when three or
     more agree on another beat, the bars move there (**Bars moved** in the notes, worth a listen). And the bar of
     every 8 they land on is where the **phrases** start: a green mark in the beat view, ticks along the top of the
     chart, and a third, higher click. When fewer than half the big changes fall on one bar of 8, the song says
     **No clear phrases** rather than guessing;
   - a song is counted at the tempo the model heard: drum & bass heard at 87 stays at 87. The Siansa app counts half
     and double as the same tempo and doubles anything under 100 itself, so it still blends at 174;
   - the beat view shows 8 seconds around what's playing, downbeats in amber with their bar number. Tap it to jump;
   - the chart shows the tempo along the song (amber), the BPM tag (green), and the ends (the first and last 30 s,
     shaded). Tap it to jump there;
   - **Analyse again** reads it once more; **Remove** forgets it (nothing changes on Navidrome).
4. **Export CSV** gives the table, for a spreadsheet.

**The log.** Everything Siansa Beats does goes to the container's log (`docker compose logs -f siansa-beats`, or the
app's Logs on TrueNAS) and to **Activity › Show detail** on the page: starting up, the libraries read, each song
done or failed, errors with their traceback. Tick **Debug details** (under **Settings › Maintenance**, 0.100.1) to add every step of every song with its times and
sizes, what the model and the grid found, and every request to Navidrome with how long it took; it's kept across
restarts, so turn it off when the problem is found (a pill at the top says while it's on). `LOG_LEVEL=debug` turns it
on from the start. Passwords and tokens are never written: Navidrome's login token is taken out of every line.

**Requests in the log (0.95).** Each request an app makes (the Siansa app, the TV, another app through the
OpenSubsonic side) is one line, in the `requests` part: who it's for, the app and phone when it says (`Siansa/1.4.2
(Pixel 8)`), what was asked, the answer, its size, how long it took, and the app's request id, which the app's own log
has too:

    max · Siansa/1.4.2 (Pixel 8) · GET /api/v1/mixes?user=max → 200 · 12 kB · 0.4 s · id 7f3a9c

- **Usual (info):** those lines, the page's changes (Save, Look again), and the pictures sent counted once a minute
  ("Pictures: 120 sent in the last minute"). A slow request says **slow** on its own line.
- **Debug details:** every request too: each picture and the page's own questions every few seconds.
- **Warnings** stay for what needs a look: a request that failed here, and a request that keeps being slow (3 times in
  5 minutes), said once in one line. Not in the first two minutes after a start, while everything is first worked out.

**When something's wrong or stuck,** **Download debug report** saves one file with the versions (torch, CUDA, the
GPU), the setup (addresses, never passwords), the status, where each part of the service is right now (a stuck one
shows the line it waits on), the latest activity and the log. **Download log** saves the log alone. Send either.

**Back** (the browser's or the phone's) closes a song, and the **Siansa Beats** logo goes back to all the songs.
A song's address (`#song=…`) opens it straight away.

**Section marks.** While a song plays, tap **Section starts here** (or press **M**) on every drop, breakdown or big
change you hear. Each mark shows the bar it's nearest the start of, and whether it falls on a phrase start; tap it to
hear it again, ✕ to take it away. Marks are kept through analysing again, show as ◆ in the table, and go out with
**Download data**: they're what the phrase rules are checked against. About 20 songs with their drops marked is
enough.

**Download data** gives every song's beats and sound levels as one file (a few MB; song names and genres, no
addresses or passwords): what the grid and phrases are worked out from, to tune them on real music.

**Trying the dev version.** New work goes to the `dev` branch first and is published as `:dev` (CPU) and
`:dev-cuda` (GPU): put that tag in the YAML instead of `latest` / `cuda` and restart. It keeps the same data; going
back to `:cuda` keeps it too.

**Start analysis checks everything first (0.40).** Before a song is read, six checks run and are shown as a list under
the button, each ✓, ! (analysis goes ahead; something to look at) or ✕ (nothing starts; it says why):

- **Music server**: it answers, and nothing is ever written to it. A plain-`http://` address outside the home (a
  public IP or domain) gets a !: the login crosses the internet unencrypted.
- **Libraries**: every ticked one still exists on the server; how many of their songs are known so far.
- **Database**: SQLite's `quick_check`, and rows left behind by removed songs are tidied away. A damaged database gets a
  ✕ (stop the container and restore `beats.db` from a backup).
- **Disk**: free space where the data lives (✕ under 500 MB, ! under 2 GB), and temporary song files from a run that
  was cut off are removed.
- **Models**: every file in the models folder is fingerprinted (SHA-256) the first time a version is checked and
  compared each time after: a changed or missing model file gets a ✕ (pull the image again), since a model that
  isn't the image's gives wrong answers for every song. Models not in the image get a !.
- **Safety**: the page has a password (! when not: anyone who reaches the port can change everything), the app has its
  key, and no secret is left in the container that it no longer reads.

A song's file is never downloaded past 2 GB (enough for a two-hour FLAC mix): a stream that doesn't end, or a server
sending something else, can't fill the disk. The last report is kept and shown again when the page opens.

**What each library gets (0.40).** Under the ticked libraries, a row of chips a library: **Beats** (tempo, beats and
phrases, what the DJ blends need), **Loudness & key** (LUFS, fades, the key), **Sound** (moods, energy, similar music
and the search by words) and **Genres** (the 400 styles by sound). Tap one to leave the library out of it, crossed
out, and press Start analysis: a library of two-hour mixes can keep its loudness and skip the beats, which take Beat
This! a long time on such songs. Songs left out of the beats show as *no beats (left out)* and count as settled;
their loudness is still measured on its own. A song two servers have is left out of a task only when every library
it's in leaves it out. Putting a task back queues the songs for it. The Overview's cards count each thing over the
songs a library wants it for (0.47.1): a library with only Loudness on is in **Loudness & key**'s "of" and not in
**Beats**', **Sound**'s or **Genres**', and the numbers follow a change at once.
**Fingerprints** (0.78.4): a library of long DJ mixes can be left out of the song maps. Since 0.78.5 a library
switched off gets no new maps either, and Clean database clears, analysis by analysis (*Left out of Sound*, *Left out of
Genres*, *Left out of Fingerprints*…), what songs still have of an analysis their libraries now leave them out of:
a library of DJ mixes ticked with Loudness alone keeps its loudness, its songs and their files' tags.

**Clean database (0.40; "Tidy up" until 0.82).** Under Libraries, **Find what to clean** asks the server for every
ticked library right now and shows, by name, songs the server no longer has, songs of libraries left out, songs linked
to no server and songs that couldn't be analysed (which are found and tried again on the next read). Looking removes
nothing. Tick the groups and press **Remove**; then, in this order, and listed on the page when it's done:

1. SQLite checks the database. A damaged one is left alone: nothing is removed.
2. A copy from before is kept beside it (`beats-before-clean.db`, replacing the previous copy), opened and its songs
   counted. Without a copy (no room on the disk, say) nothing is removed until you say so again.
3. No job picks up a new song while songs are removed, and a song a job is in the middle of is left for the next
   clean, so nothing is written afterwards for a song that's gone.
4. Exactly the songs shown go, each with everything known about it.
5. SQLite checks the database again, and rows left of removed songs are cleared.

Each look comes with a token good for 15 minutes that the removal must send back, so a stale page, or a request that
never saw the look, removes nothing. A library the server lists at under half the songs it had gets a warning (the
server may still be scanning) and isn't ticked by default. Reading the libraries removes a few gone songs by itself
(up to 25, or a tenth); more than that is left to this, where you see what goes.

**Progress (0.40.1).** Under Libraries, a bar for each kind of work going on: the beats (with the song and its step),
genres by sound (and, after a change of model, how many songs are heard again with the new one, with a rough time
left), loudness and key, the sound, and the libraries being read. Changing the style model answers at once; marking
the songs to be heard again is shown here and under Settings while it runs.

**Libraries.** Each ticked library shows how many of its songs are done. Ticks take effect with **Start analysis**.
Untick one and start to leave it out: its songs not yet analysed leave the queue, the ones done stay, and **Remove
them** next to it forgets them (their beats and marks; nothing changes on Navidrome). The choice is kept across restarts, and the ticked libraries are
read again every 6 hours for new songs (**Start analysis** does it now, with its checks). The next song is downloaded and decoded
while the model works on this one, so the model rarely waits for the network; the top says how long each song takes,
to judge how long a library will. The table shows the first 200 songs, the search finding the rest, and **Export
CSV** and **Download data** take the songs it finds (every song when nothing is searched: for a big library the data
is large).

**Genres from the tags and the sound.** Each song's genres come from its genre tags and its sound together (0.103),
for Siansa's genre list (Search › Genres), genre pages and genre radios:

- One of two models from Essentia (the Music Technology Group, UPF) hears the song and scores each of 400 Discogs
  styles, from Progressive Trance and Deep House to Punk and Boom Bap. **Discogs-EffNet** (2021) is small and quick,
  about a second a song on a CPU, and the one in use unless another is chosen. **MAEST** (2023; 0.39) is a larger
  transformer hearing 30 seconds at a time, markedly more accurate on the same styles and surer of what it hears,
  the better choice beyond electronic music; slow on a CPU (about 4 seconds per 30 seconds heard, a few windows a
  song), quick on a GPU. The page's Settings › Analysis › Genre model picks one, each with what it's good at and what to watch out
  for; a new install asks for it in Get started before its first analysis (0.58). Changing it keeps the choice, and
  every song is heard again with the new model: each song's old styles stay in use until it's heard again, then
  they're replaced (the two are never kept side by side), and going back means hearing every song again. Meanwhile
  genres are partly old and partly new; beats, blends, loudness, keys, moods, similar music and the search by words
  don't use the genre model. The page says all this before a change, and warns when one is made halfway through the
  first listen or another switch. Both give the
  same 400 styles, so the genre pages read the same. The model runs on the GPU when there is one (through the
  PyTorch Beat This! uses), else on the CPU (ONNX Runtime, `STYLE_THREADS`, 2 by default); `BEATS_DEVICE=cpu`
  keeps both on the CPU. On a GPU with tensor cores (an RTX, any card of compute capability 7 or more) it hears in
  half precision (0.41: an RTX 3050 took 1.7 s a song in full precision), two songs in one pass
  where the card's memory allows (a pass that runs out of memory is the last one of two: one a pass from then on,
  said once in Activity; 0.42.2, the 3050's 6 GB), while the next songs download and decode in the background;
  older cards and the CPU hear in full precision, one at a time (`STYLE_PRECISION`). Half precision that strays from the CPU's scores on the first song goes back to
  full precision by itself. EffNet is at home among electronic
  releases and can misread a clean, sparse production (a country ballad as Dance-pop); `GET
  /api/v1/songs/families?ids=` (0.38) shows, for up to ten songs, how CLAP hears their genre family from the vector
  kept for the search by words, and what their styles would be weighed by that — a look, nothing kept, until it has
  proved itself. On the first real song the GPU's scores
  are checked against ONNX Runtime's (0.37.1): a GPU that disagrees by more than 0.05 is let go for the CPU, the
  page says so, and every song is heard again (its old styles stay in use until then). `GET
  /api/v1/songs/styles/again?ids=` hears up to ten songs again both ways, to see the two side by side. New songs are
  heard on their way through the queue; songs analysed before are downloaded once more and heard while the queue is
  empty;
- **a song with genre tags keeps them** (0.103, issue #260: the sound alone filed Christian hip-hop under Horrorcore
  and a hip-hop song under K-pop). Of its tags the model knows (a style such as Trance, or a family such as Hip Hop),
  the ones its sound scores 0.30 or more are its genres; when it hears none of them, all of them stay. The sound never
  adds a genre the song isn't tagged with. Tags the model can't hear (Christian, Comedy, Latin) always stay, and are
  in the genre list as they're written;
- **a song without tags** is in its best style when its sound scores it 0.30 or more, and in its second and third
  only at 0.50 or more (before 0.103: always its best, however faint, and the next two at 0.15). A song nothing
  scores that high for is in no genre;
- the Genres page's **How genres are picked** sets the three numbers, and **Use the songs' tags** off puts every song
  by its sound alone. A change shows at once: the scores are kept, so nothing is heard again. A genre gives all its
  songs, the ones that sound most like it first, with each one's score, so the app's radio prefers the songs the
  sound is sure of. A family ("Electronic") has the songs in it and in any of its styles. What a mix knows of a
  song's sound doesn't change.

The **Genres** card says how far it is, where the model runs, how often the sound agrees with the tags (the tagged
genre, and the tagged style in the sound's top 3: for your information only), and the styles with the most songs. A
song's page shows its genres, everything its sound said and its tags; the table's genre column and the CSV
(`sound_genres`, `sound_top`) its genres. The model is under CC BY-NC-ND 4.0 (free for non-commercial use,
unchanged), downloaded while the image is built; how often it's right on your music is what you hear.

## Test it

Every change is tested by GitHub Actions (`.github/workflows/beats.yml` in this repository):

- **Without the model**: the tempo, bar and comparison maths (`tests/test_grid.py`), and the whole service against
  a fake Navidrome (`tests/test_service.py`): the token login, libraries, the queue, failures, the
  page's API, the audio passing through with seeking, the CSV, the log and debug report (with no secrets in them),
  pause and the password. `tests/test_page_script.py` checks the page's script parses, and `tests/test_web.py` that
  the page's files are kept by the browser, that no other file is reached through them, and the page's rules for
  the browser.
- **Several servers** (`tests/test_match.py`, `tests/test_servers.py`): finding the same song on two servers by its
  file or tags and never by a guess; fake Emby and Jellyfin servers, each taking only its own way of logging in; a
  song another server has not analysed again; a song only the other has, analysed from it; a second user of one
  server; each server's own ids and numbers with `?server=`; and no password in any answer.
- **Real servers** (`tests/real_servers.py`): real Navidrome, Emby and Jellyfin with the same music (the Siansa app's
  test servers, their newest releases and the oldest it supports): each one's login, libraries, songs, file paths and
  downloads, and the songs analysed from Navidrome found again on the other two by their files, none analysed twice.
- **CPU or GPU** (`tests/test_analyser.py`): which device each `BEATS_DEVICE` gives, and the fallback to the CPU,
  with a note, when a GPU is asked for but missing.
- **With the model**: both images (CPU and cuda) are built, `tests/make_test_songs.py` makes five songs of known tempo and bars (140,
  174, 122, 128 BPM in 4/4, and 96 BPM in 3/4), one a BPM tag at half,
  and `tests/e2e.py` runs the real Beat This! on them through the service. The steady 4/4 dance songs must read
  within 1.5 % with 4 beats a bar; the others are reported. The run's log has the table, and the log and debug report are checked too.

On your own computer, without Docker or the model:

```
cd beats
python3 tests/test_grid.py && python3 tests/test_service.py
python3 tests/make_test_songs.py /tmp/songs        # needs ffmpeg
python3 tests/preview.py /tmp/songs                 # the page with a stand-in for the model: http://127.0.0.1:8090
```

On the server, after setting it up:

1. `docker compose ps` says **healthy**, and http://\<server\>:8090/api/health answers `"status": "ok"`.
2. The page's Navidrome pill is green.
3. **Tick a library** and **Start analysis**: the songs appear, the first one loads the model (the pill then says how long it took),
   and the rest follow. A song that fails says why in its row and in Activity, and the queue goes on.
4. Open Control (or another song you know): play it with clicks on, and check the clicks sit on the beat.

### The demo of the page

`demo/build.py` makes a demo of Siansa Beats' page: the real page, with made-up music and no service behind it, for
the website (siansa.app/beats-demo). It runs the service for a moment on a made-up library (`demo/library.py`: 24
invented artists, their albums and songs, and two years of made-up listening) with stand-ins for the models, as the
tests do, records every answer the page can ask for, and writes the page out with `demo/shim.js` in front of it, which
answers from those. Every album gets a cover and every artist a picture, drawn from its name (`demo/pictures.py`);
the made-up music server hands them out, so the mixes get the covers Siansa Beats really draws from them. Discover
shows made-up artists, new releases and missing albums (the real one asks Deezer). Each song gets a sound made in the
browser, at its tempo and in its key.
A switch or a number changed in the demo is kept until the page is closed; what needs a real service says so.

    pip install --only-binary :all: -r demo/requirements.txt    # numpy, cryptography and Pillow, locked: no models
    python3 demo/build.py <out folder>      # beats-demo.html and its three scripts, as plain files
    python3 demo/build.py --serve 8091      # the made-up service itself, to look at

A new address in the page has to be taught to `demo/shim.js` and named in `ADDRESSES` (`demo/build.py`):
`tests/test_demo.py` fails until it is, and the Checks workflow builds the demo on every change.

## What it can't do yet

- **Bars in 3/4.** In the first test run, Beat This! read every test song's tempo exactly (140, 174, 122, 128 and
  96 BPM, the 174 not halved), but counted the 96 BPM waltz as 4 beats a bar. Steady 4/4 music, what DJ blends
  need, read right. Watch the **Bar** column on your own 3/4 songs.

- Genres come from the files' tags only (the **tag** source), and are only shown. The database keeps each genre's
  source, so others can be added beside them.
- `GET /api/grids?ids=a,b` gives each song's grid at both ends as the Siansa app reads it. `GET /api/beats/<song id>` gives every beat of one song.
- Each end is taken **inside the lock**: from the first 4 bars where the model's beats sit on the grid to the last
  (`intro_lock_ms`, `outro_lock_ms`). A track cut from a mixed CD carries the DJ's own transitions at its ends, the
  next or last record still playing; its blends belong inside the lock. Each end also says how many bars the bass
  stays out (`intro_bass_bars`, `outro_bass_bars`), how loud it is next to the song (`intro_energy`,
  `outro_energy`, dB), and the song where the bass drops out and comes back (`breakdowns_ms`, `drops_ms`), for the
  app to choose how to blend.
- **How each end sounds and its key** (0.74, for ordering a DJ mix): the app matches the end of one song with the
  start of the next, so each song's first and last 30 seconds get a key of their own (`intro_key`, `intro_scale`,
  `outro_key`, `outro_scale`; only a clear one: the best key has to beat every key but its relative by 0.06, else
  it's left out and the app uses the song's) and a sound (`intro_sound`, `outro_sound`: 24 bands from 40 Hz to
  16 kHz, each band's level in dB about their mean, less the library's typical end, so what sets an end apart is
  what's compared). Silence after a song ends, or before it starts, is left out. They're measured with the loudness
  and key, from the same decode: songs measured before are measured once more, one at a time when nothing else is
  being done (the loudness, fades and key stay in use until then). There's a short rest between
  songs, and it waits while older results are worked out again. Since 0.78.2 they have their own bar, *Song ends*: a song measured before has its loudness and key
  counted under *Loudness & key* while its ends are still due.
- **Each song's map, by neural fingerprint** (0.78, for DJ mixes; its own bar, *Fingerprints*, on the Overview): the
  whole song at 8 kHz, a 128-number fingerprint for each second, from Araz, Serra and Bogdanov's neural music
  fingerprint ("Enhancing Neural Audio Fingerprint Robustness to Audio Degradation for Music Identification", ISMIR
  2025; their triplet model, AGPL-3.0, written out while the image is built and run with PyTorch, on the GPU when there
  is one). Kept as a map: a 4-second window every 3 seconds with its fingerprint, how loud it is against the song's
  loudest, and how much of it is percussion (about 11 KB for a four-minute song). `POST /api/v1/meet` answers how the
  end of each of some songs meets the start of each of others: the best pair of windows by cosine, and where each
  starts. Songs get their maps one at a time when nothing else is being done; a song still due its ends' key and
  sound gets both from one download. Since 0.78.2 the next song is downloaded and decoded while one is worked on,
  the percussion comes from one spectrogram of the whole song (about seven times quicker), and the check for songs
  waiting for their beats is a quick one: about a day and a half for 45,000 songs on a small GPU, where 0.78 took three.
- **An update is gentle** (0.77): results an update doesn't change are only marked, not worked out again (0.75's end
  grids changed only songs without a grid of their own), and those worked out again rest a moment after each song,
  so the app's questions are answered meanwhile (after 0.75, DJ mixes took 30 s to start while 47,000
  songs were worked out again).
- **Breakdowns and drops** (0.49.0): a song's page lists where Beats found the bass dropping out (a breakdown) and
  coming back (a drop), as the app gets them, each with how much the bass falls or rises (10 dB or more is clear,
  under that faint; it takes 6 dB to count), tap one to hear it. They show on the beat strip and the tempo chart
  too. With your own **Section starts here** marks, a line says how many of Beats' ones your marks agree with
  (within a bar), to see where the rule works and where it doesn't before the app mixes on them.
- **Downloads** (0.50.2): **Download data** is sent as it's made, a song at a time, so the download starts at once
  and runs to the end however big it is (every song's beats came to a file a proxy in front gave up waiting for). Your
  browser downloads it as usual.
- **The breakdown and drop trial is over** (0.51.1): the marks tapped in Siansa Dev and the Marked filter are gone,
  and so are those marks from the database. Marks set on a song's page (Section starts here) stay.
- **Bad blends**: a song change marked as bad in Siansa Dev lands in a list on the page, with how the app blended it
  (technique, bars, tempos, confidence at each end, why it was planned that way), and both songs a tap away. When the
  app heard each song's kicks during the blend, it shows how far they fell from the song's beat grid (more than 20 ms
  is off). **Analyse both again** (0.48.0) works the beats out again for the two songs: it helps when the first
  analysis went wrong; a song that's hard to read usually comes out the same, and the blend is better marked and
  left. **Clear all** takes them all away for a
  fresh start (download them first if you still want them). **Download bad blends** saves them all
  with both songs' beats, sound levels and results in one file (`GET /api/bad-blends/export`).
- **Failed songs**: when songs couldn't be analysed, **Download failed songs (N)** beside the exports saves them with
  why (the error), their file type, length and library in one file (`GET /api/failed/export`); the CSV export has the
  error too. Filter **Failed** shows them in the table.
- Phrases are 8 or 16 bars: 16 when three quarters of the big changes (at least 4) fall on every other start of
  8. A song whose sections don't change its sound much (a long, even techno track) may have no clear phrases.
- Songs analysed before 0.5.0 are analysed again once, on start, to measure their sound (a few seconds each).
- 0.15.0 works every song out again once from its saved beats, on start, for the following grid (no download or
  model: about 40 ms a song, so half an hour for 45,000; the top shows how far it is), and analyses again the songs
  that failed on the two bugs it fixes.

## Help improve Siansa Beats

**Settings › Maintenance › Help improve Siansa Beats** (1.6.0) is off unless you turn it on. While it's off, nothing
about what goes wrong leaves your home. Turning it off again also forgets what hasn't been sent yet.

While it's on, Siansa Beats tells its makers' own tracker, errors.siansa.app, about:

- **errors in its code:** the kind of error, where in the code it happened and the log line without what was put in it.
  The error's own words go along only when Python, its database or its maths libraries wrote them, with addresses and
  file names taken out. The same error goes once a day
- **blends marked as bad in the Siansa app:** how the blend was made and both songs' tempos, grids and timing, as numbers
- **answers that keep being slow:** which one, without the ids in it, how often and how many seconds
- **trouble:** it stopped twice while working on one song (most often too little memory; with the container's memory limit
  and that song's length), or the model isn't on the GPU you asked for

With each go the version of Siansa Beats and of Python, the system (such as Linux, x86_64), CPU or GPU, the kinds of music
server (Navidrome, Emby, Jellyfin) and a random id, made when you turn it on and forgotten when you turn it off, so ten errors from
one home can be told from one error in ten homes.

It **never** sends a song, an artist, an album, a listener's name, your listening, a server's name or address, a password or
key, or the log. The tracker keeps at most a shortened internet address (its last part set to 0). What was sent is deleted
after 90 days.

To see that it works, with it on: `docker exec siansa-beats python -m beats.tell` sends a test.

## Settings

With `docker-compose.yml`, a `.env` next to it sets the ones `.env.example` lists, and `BEATS_MEMORY`.
`BEATS_DEVICE` and `BEATS_FLOAT16` need `docker-compose.gpu.yml` too. Any other goes in the YAML under `environment:`,
as all of them do on TrueNAS, where `BEATS_MEMORY` and `BEATS_CPUS` do nothing.

**`BEATS_OPENSUBSONIC` in `.env` (1.12.4).** It did nothing there, because `docker-compose.yml` didn't pass it on. Now
it does: with a `docker-compose.yml` from before, get the new one, or add the line to yours.

| Variable | Default | |
|---|---|---|
| `STYLE_THREADS` | `2` | The style model's CPU threads. |
| `STYLE_PRECISION` | `auto` | The style model on a GPU: `auto` hears in half precision on a card with tensor cores (an RTX, or any card of compute capability 7 or more; about twice as quick) and in full precision on older cards; `fp16` or `fp32` insist. The first real song is checked against the CPU either way, and half precision that strays goes back to full precision by itself, then to the CPU. |
| `LOG_LEVEL` | `info` | `debug`: every step of every song in the log, from the start. The page's **Debug details** switch (Settings › Maintenance) changes it while running and wins over this. |
| `BEATS_MODEL` | `final0` | `small0` is smaller and faster, a little less exact. Both are in the image. |
| `BEATS_DEVICE` | `auto` | `auto` (the GPU when the container has one), `cpu`, `cuda`, `cuda:N`. Needs the `cuda` image for a GPU. |
| `BEATS_FLOAT16` | `0` | `1`: half precision on a GPU. |
| `BEATS_THREADS` | `0` (all) | The model's CPU threads. |
| `BEATS_MAX_MINUTES` | `0` (no limit) | The longest song that's analysed, in minutes: longer ones are left out. |
| `BEATS_MEMORY` | `4g` | (`docker-compose.yml`) The most memory the container may hold. |
| `BEATS_CPUS` | `4` | (docker-compose) The cores the container may use. |
| `BEATS_OPENSUBSONIC` | `on` | `off`: Siansa Beats doesn't answer as an OpenSubsonic server ([Other apps](#other-apps-siansa-beats-as-an-opensubsonic-server)). |
| `BEATS_DB_COPIES` | `3` | The daily copies of the database kept in the data folder's `db-copies` ([Copies of the database](#copies-of-the-database)). `0`: none are made. |
| `BEATS_SECRET_KEY` | empty | The key the kept secrets are encrypted with, to keep it out of the data folder. Without it, a key file (`secret.key`) is made there. Changing it means entering the servers' passwords again. |
| `BEATS_RESET_ACCESS` | empty | `yes`: takes the page's password and the app's key away at the start, when the password is forgotten. Take it off again afterwards. Simpler, and without a restart: `docker exec siansa-beats python -m beats.reset` (below). |
| `DATA_DIR` | `/data` | Where the database, its copies and the key file are kept. The image sets it; put your volume at `/data` and leave it. |
| `MODELS_DIR` | `/models` | Where the models are. They come in the image there, so leave it. |
| `PORT` | `8090` | The port inside the container. For another port on your server, change the left number under `ports:` (`"9000:8090"`) and leave this. |

The music servers, the page's password and the app's key are **not** settings of the container: they're
set on the page, under Settings.

### Secrets

No secret is kept as plain text, and none belongs in the YAML (0.24.0).

| Secret | How it's kept |
|---|---|
| The page's password | **Hashed** (scrypt, salted). It can't be read back, only checked. |
| The one key every app shared (before 0.97) | **Hashed** (SHA-256 of a random key). Listed under Setup › Access until you remove it; keys are now made one per app. |
| A device's key | **Hashed** (SHA-256 of a random key, 0.96). A TV's or phone's is given once to it, encrypted to the public key in its code (0.97), and never shown; a key made on the page for an app is shown once. |
| Emby's and Jellyfin's password | **Not kept.** It's used once to sign in; the sign-in token the server gives is kept, encrypted. If the server stops taking it (you signed its devices out), Edit the server and enter the password again. |
| Navidrome's API key, or its password where it has no keys | **Encrypted.** It can't be hashed: Siansa Beats has to say it to Navidrome each time, and a hash can't be said in its place. Once a server is changed to a key, its password is no longer kept. |
| A browser's sign-in | **Hashed** (SHA-256 of a random session token, 0.43). The token itself is only in the browser's cookie, which scripts can't read and other sites aren't sent; it lasts 30 days, and ends at Sign out, a changed password or a reset. |

What's encrypted is locked with a key that isn't in the database: `BEATS_SECRET_KEY` from the container when you set
one, else the file `secret.key` in the data folder, readable by Siansa Beats alone. A copy or backup of `beats.db`
without the key gives nothing away. Someone who has the whole data folder, key file included, can decrypt them, so
set `BEATS_SECRET_KEY` (in the container's settings, or a Docker secret) to keep the key apart from the data. If the
key is lost, the servers show "enter its password again".

**Coming from 0.23 or before:** `NAVIDROME_URL`, `NAVIDROME_USER`, `NAVIDROME_PASSWORD`, `BEATS_PASSWORD` and
`BEATS_API_KEY` are taken over once at the first start of 0.24 (hashed or encrypted) and never read again.
`AUDIOMUSE_URL` and `AUDIOMUSE_TOKEN` are read by nothing since 0.43. Setup says which are still in your YAML: delete
those lines. Nothing is analysed
again, and the app keeps its key.

A key for the app needs the page to have a password (without one the page is open to your home network only, and the
app needs no key there), and goes when the password is removed.

### Reaching it from outside your home

Siansa Beats is made for a home network. Its web server is Python's own: simple and fine at home, but not built to
face the internet by itself, and it speaks plain HTTP, so the page's password and the apps' keys cross the network
unencrypted. To reach it from elsewhere, use one of these, and don't open its port (8090) on the router:

- **A VPN into your home** (WireGuard, Tailscale): nothing is open to the internet. With a VPN that gives you an
  address of your home network (WireGuard set up that way), Siansa Beats sees you as at home. Tailscale's own
  addresses (`100.64.0.0/10`) don't count as home: set a password, and add a TV or phone (its QR code or **Add this
  phone**) while on the home network itself.
- **A reverse proxy with HTTPS** in front of it (Caddy, Traefik, nginx): only the proxy is reachable from outside, and
  it encrypts everything. Have it pass on `X-Forwarded-For`, so Siansa Beats can tell requests from the internet from
  those at home, and set a password on the page first (Settings › Access).

Either way, set a password: without one, the page and its API answer only your home network. The page's password
doesn't cover these, which have rules of their own:

- `/api/health` (the version, the beat model's name and whether it's loaded) answers anyone.
- `/apis/listenbrainz/`, for other apps' listens, says what it is to anyone and takes listens with a listener's token.
- The OpenSubsonic side (`/rest/`) asks for a login of your music server on every call.

### Copies of the database

Once a day Siansa Beats copies `beats.db` into `db-copies` in the data folder, as `beats-2026-12-21.db`. SQLite checks
each copy before it's kept; a copy that fails its check is thrown away and the ones before stay. The newest three are
kept (`BEATS_DB_COPIES` changes how many; `0` makes none), so allow room for that many times the database's size, and ideally one more: a new copy is written before the
oldest goes. When the disk is too full for that, the oldest copies make way first (never the last one), before the new copy is
written and checked: if that copy then fails, the one removed for it is gone, and the newer ones stay.
Activity says when a copy was made, and why when one couldn't be (no room on the disk, say).

The copies sit on the same disk as the database. They protect against a damaged database or a mistake, not against
losing the disk: for that, back up the data folder (or just `db-copies`) somewhere else.

To go back to a copy:

1. Stop the container.
2. In the data folder, put the copy in the database's place: copy `db-copies/beats-2026-12-21.db` over `beats.db`,
   and delete `beats.db-wal` and `beats.db-shm` if they're there.
3. Start the container. What happened after that copy was made (listens, new analyses) isn't in it.

### A forgotten password

On the server, with the container running:

    docker exec siansa-beats python -m beats.reset

It takes the page's password and the app's key away at once, without a restart, and says what it took. The page is
then open to your home network again (only to it): set a new password under Settings › Access and give the Siansa app its new key. Nothing else is
changed (not the songs, not the listens, not the servers' logins). On TrueNAS, the app's Shell does the same with
`python -m beats.reset`.

## The app's API (v1)

What the Siansa app asks for, under `/api/v1/`, described in full in [`beats/openapi.json`](beats/openapi.json)
(`GET /api/v1/openapi.json`). Within v1, fields are only ever added, so an older app keeps working. The tests hold every
answer to that description (`tests/api_check.py`): a call, a parameter or a field that isn't in it fails them.

| | |
|---|---|
| `GET /api/v1/capabilities` | What this Siansa Beats can do now and how far it is: songs analysed, measured for loudness, the style model. |
| `GET /api/v1/backups?user=` · `POST` · `DELETE ?id=` · `GET /api/v1/backups/file?user=&id=` | The apps' backups (0.102): a listener's list, one kept from the request's body (`?device=&kind=&name=&app=`), one let go, one handed back as it came. Only backups locked on the device are taken (they start with `SIANSA-BACKUP` and the form's number); the last 7 of each device are kept, 64 MB each at most. |
| `GET /api/v1/profiles?ids=a,b` | Up to 500 songs: loudness (`ref_lufs`), fades (`start_ramp`, `end_ramp`), key and scale, and the beat grid at each end. Songs with nothing yet are `pending`. |
| `GET /api/v1/genres` | Every genre with songs in it, by their tags and sound (0.103), most songs first; `by` is `tags` for a tag the model can't hear (Christian), and `rules` says how they're picked. |
| `GET /api/v1/genre?name=&limit=` | The songs of a genre, by their tags and sound, the ones that sound most like it first: all of them (`songs` says how many), or a random `limit` of them. |
| `POST /api/v1/listens` | Finished listens of a listener: `{"user", "listens": [{"id", "at", "artist", "title", "album", "album_artist", "duration"}]}` (at most 500; `at`: seconds since 1970). Answers `{"kept", "known", "skipped"}`; the same listen twice is kept once. `album_artist` (0.37) goes on to Last.fm, which finds a collaboration's or compilation's album, and its cover, by it. |
| `POST /api/v1/listens/now` | What's playing now: `{"user", "artist", "title", "album", "album_artist", "duration"}`. |
| `GET /api/v1/listens/top?user=&kind=&from=&to=&limit=` | A listener's most listened `songs` (with the server's id, when it has the song), `artists` or `albums` in a stretch of time. |
| `GET /api/v1/listens/totals?user=&from=&to=&tz=` | That stretch in numbers (0.33): `listens`, `seconds`, `artists`, `songs`, `albums`, `new_artists` and `hours` (listens per hour of the day in `tz`). Siansa's Time machine and listening reports read a listener's history from this and `listens/top`. |
| `GET /api/v1/listens/since?user=&after=&limit=` | A listener's listens one by one, for the copy an app keeps (1.4.6): `{"listens": [{"n", "at", "artist", "title", "album", "duration", "id"}], "next", "more", "taken_away"}`, in the order they were kept here, at most 5,000 at a time. Ask again with `after` = the last `next` while `more` is true, and later for what came since. `id` is the song's on the named server (`null` when it hasn't the song). When `taken_away` isn't what it was, listens were removed or joined to another name's: start the copy again from `after=0`. |
| `GET /api/v1/on-this-day?user=&tz=&day=` | On this day (1.5): what the listener played a year ago today, this month last year, last month and last year, each a list as a mix is (`key`, `cover`), its songs with their `plays` and its artists (`people`). `day` (`2026-12-23`) is the date looked back from; today without it. |
| `GET /api/v1/songs/genres?ids=a,b` | The genres each of up to 500 songs is in by its sound, its best first (0.32): `{"songs": {"<id>": [{"name", "genre", "style", "score"}]}}`. Siansa picks a vibe's sound dials from it: what that mix has to offer. |
| `GET /api/v1/genre/about?name=` | A short description of a genre, from Wikipedia. Every genre's (the sound's and the songs' tags) is fetched in the background every 6 hours and kept; one not fetched yet waits up to 3 s and then answers `"pending": true`, to ask again shortly. |
| `GET /api/v1/similar/albums?track_id=` | Albums that sound like that song's album, among the named server's own (`?server=`; `source`: `beats`). An empty list, with a `note`, while that song's sound isn't known here yet. |
| `GET /api/v1/similar/artists?track_id=` or `?artist=` | Artists that sound like that one, the same way. |
| `GET /api/v1/sound/similar?item_id=&n=` | Songs that sound like a song (`mood_similarity=true`: only in its mood; `mood=&centroid_index=`: around a mood centre). |
| `GET /api/v1/sound/path?start_song_id=&end_song_id=&max_steps=` | A path of exactly `max_steps` songs from one song to the other (an end can be `start_mood` / `end_mood`). |
| `POST /api/v1/sound/blend` | `{"items": [{"id", "op": "ADD" or "SUBTRACT", "type": "song"}], "n"}`: songs near the ones to blend, away from the ones to avoid. |
| `GET /api/v1/sound/moods` | The mood centres, each with its tags. |
| `POST /api/v1/sound/yours` | `{"n"}`: songs near what this server's user has played most (or near `ids`, when given). |
| `POST /api/v1/sound/search` | `{"query", "limit", "steering": [{"term", "direction": "more" or "less", "weight"}]}`: the songs that sound like the description (0.26), each with its `similarity`; `steering_warnings` names terms that aren't concepts. |
| `GET /api/v1/sound/concepts` | The concepts a search can be steered by, in their groups. |
| `POST /api/v1/mixes/pick` | `{"user", "tz", "query", "steering", "size", "weather", "movement", "room", "exclude", "seed"}`: a mix for a sound in words (1.8), the songs nearest the words picked as the listener's mixes are (their Mix settings, plays and skips) and leaned by the moment; each song says `own`, and `why` says what the pick went by. 503 without the search by words. Without `query` it's Today's mix, whose sound is chosen here, with its `title`, `about` and `part`. |
| `GET /api/v1/sound/songs?ids=` | Up to 500 songs' tempo (Beat This!'s, `tempo_source`: `beat_this`), key, moods, genres and energy, without the vectors. `energy_source` says where the energy is from (`beats`, `converted`: the same scale; `audiomuse`: kept from before 0.43, as it was). `arousal` (0.35) is how energetic the song is to a listener, the one to order songs by. |
| `POST /api/v1/bad-blends` | A song change marked as bad in the app. |
| `GET /api/v1/discover?user=&tz=` | A listener's Discover (0.91): `seeds`, `artists`, `releases` and `missing`, each with the `servers` its artists are on; `made` and `working`. Worked out once a night; the first ask starts it. |
| `GET /api/v1/discover/preview?artist=` or `?album=` | Thirty seconds from Deezer (Deezer's ids): `{"title", "url"}`. |
| `POST /api/v1/discover/hide` | `{"user", "name"}`: an artist that isn't for them, never suggested again. |
| `GET /api/v1/mixes?user=&tz=&at=&lat=&lon=&part=&days=&size=&weather=&movement=&room=` | The shelves of mixes made for a listener from their own listening (0.53), for the app's Home. |
| `GET /api/v1/mixes/kept?user=&key=` | The mixes given out lately (0.55), or the one with that `key`. |
| `POST /api/v1/mixes/again` | `{"user", "tz"}`: a listener's mixes made again now, picked anew (0.60.4). |
| `GET /api/v1/mixes/settings?user=` · `POST` | What goes into a listener's mixes (0.56), each setting described; `{"user", "settings": {name: value}}` changes the ones named. |
| `GET /api/mixes/cover/{key}?user=&size=&name=&colour=&tiny=` | A mix's cover, drawn here (0.85). Each mix says its address as `cover`. |
| `GET /api/v1/portal?user=&tz=&range=&at=&size=` | A stretch of a listener's listening as things to play (1.3). |
| `POST /api/v1/skips` | `{"user", "skips": [{"id", "at", "heard"}]}`: songs left before they counted as a listen (0.64), for the mixes. |
| `POST /api/v1/loves` | `{"user", "id", "artist", "title", "loved"}`: a heart given or taken back, passed on to Last.fm. |
| `POST /api/v1/plan` | `{"brief"}`: a playlist's title, sound search, line and steering, by the AI set up here (0.57). |
| `POST /api/v1/meet` | `{"from", "to"}`: how each song's end meets each one's start, by their fingerprints (0.78). |
| `POST /api/v1/blend-pick` | `{"options", "facts"}`: which of the app's DJ blends that fit about as well, by the AI (0.76). |
| `POST /api/v1/grid-reports` | `{"reports": [{"id", "partner", "end", "off_ms", "kicks", "beat_ms"}]}`: song ends heard off their beat grid (0.80). |
| `POST /api/tv/add` · `GET /api/tv/claim?code=` · `POST /api/tv/claimed` | A TV or phone added from its code: its key made, taken by it, and confirmed (0.96). |
| `GET /api/v1/songs/families?ids=` · `GET /api/v1/songs/styles/again?ids=` | Two looks at how a few songs' genres were heard. Not asked by the app. |
| `GET /api/v1/openapi.json` | This API described. |

With several music servers, every one of these takes `?server=`: the id (or name) of the server the app plays from,
from the capabilities' `servers` (each with its `kind`, `url` and `user`, to tell which is the app's). Ids asked about
(`profiles`, `bad-blends`) are understood from any server; ids answered (`genre`) are that server's own, and the counts
(`capabilities`, `genres`) are of its songs. Without `server` the default one is meant.

What songs sound like is asked under `/api/v1/sound/` (0.44). The capabilities' `sound` says what's answered and for
how many songs, and its `paths` where each answer is. Apps from before 0.44 ask the same things under
`/api/v1/audiomuse/`, the older name of the same paths; they're answered the same and stay until no released app
asks there.

Songs analysed before 0.20 get their loudness, fades and key while the queue is empty: each is downloaded once more
and measured here. New songs are measured on the way.

## The page's API

`POST /api/analyse-again` with `{"what": "beats" | "loudness" | "sound" | "genres" | "vocals"}` does one kind of
analysis again for every song, or for those of `"library"` (its id) or, with `"only_failed": true`, those it failed for (1.11; `"all"`
does everything but the vocals, or whatever failed) (0.45; on the page under **Start over** since 0.46, in Settings › Maintenance since 0.83; vocals since 0.60.2):
beats are queued; loudness, key, genres, the sound and the vocals are worked out again while what's known stays in
use (0.46: the sound was forgotten first before). A paused service starts again. `POST /api/songs/<id>/analyse` does it for one
song, before the others waiting for the same: `"what"` is `beats`, `loudness`, `genres`, `sound` or `vocals`; leave it out for everything but the vocals.

`POST /api/vocals` with `{"on": bool}` (0.61) switches finding vocals on or off (409 without the model); with
`{"only_sung": bool}` it sets Only songs with vocals; with `{"alone": true}` (0.60.2) the rest of
the analysis pauses and the vocals are found now, until every song's are (409 in an image without the model);
`{"alone": false}`, `/api/pause` and `/api/resume` end it (409 too while finding vocals is off). Its answer, like `GET /api/vocals`, has `on`, `chosen` (switched on or
off yet), `alone`, `vocal_seconds` and `analysis_seconds`, and `working` has `for_seconds`.

`GET /api/health`, `/api/status`, `/api/libraries`, `/api/songs` (with `find`, `show`, `limit`, and for Browse `letter`, `artist`,
`album`), `/api/browse?kind=artists|albums&letter=&find=&look=1&artist=&limit=&offset=`, `/api/songs/<id>` (with every beat),
`/api/beats/<id>`, `/api/audio/<id>`, `/api/grids?ids=`, `/api/export.csv`, `/api/export.json`;
`/api/bad-blends`, `/api/failed/export`, `/api/listens?user=&year=&month=&tz=`, `/api/listens/now` (what's playing, with the seconds each song still shows as `left`, and `changes`, which moves with every listen: 1.4.5), `/api/art/cover/<song id>?size=` and `/api/art/artist/<song id>?size=` (a song's cover and its artist's picture), `/api/listens/import` (`POST`: the export file as the body, `?user=&name=`), `/api/listens/artist?user=&name=&tz=` (one artist's page), `/api/listens/profile?user=&tz=` (My profile, 0.59), `/api/listens/tokens` (the ListenBrainz tokens, 1.1; `POST {"user"}` makes one, shown once; `DELETE /api/listens/tokens/<id>` removes one), `POST /api/listens/lastfm`, `POST /api/listens/to-listenbrainz` (`{"user", "token", "address"}`, `{"user", "paused"}` or `{"user", "disconnect": true}`), `POST /api/listens/remove`, `/api/genres`, `/api/genres/rules` (how genres are picked, 0.103; `POST {"top", "other", "tag", "tags"}` changes any of them), `/api/genre?name=&limit=`, `/api/mixes?user=&tz=&part=&days=` (the Mixes page, 0.53), `/api/voice` (the Voice and mood page's numbers, 0.52), `/api/voice/songs?line=&order=&limit=&offset=` (the songs of one of its lines; order: `most`, `least` or `unsure`), `/api/style/models` (the style models to choose from, 0.39; `POST /api/style/model {"model"}` picks one), `/api/log?after=&limit=&level=`, `/api/log/download`, `POST /api/improve {"on": bool}` (Help improve Siansa Beats, 1.6.0), `/api/debug`, `/api/analysis/checks` (the last Start analysis report, 0.40), `/api/clean/preview` (what could be tidied away, with a token); `POST /api/analysis/start {"ids", "skips": {library: [tasks]}}` (the checks, then the ticked libraries read for new songs; tasks: `beats`, `loudness`, `sound`, `styles`), `/api/clean {"token", "groups"}`, `/api/libraries {"ids"}`, `/api/libraries/read`, `/api/bad-blends`, `/api/songs/<id>/analyse`, `/api/analyse-all`, `/api/log/level {"level"}`, `/api/pause`, `/api/resume`; `DELETE /api/songs/<id>`, `/api/bad-blends/<n>`, `/api/libraries/<id>/songs`. See
`beats/server.py`.

## Building the image

The Beat This! checkpoints are downloaded while the image is built: from this repository's release `models-1`
first, then from the authors' host, and each must have the SHA-256 written in the Dockerfile. The release is made
by the **Model files** workflow (run by hand), which copies them out of the published image.

The image's ONNX library is 1.22.0 since 1.7.1 (1.17.0 before): the versions before it have known security problems in reading model
files. Siansa Beats only reads the models built into its image, each checked by its SHA-256.

PyTorch is 2.13.0 since 1.7.1 (2.3.1 before), for the same reason, with CUDA 12.6 in the `cuda` image: the driver asked
for is still 525 or newer. What was analysed before stays as it is: nothing needs analysing again. This update downloads
most of the image once.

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
- **Where the vocals are:** Hybrid Demucs by Alexandre Défossez (Meta, 2021), the weights torchaudio publishes as
  `HDEMUCS_HIGH_MUSDB_PLUS` (trained on MUSDB-HQ and 150 more songs), MIT licence.
- **Genre descriptions:** Wikipedia (CC BY-SA), named and linked wherever one is shown.
