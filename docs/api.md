# Siansa Beats' API

## The app's API (v1)

What the Siansa app asks for, under `/api/v1/`, described in full in [`beats/openapi.json`](../beats/beats/openapi.json)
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
