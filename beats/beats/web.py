"""The pages' files: each page is a short HTML file here, with its styles and its script kept as files of their own
under ``static/`` (the main page's in parts, one for each area of it, under ``static/page/``).

A browser is sent a page's styles as one file and its script as one file, each made by putting the parts end to end in
the order listed below, exactly as they were when the page was a single file. Each is linked by a name that holds a hash
of what's in it (``static/page.3f9a….js``), so a browser may keep it for good and never asks again until it changes; the
page itself is small and is always sent fresh, so a new version is picked up at once.

Nothing a request says is ever used as a path: :meth:`Site.file` looks the asked name up among the few this module made
itself, so no file outside ``static/`` can be reached through it.
"""

import base64
import hashlib
import os
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")

# The parts of each page, in order: a later part builds on the ones before it (a style further down wins; the script
# runs top to bottom). The letters (fonts.css) are the same on every page.
PAGES = {
    "page": {
        "css": ["fonts.css", "page/base.css", "page/listening.css", "page/lists.css", "page/settings.css", "page/scale.css",
                "page/mixes.css", "page/portal.css", "page/voice.css"],
        "js": ["page/core.js", "page/browse.js", "page/libraries.js", "page/song.js", "page/clean.js", "page/work.js",
               "page/servers.js", "page/menu.js", "page/mixes.js", "page/portal.js", "page/listening.js", "page/genres.js", "page/log.js",
               "page/overview.js", "page/setup.js", "page/loudness.js", "page/sound.js", "page/similar.js"],
    },
    "signin": {"css": ["fonts.css", "signin.css"], "js": ["signin.js"]},
    "add_tv": {"css": ["fonts.css", "add_tv.css"], "js": ["add_tv.js"]},
}
ICON = "icon.svg"
FONTS = [f"fonts/poppins-{weight}.woff2" for weight in (400, 500, 600, 700, 800)]

# How a page names its files: each exactly once.
ICON_TAG = '<link rel="icon" type="image/svg+xml" href="static/icon.svg">'
CSS_TAG = '<link rel="stylesheet" href="static/{name}.css">'
JS_TAG = '<script src="static/{name}.js"></script>'

# How the styles name a font's file: each exactly once.
FONT_URL = 'url("{part}")'

KINDS = {"css": "text/css; charset=utf-8", "js": "text/javascript; charset=utf-8", "svg": "image/svg+xml",
         "woff2": "font/woff2"}

# What a browser may do with a page (sent with each page, :data:`HEADERS`): scripts, styles, pictures, sound and
# requests only from Siansa Beats itself, so a script slipped into a song's title or a server's name is never run. Two
# things are wider than that. Styles written on an element are allowed, as the page writes some itself (a bar's width);
# and pictures may come from any https address, as Discover shows artists' and albums' pictures straight from Deezer.
# The page is never shown inside another site's frame, and a form is only ever sent back here.
POLICY = "; ".join([
    "default-src 'none'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data: https:",
    "media-src 'self'", "connect-src 'self'", "font-src 'self'", "manifest-src 'self'", "form-action 'self'",
    "base-uri 'none'", "frame-ancestors 'none'",
])
HEADERS = {
    "Content-Security-Policy": POLICY,
    "X-Frame-Options": "DENY",  # the same as frame-ancestors, for a browser that only knows this one
    "Referrer-Policy": "same-origin",  # a link to another site doesn't tell it where Siansa Beats lives
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}
# With each styles, script, icon or font file: kept for a year (its name changes when it does), and not for another
# site to load into its own pages.
FILE_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable", "Cross-Origin-Resource-Policy": "same-origin"}


def _read(*path):
    with open(os.path.join(*path), "rb") as f:
        return f.read()


def _joined(name, kind):
    """A page's styles or script, whole: its parts end to end."""
    return b"".join(_read(STATIC, part) for part in PAGES[name][kind])


