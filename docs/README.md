# Siansa Beats' guides

These files are the source. Released versions are read at [siansa.app/docs/beats](https://siansa.app/docs/beats), on the
forum, which copies them from `main` within the hour. The copy goes one way: an edit made on the forum is overwritten, so
change the file here.

[`forum.json`](forum.json) lists the pages the forum shows, in the order of its menu. A page's `id` is its address,
siansa.app/docs/`id`, so it never changes. A page with `"repo": "siansa"` is kept in the app's repository.

- [Set up Siansa Beats](set-up.md)
- [On TrueNAS, or with a graphics card](graphics-card.md)
- [The page, part by part](page.md)
- [What it finds in your songs](analysis.md)
- [Several music servers and users](servers.md)
- [Other music apps](other-apps.md)
- [Scrobbling from other apps](scrobbling.md)
- [Settings, passwords and keys](settings.md)
- [Reaching it from outside your home](outside.md)
- [Backups and copies](backups.md)
- [The API](api.md)

`beats/tests/test_docs.py` checks that every page is listed, that links between pages lead somewhere, and that no page is
longer than a forum post can be.

Write for someone who has never seen Siansa Beats: short sentences, everyday words, and how things are now, without version
numbers. What changed in each version goes in [`beats/CHANGELOG.md`](../beats/CHANGELOG.md).
