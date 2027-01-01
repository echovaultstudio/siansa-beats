# Set up Siansa Beats

Siansa Beats is the complete package for everything smart in Siansa: mixes, DJ mixes, radios, discovery, scrobbling and your
listening history. It runs in Docker next to your music server and listens to every song once. For that it only reads:
nothing is changed on your music server or in your files.

## What you need

- **Docker** on a machine that can reach your music server: Navidrome, Emby or Jellyfin.
- **About 3 GB of disk** for the image, and room for its database.
- **About 4 GB of memory** free while it works.
- An **NVIDIA graphics card** makes the first analysis many times faster. It isn't needed: see
  [TrueNAS and graphics cards](graphics-card.md).

## Start it

One file, with nothing to fill in:

```
mkdir -p ~/siansa-beats && cd ~/siansa-beats
curl -fsSLO https://raw.githubusercontent.com/echovaultstudio/siansa-beats/main/beats/docker-compose.yml
docker compose up -d
```

Then open `http://<the server>:8090`.

## The Get started card

The **Overview** page has a **Get started** card that walks through the rest, and ticks each step as it's done:

1. **Add your music server** (Settings › Servers): its address, and the user name and password you sign in to Siansa
   with. Navidrome 0.65 or newer asks for an API key instead. Make one in Navidrome under your user's menu ›
   **Players & API keys**, with **Report Real Path** switched on for it.
2. **Choose what to analyse** (Libraries): switch on the libraries you want and press **Start analysis**. Try a small
   library first: a song takes a few seconds on a graphics card, and much longer without one.
3. **Connect the Siansa app**: in the app, open **Settings › Services › Siansa Beats** and enter the address shown under
   Settings › Connect apps, or press **Add this phone** there. A TV is added from the code under its own
   **Settings › Siansa Beats**.

The card also asks which [genre model](analysis.md#genres) to use, and offers to find vocals, which is optional.

Set a password for the page too, under **Settings › Access**. Without one, Siansa Beats answers only your home network.

## Update it

```
docker compose pull && docker compose up -d
```

Run it in the folder with `docker-compose.yml`. What's been analysed is kept.

## Try what's coming

New work is published first as `:dev` (without a graphics card) and `:dev-cuda` (with one). Put that tag in your YAML
instead of `latest` or `cuda`, and restart. It keeps the same data, and so does going back.
