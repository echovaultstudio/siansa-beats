"""0.99: the pages' styles and scripts are files of their own (beats/web.py), sent under names a browser can keep, and
each page comes with rules for the browser. The files were split with security in mind."""

import http.client
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from beats import web  # noqa: E402
from test_service import Service  # noqa: E402


def _tags(html):
    """Every tag of a page with its attributes' names, read as a browser reads them (so <SCRIPT> is found too)."""
    found = []

    class Reader(HTMLParser):
        def handle_starttag(self, tag, attrs):
            found.append((tag, {name for name, _ in attrs}))

    Reader().feed(html)
    return found


class FilesTest(unittest.TestCase):
    def test_every_file_is_listed_once_and_every_listed_file_is_there(self):
        """Only the letters (fonts.css) are in more than one page: they're the first styles of each."""
        for parts in web.PAGES.values():
            self.assertEqual(parts["css"][0], "fonts.css")
        listed = [part for parts in web.PAGES.values() for part in parts["css"][1:] + parts["js"]] + [
            "fonts.css", web.ICON, *web.FONTS]
        self.assertEqual(len(listed), len(set(listed)))
        there = []
        for folder, _, names in os.walk(web.STATIC):
            there += [os.path.relpath(os.path.join(folder, n), web.STATIC).replace(os.sep, "/") for n in names]
        self.assertEqual(sorted(there), sorted(listed))

    def test_a_page_as_one_file_has_its_styles_its_script_and_its_icon_in_it(self):
        for name in web.PAGES:
            page = web.whole(name)
            self.assertEqual((page.count("<style>"), page.count("</style>")), (1, 1), name)
            self.assertEqual((page.count("<script>"), page.count("</script>")), (1, 1), name)
            self.assertIn('href="data:image/svg+xml;base64,', page)
            self.assertNotIn('"static/', page)

    def test_every_page_is_in_poppins_with_every_weight_it_uses(self):
        for name in web.PAGES:
            css = web._joined(name, "css").decode()
            self.assertEqual(css.count("--sans:"), 1, name)
            self.assertIn('--sans: "Poppins", ', css)
            self.assertIn("var(--sans)", css)
            self.assertEqual(re.findall(r'url\("([^"]+)"\)', css), web.FONTS, name)  # no font from anywhere else
            page = web.whole(name)
            self.assertEqual(page.count('url("data:font/woff2;base64,'), len(web.FONTS), name)
        for part in web.FONTS:
            self.assertEqual(web._read(web.STATIC, part)[:4], b"wOF2", part)

    def test_no_script_or_styles_are_written_into_a_page(self):
        """The browser is told to run only script files from Siansa Beats (web.POLICY), so a script in the markup, or
        on an element (onclick=, onerror=), would simply not run: none may be written."""
        for name, parts in web.PAGES.items():
            with open(os.path.join(web.HERE, name + ".html"), encoding="utf-8") as f:
                html = f.read()
            tags = _tags(html)
            self.assertEqual([attrs for tag, attrs in tags if tag == "script" and "src" not in attrs], [], name)
            self.assertNotIn("style", [tag for tag, _ in tags], name)
            self.assertEqual([a for _, attrs in tags for a in attrs if a.startswith("on")], [], name)
            texts = {name + ".html": html}
            for part in parts["js"]:
                with open(os.path.join(web.STATIC, part), encoding="utf-8") as f:
                    texts[part] = f.read()
            for where, text in texts.items():
                self.assertEqual(re.findall(r"""[\s"']on[a-z]+\s*=\s*["'\\]""", text), [], where)
                self.assertNotIn("javascript:", text.lower(), where)
                for risky in ("eval(", "new Function(", "document.write("):
                    self.assertNotIn(risky, text, where)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_each_part_of_the_script_parses_by_itself(self):
        for parts in web.PAGES.values():
            for part in parts["js"]:
                check = subprocess.run(["node", "--check", os.path.join(web.STATIC, part)], capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, part + ": " + check.stderr)

    def test_the_rules_for_the_browser(self):
        rules = dict(rule.split(" ", 1) for rule in web.POLICY.split("; "))
        self.assertEqual(rules["default-src"], "'none'")
        self.assertEqual(rules["script-src"], "'self'")  # no 'unsafe-inline', no 'unsafe-eval', nobody else's scripts
        self.assertEqual(rules["connect-src"], "'self'")
        self.assertEqual(rules["frame-ancestors"], "'none'")
        self.assertEqual(rules["base-uri"], "'none'")
        self.assertEqual(rules["form-action"], "'self'")
        self.assertNotIn("*", web.POLICY)


