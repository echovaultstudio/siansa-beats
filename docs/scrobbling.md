# Scrobbling from other apps to Siansa Beats

Siansa Beats takes listens the way a ListenBrainz server does, so a player or tool that can send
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
- **A play that's there already isn't kept again** when it comes this way: the same listener, artist and title within
  the song's length, or within three and a half minutes when the tool doesn't say how long the song is: a shorter song
  played twice in a row may then count once. The Siansa app sends its own plays, though, and one that another tool sent first counts twice: on a
  phone with both, leave Siansa out of the apps Pano Scrobbler listens to.
- **On to Last.fm and ListenBrainz:** listens that come this way are sent on to the listener's Last.fm and ListenBrainz
  like the app's, when they're connected. ListenBrainz gets those from after it was connected, and Last.fm takes none
  older than two weeks.
- **What's playing now** (`playing_now`) shows in Listening while the song plays. It isn't a listen, so it isn't kept:
  the song counts once the tool sends it as played. It leaves 10 seconds after the song's length, or after ten
  minutes when the tool doesn't say how long the song is; no tool says when a song was stopped.
- **In Navidrome, each user links their own account.** What a user plays is sent only with a token pasted while signed in
  as that user.
- At most 1,000 listens in one request. Ten wrong tokens from one address in a minute and it must wait.
- Remove a token under **Other apps** and the tool using it can't send any more. To take away the listens that came
  this way: **Remove listens…** › `scrobbler`.
- How it differs from [signing in to Siansa Beats as an OpenSubsonic server](other-apps.md):
  that way an app plays through Siansa Beats and gets the mixes as playlists; this way only listens are sent, from
  anything that plays, wherever the music comes from.
