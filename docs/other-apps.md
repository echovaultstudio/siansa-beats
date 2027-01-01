# Siansa Beats with other music apps

Any app that plays from an OpenSubsonic server can use Siansa Beats. In the app, give **Siansa Beats' address**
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

- **Your music server checks the login.** What Siansa Beats answers by itself trusts a login the server took for five
  minutes, so a changed password or a removed user may still get those answers that long. Siansa Beats keeps no password for this and adds no user of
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
- To switch this side off: `BEATS_OPENSUBSONIC=off` ([Settings](settings.md)).

## Without changing your apps' sign-in

If your apps should stay signed in to Navidrome, use the [Navidrome plugin](../navidrome-plugin/README.md) instead:
Navidrome then asks Siansa Beats for similar songs and artists itself. Your mixes as playlists come only with the way
described above.