def _styles(name, address):
    """A page's styles, whole, with each font's file at ``address(part)``."""
    css = _joined(name, "css").decode("utf-8")
    for part in FONTS:
        url = FONT_URL.format(part=part)
        if css.count(url) != 1:
            raise ValueError(f"{name}'s styles should have this once: {url}")
        css = css.replace(url, FONT_URL.format(part=address(part)))
    return css


def _data(part, kind):
    """A file under ``static/`` as a data address."""
    return f"data:{KINDS[kind]};base64," + base64.b64encode(_read(STATIC, part)).decode()


def _shell(name):
    """A page's HTML as it's kept, checked to name its icon, its styles and its script once each."""
    html = _read(HERE, name + ".html").decode("utf-8")
    for tag in (ICON_TAG, CSS_TAG.format(name=name), JS_TAG.format(name=name)):
        if html.count(tag) != 1:
            raise ValueError(f"{name}.html should have this line once: {tag}")
    return html


def whole(name="page"):
    """A page as one file that needs nothing else (text): its styles and script written into it, its icon and
    fonts as data addresses. For the demo, which is built from it (demo/build.py), and for the tests that read the
    page."""
    html = _shell(name)
    html = html.replace(ICON_TAG, ICON_TAG.replace("static/icon.svg", _data(ICON, "svg")))
    html = html.replace(CSS_TAG.format(name=name), "<style>\n" + _styles(name, lambda part: _data(part, "woff2")) + "</style>")
    return html.replace(JS_TAG.format(name=name), "<script>\n" + _joined(name, "js").decode("utf-8") + "</script>")


def _sources():
    """Every file the pages are made from."""
    found = [os.path.join(STATIC, part) for part in [ICON, *FONTS]]
    for name, parts in PAGES.items():
        found.append(os.path.join(HERE, name + ".html"))
        found += [os.path.join(STATIC, part) for kind in ("css", "js") for part in parts[kind]]
    return found


class Site:
    """The pages and their files as a browser is sent them, made once and made again only when a file they come from
    has changed (so a page being worked on shows its changes on the next load)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._seen = None
        self._pages = {}
        self._files = {}  # the name asked for -> (bytes, kind). Old names stay, for a page still open from before.

    def _stamp(self):
        stamp = []
        for path in _sources():
            s = os.stat(path)
            stamp.append((path, s.st_mtime_ns, s.st_size))
        return stamp

    def _fresh(self):
        stamp = self._stamp()
        if stamp == self._seen:
            return
        files, pages = {}, {}

        def named(stem, ext, body):
            name = f"{stem}.{hashlib.sha256(body).hexdigest()[:16]}.{ext}"
            files[name] = (body, KINDS[ext])
            return "static/" + name

        icon = named("icon", "svg", _read(STATIC, ICON))
        # Each font beside the styles that name it, so its name alone is its address.
        fonts = {part: named(os.path.basename(part)[:-len(".woff2")], "woff2", _read(STATIC, part))[len("static/"):]
                 for part in FONTS}
        for name in PAGES:
            html = _shell(name)
            html = html.replace(ICON_TAG, ICON_TAG.replace("static/icon.svg", icon))
            html = html.replace(CSS_TAG.format(name=name), CSS_TAG.format(name=name).replace(
                f"static/{name}.css", named(name, "css", _styles(name, fonts.__getitem__).encode("utf-8"))))
            html = html.replace(JS_TAG.format(name=name), JS_TAG.format(name=name).replace(
                f"static/{name}.js", named(name, "js", _joined(name, "js"))))
            pages[name] = html.encode("utf-8")
        if len(self._files) > 200:  # a page worked on for a long while: the old names needn't pile up
            self._files = {}
        self._files.update(files)
        self._pages, self._seen = pages, stamp

    def page(self, name):
        """A page's HTML (bytes), naming its files as they are now."""
        with self._lock:
            self._fresh()
            return self._pages[name]

    def file(self, name):
        """``(bytes, kind)`` for a styles, script, icon or font file by the name a page gave it, or None. Only an exact name
        this made is found."""
        with self._lock:
            if self._seen is None:
                self._fresh()
            return self._files.get(name)
