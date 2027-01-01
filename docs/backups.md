# Backups and copies

Siansa Beats keeps two kinds: a daily copy of its own database, and the backups of your Siansa apps.

## The Siansa apps' backups

In the Siansa app, open **Settings › Backup › Siansa Beats**, set a backup password and switch it on. The last 7 backups
of each device are kept here, and listed under **Settings › Access**. You restore one in the app, also on a new phone.

Each is locked on the phone with your backup password, which is never sent here. A forgotten one can't be reset: make a
new backup with a new password.

## Copies of the database

Once a day Siansa Beats copies `beats.db` into `db-copies` in the data folder, as `beats-2026-12-21.db`. SQLite checks
each copy before it's kept; a copy that fails its check is thrown away and the ones before stay. The newest three are
kept (`BEATS_DB_COPIES` changes how many; `0` makes none), so allow room for that many times the database's size, and ideally one more: a new copy is written before the
oldest goes. When the disk is too full for that, the oldest copies make way first (never the last one), before the new copy is
written and checked: if that copy then fails, the one removed for it is gone, and the newer ones stay.
Activity says when a copy was made, and why when one couldn't be (no room on the disk, say).

**Clean database** makes a copy of its own before it removes anything: `beats-before-clean.db`, beside
the database. The next clean replaces it.

The copies sit on the same disk as the database. They protect against a damaged database or a mistake, not against
losing the disk. For that, keep three things from the data folder somewhere else too:

- `db-copies`: the copies of the database.
- `backups`: the Siansa apps' backups.
- The key: the file `secret.key`, or the value of `BEATS_SECRET_KEY` if you set one. Without it, you enter your music
  servers' passwords and any AI key again, and connect Last.fm and ListenBrainz again. Whoever has both the key and a
  copy can read those, so keep the key somewhere safe.

Don't copy `beats.db` itself while the container runs: its newest changes can still be in the file next to it,
`beats.db-wal`. Use a copy from `db-copies`. With the daily copies switched off, stop the container first and copy the
whole data folder.

To go back to a copy:

1. Stop the container.
2. In the data folder, put the copy in the database's place: copy `db-copies/beats-2026-12-21.db` over `beats.db`,
   and delete `beats.db-wal` and `beats.db-shm` if they're there. With the `docker-compose.yml` from here, the data
   folder is a Docker volume. This does it from the folder of that file, with the container stopped:

       docker compose run --rm beats sh -c \
         "cp /data/db-copies/beats-2026-12-21.db /data/beats.db && rm -f /data/beats.db-wal /data/beats.db-shm"

3. Start the container. What happened after that copy was made (listens, new analyses) isn't in it.

## What's in the data folder

`README.txt` in the folder says the same.

| Name | What it is | Can it be deleted? |
|---|---|---|
| `beats.db`, `beats.db-wal`, `beats.db-shm` | The database: everything found in your songs, your listens, mixes and settings. The three belong together. | Never |
| `secret.key` | Opens the saved passwords of your music servers. | Never |
| `backups` | The backups of your Siansa apps. | Never |
| `db-copies` | The copies of the database. | Better not: they're your way back. Old ones go by themselves. |
| `beats-before-clean.db` | The copy your last **Clean database** made. | Yes, if you're happy with that clean |
| `art`, `mix-covers` | Pictures, fetched or drawn again when needed. | Yes |
| `tmp` | Songs being read and files being uploaded. Each goes when it's done, and every start clears what a stopped run left. | Not while Siansa Beats runs |