class SiteTest(unittest.TestCase):
    """The pages as they're sent, made from a copy of the files so one can be changed."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="beats-web-")
        for name in web.PAGES:
            shutil.copy(os.path.join(web.HERE, name + ".html"), self.tmp)
        shutil.copytree(web.STATIC, os.path.join(self.tmp, "static"))
        self.was = (web.HERE, web.STATIC)
        web.HERE, web.STATIC = self.tmp, os.path.join(self.tmp, "static")

    def tearDown(self):
        web.HERE, web.STATIC = self.was
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_page_names_its_files_by_what_is_in_them_and_a_change_gives_a_new_name(self):
        site = web.Site()
        page = site.page("page").decode()
        names = re.findall(r'"static/([^"]+)"', page)
        self.assertEqual([re.sub(r"\.[0-9a-f]{16}\.", ".", n) for n in names], ["icon.svg", "page.css", "page.js"])
        script, kind = site.file(names[2])
        self.assertEqual(kind, "text/javascript; charset=utf-8")
        self.assertEqual(script, web._joined("page", "js"))  # the parts end to end, nothing added
        self.assertTrue(script.startswith(b'"use strict";'))
        self.assertEqual(site.page("page").decode(), page)  # nothing changed: the same names
        with open(os.path.join(web.STATIC, "page", "similar.js"), "a", encoding="utf-8") as f:
            f.write("// changed\n")
        again = re.findall(r'"static/([^"]+)"', site.page("page").decode())
        self.assertEqual(again[:2], names[:2])
        self.assertNotEqual(again[2], names[2])
        self.assertTrue(site.file(again[2])[0].endswith(b"// changed\n"))
        self.assertEqual(site.file(names[2])[0], script)  # a page opened before the change still gets its script

    def test_only_a_name_it_made_is_found(self):
        site = web.Site()
        site.page("page")
        for name in ("page.js", "page/core.js", "signin.css", "icon.svg", "../server.py", "..", "", "page.0000000000000000.js"):
            self.assertIsNone(site.file(name), name)

    def test_a_page_that_names_a_file_twice_or_not_at_all_is_refused(self):
        with open(os.path.join(self.tmp, "signin.html"), "a", encoding="utf-8") as f:
            f.write(web.JS_TAG.format(name="signin"))
        with self.assertRaises(ValueError):
            web.Site().page("signin")


class ServedTest(Service):
    def get(self, path, headers=None):
        """A GET with the path sent exactly as written (no tidying of ``..``): ``(status, headers, body)``."""
        host, port = urllib.parse.urlsplit(self.base).netloc.split(":")
        connection = http.client.HTTPConnection(host, int(port), timeout=10)
        try:
            connection.request("GET", path, headers=headers or {})
            r = connection.getresponse()
            return r.status, r.headers, r.read()
        finally:
            connection.close()

    def test_the_page_comes_with_its_rules_and_its_files_are_kept(self):
        self.start()
        status, headers, page = self.get("/")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Security-Policy"], web.POLICY)
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["Referrer-Policy"], "same-origin")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Cache-Control"], "no-store")  # the page itself is always asked for again
        self.assertNotIn(b"<style", page)
        names = re.findall(rb'"(static/[^"]+)"', page)
        self.assertEqual(len(names), 3)
        for name, kind in zip(names, ("image/svg+xml", "text/css; charset=utf-8", "text/javascript; charset=utf-8")):
            status, headers, body = self.get("/" + name.decode())
            self.assertEqual((status, headers["Content-Type"]), (200, kind))
            self.assertEqual(headers["Cache-Control"], "public, max-age=31536000, immutable")
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
            self.assertTrue(body)
        # The styles name each font's file, found beside them and kept as they are.
        styles = self.get("/" + names[1].decode())[2]
        fonts = re.findall(rb'url\("([^"]+)"\)', styles)
        self.assertEqual(len(fonts), len(web.FONTS))
        for font in fonts:
            status, headers, body = self.get(urllib.parse.urljoin("/" + names[1].decode(), font.decode()))
            self.assertEqual((status, headers["Content-Type"], body[:4]), (200, "font/woff2", b"wOF2"))
            self.assertEqual(headers["Cache-Control"], "public, max-age=31536000, immutable")
        # Sent squeezed to a browser that takes it.
        status, headers, body = self.get("/" + names[2].decode(), {"Accept-Encoding": "gzip"})
        self.assertEqual(headers["Content-Encoding"], "gzip")
        # HEAD: the same headers, nothing after them.
        request = urllib.request.Request(self.base + "/" + names[1].decode(), method="HEAD")
        with urllib.request.urlopen(request, timeout=10) as r:
            self.assertEqual((r.status, r.read()), (200, b""))

    def test_nothing_but_those_files_is_reached(self):
        self.start()
        for path in ("/static/page.js", "/static/page/core.js", "/static/nope.0123456789abcdef.js", "/static/",
                     "/static/../server.py", "/static/..%2fserver.py", "/static/%2e%2e/server.py", "/static/..",
                     "/static//etc/passwd", "/static/page.html", "/static/../../README.md", "/static/..\\server.py"):
            status, headers, body = self.get(path)
            self.assertEqual(status, 404, path)
            self.assertNotIn(b"import ", body, path)

    def test_with_a_password_the_sign_in_page_gets_its_files_and_nothing_else_opens(self):
        self.start(password="correct horse")
        for path in ("/", "/somewhere/deeper"):  # wherever the browser was sent, the sign-in page finds its files
            status, headers, page = self.get(path)
            self.assertEqual(status, 200)
            self.assertIn(b"Sign in", page)
            self.assertEqual(headers["Content-Security-Policy"], web.POLICY)
            self.assertNotIn(b"<script>", page)
            names = re.findall(rb'"(static/[^"]+)"', page)
            self.assertEqual(len(names), 3)
            for name in names:
                at = urllib.parse.urljoin(path, name.decode())
                self.assertEqual(self.get(at)[0], 200, at)
        self.assertEqual(self.get("/api/status")[0], 401)
        self.assertEqual(self.get("/static/nope.js")[0], 404)  # not the sign-in page, which a browser would take for a script
        # The page's own script is open too: it's the public source, and holds nothing of this server.
        _, page = self.call("/", raw=True)  # signed in
        script = re.findall(rb'"(static/page\.[0-9a-f]{16}\.js)"', page)[0].decode()
        status, _, body = self.get("/" + script)
        self.assertEqual(status, 200)
        for secret in (b"correct horse", self.fake.url.encode()):
            self.assertNotIn(secret, body)

    def test_add_a_tv_keeps_its_own_referrer_rule(self):
        self.start()
        r, page = self.call("/add-tv?code=abc&pk=xyz&name=TV", raw=True)
        self.assertEqual(r.headers["Referrer-Policy"], "no-referrer")  # its address holds the TV's code
        self.assertEqual(r.headers["Content-Security-Policy"], web.POLICY)
        self.assertIn(b"static/add_tv.", page)


if __name__ == "__main__":
    unittest.main()
