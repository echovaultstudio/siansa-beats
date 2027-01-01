# Reaching Siansa Beats from outside your home

Siansa Beats is made for a home network. Its web server is Python's own: simple and fine at home, but not built to
face the internet by itself, and it speaks plain HTTP, so the page's password and the apps' keys cross the network
unencrypted. To reach it from elsewhere, use one of these, and don't open its port (8090) on the router:

- **A VPN into your home** (WireGuard, Tailscale): nothing is open to the internet. With a VPN that gives you an
  address of your home network (WireGuard set up that way), Siansa Beats sees you as at home. Tailscale's own
  addresses (`100.64.0.0/10`) don't count as home: set a password, and add a TV or phone (its QR code or **Add this
  phone**) while on the home network itself.
- **A reverse proxy with HTTPS** in front of it (Caddy, Traefik, nginx): only the proxy is reachable from outside, and
  it encrypts everything. Have it pass on `X-Forwarded-For`, so Siansa Beats can tell requests from the internet from
  those at home, and set a password on the page first (Settings › Access).

Either way, set a password: without one, the page and its API answer only your home network. The page's password
doesn't cover these, which have rules of their own:

- `/api/health` (the version, the beat model's name and whether it's loaded) answers anyone.
- `/apis/listenbrainz/`, for other apps' listens, says what it is to anyone and takes listens with a listener's token.
- The OpenSubsonic side (`/rest/`) asks for a login of your music server on every call. What Siansa Beats answers by itself
  trusts one your server took for five minutes.
