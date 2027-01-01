# Several music servers and users with Siansa Beats

Siansa Beats reads **Navidrome, Emby and Jellyfin**, as many as you have, and several users of the same one. Reading
and analysing them changes nothing there.

## Add a server or a user

Under **Settings › Servers**, choose its kind and enter a name, its address, and a user name and password. Navidrome 0.65
or newer takes an **API key** in their place. **Test** asks the server without adding it, and says why when it can't.
Then switch on its libraries under **Libraries**.

- You can paste the address as your browser shows it, such as `http://nas:8096/web/index.html#!/home`.
- For an Emby or Jellyfin user without a password, leave the password empty.
- For a Navidrome API key, switch on **Report Real Path** for that key in Navidrome. It tells Siansa Beats where each file
  really is, which is how the same song is found on another server.
- Another user of the same server is added the same way: same kind and address, another user name. It sees the libraries
  that user may see.

## A song on two servers is analysed once

When a server's library is read, each song is looked for among the ones already known: by its file, then by its tags,
then by title and album when the lengths agree. A song that can't be placed for sure is analysed as a new one. So
adding a Jellyfin that has the same music folder as your Navidrome takes a read of the library, not days of analysis.

## Each person gets their own music

- **Mixes, Portal and On this day** are made from the server whose login has the listener's name. A child's login gets
  mixes from the child's library, not from yours.
- **Similar albums and artists** are found among that server's own music.
- **Listening** shows which server a listener belongs to.

## Switch, change or remove one

- **Music server** in the menu, shown once there are two, picks whose songs the pages show.
- **Make default** sets the server that's read first, and that's used when an app doesn't name one. An app that
  names no server but asks about a listener gets that listener's own server, when Siansa Beats knows it.
- **Edit** changes a server's name, address or sign-in. The change is kept only once the server answers.
- **Removing a server** forgets the songs only it had. A song another server has too stays, analysed.

If a library suddenly lists far fewer songs, nothing is removed and the page shows a warning. That's more often a disk that
isn't mounted than a clear-out.
