# Siansa Beats on TrueNAS, or with a graphics card

An NVIDIA card makes the analysis many times faster. The **cuda** image (`ghcr.io/echovaultstudio/siansa-beats:cuda`) uses
the card when the container is given one, and the processor when it isn't. The button at the
top right of the page says which.

## TrueNAS

1. **The NVIDIA driver on TrueNAS** (once): Apps › Configuration › Settings › tick **Install NVIDIA Drivers**,
   Save. `nvidia-smi` in System › Shell should then list the card. (Driver 525 or newer; TrueNAS's is.)
2. **Install it:** Apps › Discover Apps › ⋮ › **Install via YAML**. Name it `siansa-beats`, paste
   [truenas.yml](https://raw.githubusercontent.com/echovaultstudio/siansa-beats/main/beats/truenas.yml) and
   Save. Nothing needs filling in.
3. Open `http://<TrueNAS>:8090`, and follow the **Get started** card ([Set up Siansa Beats](set-up.md)). After the
   first song, the button at the top right names the card. If it says CPU and a warning appears at the top, the container didn't get the GPU: check step 1, and that
   `deploy: … driver: nvidia` is in the YAML.

## Its icon on TrueNAS

This is optional. An app installed from YAML shows TrueNAS's own icon, and the YAML has no place
for one: TrueNAS keeps it in a file of its own. To give Siansa Beats its icon:

1. System › Shell, then `sudo -i`.
2. `vim /mnt/.ix-apps/app_configs/siansa-beats/metadata.yaml` (the folder is the name you gave the app).
3. Press `i`, and under `host_mounts: []`, in line with it (two spaces in), add:
   `icon: https://siansa.app/beats-icon.svg`
4. Press `Esc`, type `:wq`, Enter.
5. In Apps, open Siansa Beats' **Edit**, and **Save** without changing anything: the icon shows from then on.

TrueNAS writes that file again when the app is edited or updated; if the icon goes, add the line again.

## Another Docker server

You need NVIDIA's container toolkit. In the folder with `docker-compose.yml`:

```
curl -fsSLO https://raw.githubusercontent.com/echovaultstudio/siansa-beats/main/beats/docker-compose.gpu.yml
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d
```

Use the same two `-f` files when you update.

## Settings for the card

- `BEATS_DEVICE`: `auto` (the default), `cpu`, `cuda`, or `cuda:1` for the second GPU.
- `BEATS_FLOAT16=1`: half precision on the GPU. Faster and lighter on memory, but its readings can differ slightly
  from the full precision the model was tested in; compare a few songs before keeping it on.
- The song is decoded on the CPU either way (ffmpeg); only the model runs on the GPU. The GPU's memory a song
  needed is handed back after it. The models themselves stay loaded between songs and go
  when there was nothing for them to do for about ten minutes; the one for the vocals counts by itself.
