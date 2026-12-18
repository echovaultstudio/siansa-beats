# Security

## Reporting a problem

Please don't open a public issue for a security problem. Report it privately instead, so it can be fixed before
anyone else knows about it:

- **On GitHub:** the **Report a vulnerability** button on this repository's
  [Security tab](https://github.com/echovaultstudio/siansa-beats/security/advisories/new).
- **By email:** help@siansa.app

Please say what you found, how to make it happen, and which version of Siansa Beats you run (in the page's header).
You'll get an answer within a few days. Once it's fixed and released, you'll be credited in the release notes if
you'd like.

## Which versions

Only the newest image gets security fixes: `ghcr.io/echovaultstudio/siansa-beats:latest`, or `:cuda` for a graphics
card. The AudioMuse-AI plugin in `plugins/` is no longer worked on and gets no fixes.

## What counts

Anything that could let someone see or change what they shouldn't: the page without its password, a phone's or TV's
key, someone's listening history or Last.fm connection, your music server's login, or files outside the folders
Siansa Beats is given. Siansa Beats is meant for your home network: running it open to the internet without a
password is not something it protects against.

The Siansa app has its own repository, [echovaultstudio/Siansa](https://github.com/echovaultstudio/Siansa): report
problems in it there.
