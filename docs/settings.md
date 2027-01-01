# Siansa Beats' settings, passwords and keys

You set your music servers, the page's password and the apps' keys on the page, under **Settings**. The container's own
settings are for the machine it runs on; none of them has to be changed.

## A forgotten password

On the server, with the container running:

    docker exec siansa-beats python -m beats.reset

It takes the page's password and the one key older apps shared away at once, without a restart, and says what it took.
The page is then open to your home network again (only to it): set a new password under Settings › Access. The keys made
for one app or device stay and work again then; remove there any you no longer trust. Nothing else is changed: the songs,
the listens and the servers' logins stay. On TrueNAS, the app's Shell does the same with `python -m beats.reset`.

## Settings of the container

These go in a file named `.env` next to `docker-compose.yml`: `BEATS_MODEL`, `BEATS_THREADS`, `BEATS_CPUS`,
`BEATS_MEMORY`, `BEATS_SECRET_KEY`, `BEATS_OPENSUBSONIC` and `LOG_LEVEL`, and with the graphics card's file
`BEATS_DEVICE` and `BEATS_FLOAT16`.
Any other one, and all of them on TrueNAS, goes in the YAML under `environment:`, except the two limits: on TrueNAS,
`BEATS_CPUS` and `BEATS_MEMORY` do nothing there. Write `cpus: 4` and `mem_limit: 4g` next to `image:` instead.

A change counts once the container is made anew, not after a restart alone: run `docker compose up -d`, with the graphics
card's file `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d`. On TrueNAS, saving the app does it.

| Variable | Default | What it does |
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
| `BEATS_OPENSUBSONIC` | `on` | `off`: Siansa Beats doesn't answer as an OpenSubsonic server ([Other apps](other-apps.md)). |
| `BEATS_DB_COPIES` | `3` | The daily copies of the database kept in the data folder's `db-copies` ([Copies of the database](backups.md)). `0`: none are made. |
| `BEATS_SECRET_KEY` | empty | The key the kept secrets are encrypted with, to keep it out of the data folder. Without it, a key file (`secret.key`) is made there. Changing it means entering the servers' passwords again. |
| `BEATS_RESET_ACCESS` | empty | `yes`: takes the page's password and the app's key away at the start, when the password is forgotten. Take it off again afterwards. Simpler, and without a restart: `docker exec siansa-beats python -m beats.reset` (above). |
| `DATA_DIR` | `/data` | Where the database, its copies and the key file are kept. The image sets it; put your volume at `/data` and leave it. |
| `MODELS_DIR` | `/models` | Where the models are. They come in the image there, so leave it. |
| `PORT` | `8090` | The port inside the container. For another port on your server, change the left number under `ports:` (`"9000:8090"`) and leave this. |

## How secrets are kept

No secret is kept as plain text, and none belongs in the YAML.

| Secret | How it's kept |
|---|---|
| The page's password | **Hashed** (scrypt, salted). It can't be read back, only checked. |
| The one key older apps shared | **Hashed** (SHA-256 of a random key). Listed under Settings › Access until you remove it; keys are now made one per app. |
| A device's key | **Hashed** (SHA-256 of a random key). A TV's or phone's is given once to it, encrypted to the public key in its code, and never shown; a key made on the page for an app is shown once. |
| Emby's and Jellyfin's password | **Not kept.** It's used once to sign in; the sign-in token the server gives is kept, encrypted. If the server stops taking it (you signed its devices out), Edit the server and enter the password again. |
| Navidrome's API key, or its password where it has no keys | **Encrypted.** It can't be hashed: Siansa Beats has to say it to Navidrome each time, and a hash can't be said in its place. Once a server is changed to a key, its password is no longer kept. |
| A browser's sign-in | **Hashed** (SHA-256 of a random session token). The token itself is only in the browser's cookie, which scripts can't read and other sites aren't sent; it lasts 30 days, and ends at Sign out, a changed password or a reset. |

What's encrypted is locked with a key that isn't in the database: `BEATS_SECRET_KEY` from the container when you set
one, else the file `secret.key` in the data folder, readable by Siansa Beats alone. A copy or backup of `beats.db`
without the key gives none of these away, but who listened to what and when can be read in it, so keep copies private.
Someone who has the whole data folder, key file included, can decrypt them, so
set `BEATS_SECRET_KEY` (in the container's settings, or a Docker secret) to keep the key apart from the data. If the
key is lost, the servers show "enter its password again".

A key for the app needs the page to have a password (without one the page is open to your home network only, and the
app needs no key there). The one key older apps shared goes when the password is removed. The keys made for one app or
device stay, and count again once there's a new password: remove those you no longer trust under Settings › Access.

## Help improve Siansa Beats

**Settings › Maintenance › Help improve Siansa Beats** is off unless you turn it on. While it's off, nothing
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
