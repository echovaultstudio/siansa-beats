"""The page's script must parse: one mistake there (a name declared twice) leaves the whole page empty."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from beats import web  # noqa: E402


def _scripts(page):
    """What's inside each script tag, read as a browser reads the page."""
    found = []

    class Reader(HTMLParser):
        inside = False

        def handle_starttag(self, tag, attrs):
            if tag == "script":
                self.inside = True
                found.append("")

        def handle_endtag(self, tag):
            if tag == "script":
                self.inside = False

        def handle_data(self, data):
            if self.inside:
                found[-1] += data

    Reader().feed(page)
    return found


class PageScriptTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_page_script_parses(self):
        script = "\n".join(_scripts(web.whole("page")))
        self.assertTrue(script.strip())
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(script)
        try:
            check = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
        finally:
            os.unlink(f.name)
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_the_menu_and_the_pages_match_and_nothing_old_is_said(self):
        """0.43 (pages still spoke of things since removed): every menu entry has its page and the
        script knows it; and the page says nothing of AudioMuse-AI or a plugin, which Siansa Beats no longer has."""
        page = web.whole("page")
        menu = re.findall(r'<a href="#(\w+)" data-view="(\w+)"', page)
        self.assertEqual([a for a, _ in menu], [b for _, b in menu])
        sections = set(re.findall(r'<section data-view="(\w+)"', page))
        views = set(re.search(r'const VIEWS = \[(.*?)\];', page).group(1).replace('"', "").replace(" ", "").split(","))
        self.assertEqual({b for _, b in menu} - sections, set())
        self.assertEqual(sections, views)
        # 0.83: eight entries. Your music, Settings and Activity hold the rest as tabs, and every tab opens something.
        # 1.3: the Portal is one of them, with Your Sound and the Time Machine as its tabs.
        self.assertEqual([b for _, b in menu], ["overview", "libraries", "songs", "portal", "listening", "loudness", "setup", "activity"])
        tabs = re.findall(r'\["(\w+)", "[^"]+"\]', page[page.index("const FAMILIES"):page.index("const TAB_OF")])
        parts = {x.split(":")[0].strip() for x in re.search(r"const SETUP_TABS = \{(.*?)\}", page).group(1).split(",")}
        self.assertEqual(set(tabs) - sections - parts, set())
        self.assertEqual({"portal", "machine", "loudness", "keys", "genres", "voice", "similar", "blends", "report", "activity", "setup"} - set(tabs), set())
        portal = page[page.index('<section data-view="portal">'):page.index('<section data-view="portalmix">')]
        # 1.13: every mix is on Your Sound, in this order, and the stretch stands over only what it changes.
        places = [portal.index(f'id="{one}"') for one in ("pt-set-open", "mx-now-card", "mx-parts", "mx-daily-card", "mx-more-card", "pt-onday-card",
                                                          "pt-ranges", "pt-sides-card", "pt-then-card", "pt-forgotten-card", "pt-times-card", "pt-charts-card", "mx-set-groups")]
        self.assertEqual(places, sorted(places))
        self.assertNotIn("mixes", sections)
        self.assertIn('if (location.hash === "#mixes") history.replaceState(null, "", "#portal")', page)  # an old link still opens them
        # Every part of Settings has a card, and every card a part; what was doubled is said once.
        self.assertEqual(set(re.findall(r'data-part="(\w+)"', page)), {"servers", "analysis", "ai", "access", "connect", "maintenance"})
        self.assertEqual(page.count("<button data-vocals-alone"), 1)  # under Settings only
        self.assertNotIn("events-recent", page)
        self.assertEqual(page.count('id="work"'), 1)
        # 0.52: Voice and mood has its own page, and each of its lines one for its songs.
        self.assertIn("trait", sections)
        # 0.53: one mix's songs.
        self.assertIn("mix", sections)
        for gone in ("audiomuse", "plugin"):
            self.assertNotIn(gone, page.lower(), gone)
        signin = web.whole("signin")
        self.assertIn("beats.reset", signin)  # the way back in is said where it's needed
        self.assertNotIn("audiomuse", signin.lower())


class ListeningTabsTest(unittest.TestCase):
    def test_three_tabs_on_one_line_and_settings_behind_the_cog(self):
        """0.91.2: Listening's tabs fit one line, as many as its grid has columns, and its settings open from the cog in
        the heading. 1.3: three of them, the Time Machine being a part of the Portal with a page of its own."""
        page = web.whole("page")
        tabs = page[page.index('<div class="tm-tabs"'):page.index('<div class="card tm-empty"')]
        self.assertEqual(re.findall(r'data-tab="(\w+)"', tabs), ["month", "profile", "discover"])
        self.assertNotIn("repeat(4", "".join(re.findall(r"\.tm-tabs \{[^}]*\}", page)))
        machine = page[page.index('<section data-view="machine">'):page.index('<section data-view="listening">')]
        self.assertIn('id="tm-years"', machine)
        self.assertNotIn('data-tab="machine"', page)
        hero = page[page.index('<div class="tm-hero">'):page.index('<div class="tm-tabs"')]
        self.assertIn('id="tm-cog"', hero)
        self.assertIn('aria-label="Listening settings"', hero)
        self.assertIn('<div class="tm-panel loads" data-tab="settings"', page)  # the settings themselves are still there
        self.assertIn('tmTab(tm.tab === "settings" ? (tm.before || "month") : "settings")', page)



class LoadingSignTest(unittest.TestCase):
    """1.4.5: numbers on their way are said by a sign at the top of the box they come in, the same on every page that
    works some out."""

    def test_every_box_that_waits_has_the_sign_first_and_the_script_shows_it(self):
        page = web.whole("page")
        boxes = re.findall(r'<div class="(?:tm-panel )?loads"[^>]*? id="([\w-]+)"[^>]*>\s*<div class="card loading" role="status"></div>', page)
        self.assertEqual(boxes, ["mx-loads", "pt-loads", "lt-loads", "dv-loads", "lm-loads", "lp-loads", "ls-loads", "ar-loads"])
        self.assertEqual((page.count('class="card loading"'), len(re.findall(r'class="[^"]*\bloads\b', page))), (len(boxes), len(boxes)))
        script = "\n".join(_scripts(page))
        for box in boxes:
            self.assertIn(f'"{box}"', script)


class PageDownloadsTest(unittest.TestCase):
    def test_mix_settings_open_on_your_sound_with_a_place_for_every_setting(self):
        """1.13: a button in Your Sound's heading opens the settings in the mixes' place. Every setting Siansa Beats has is
        placed on one of their cards (0.63), once, so none is left under More. 0.89 (7 Dec: "a lot more user-friendly… even on
        small mobile screens"): five topics as tabs, each of the three groups of mixes with a card for its covers."""
        from beats import mix_settings
        page = web.whole("page")
        portal = page[page.index('<section data-view="portal">'):page.index('<section data-view="portalmix">')]
        self.assertRegex(portal, r'(?s)id="pt-set-open" aria-pressed="false">.*?Mix settings\s*</button>')
        self.assertIn('<div id="mx-set" hidden>', portal)
        self.assertIn('id="mx-set-groups"', portal)
        parts = page[page.index("var MX_PARTS = ["):page.index("var MX_WORDS")]
        placed = re.findall(r'on: "(\w+)"', parts)
        for names in re.findall(r"more: \[(.*?)\]", parts):
            placed += re.findall(r'"(\w+)"', names)
        self.assertEqual(sorted(placed), sorted(mix_settings.SETTINGS))
        self.assertEqual(re.findall(r'^  \["([^"]+)"', parts, re.M), ["Mixes", "Songs", "Timing", "Siansa app"])
        words = page[page.index("var MX_WORDS"):page.index("var MX_UNITS")]
        self.assertEqual(set(mix_settings.SETTINGS) - set(re.findall(r"(\w+): \[", words)), {"now", "daily"})  # those two are their card's name

    def test_downloads_are_plain_links(self):
        """0.50.2: every Download button is
        a plain link the browser downloads as it comes, as Beats streams it; the page doesn't fetch it whole first."""
        page = web.whole("page")
        links = re.findall(r'<a [^>]*href="([^"]+)"[^>]*\bdownload\b', page)
        self.assertGreaterEqual(len(links), 5)
        self.assertNotIn('closest("a[download]")', page)
        self.assertNotIn("createObjectURL", page)


class DebugSwitchTest(unittest.TestCase):
    """0.100.1 (so debug isn't logged in production by accident): the switch is a card of Settings › Maintenance, and the log's toolbar only says whether it's on."""

    def test_the_switch_is_under_maintenance_and_not_in_the_log(self):
        page = web.whole("page")
        self.assertEqual(page.count('id="log-debug"'), 1)
        card = page[page.rindex('<div class="card"', 0, page.index('id="log-debug"')):page.index('id="log-debug"')]
        self.assertIn('data-part="maintenance"', card)
        self.assertIn("<h3>Debug details</h3>", card)
        toolbar = page[page.index('id="log-card"'):page.index('id="log"', page.index('id="log-card"'))]
        self.assertNotIn("<input", toolbar)
        self.assertIn('id="log-level-note"', toolbar)
        self.assertIn("Settings › Maintenance", page[page.index("function drawLogLevel"):page.index("function drawLogLevel") + 700])


class HelpImproveTest(unittest.TestCase):
    """1.6.0: Help improve Siansa Beats is a card of Settings › Maintenance, off as the page opens, and says what is sent."""

    def test_the_switch_is_under_maintenance_and_off_until_the_service_says_so(self):
        page = web.whole("page")
        self.assertEqual(page.count('id="help-improve"'), 1)
        at = page.index('id="help-improve"')
        card = page[page.rindex('<div class="card"', 0, at):page.index('id="help-improve-note"')]
        self.assertIn('data-part="maintenance"', card)
        self.assertIn("<h3>Help improve Siansa Beats</h3>", card)
        self.assertNotIn("checked", page[page.rindex("<input", 0, at):page.index(">", at)])
        self.assertIn("drawHelpImprove(s.help_improve)", page)
        self.assertIn('api/improve"', page)


class DevicesListTest(unittest.TestCase):
    """0.101.3 (on a phone each device was three lines of grey text with its Remove in the middle; now one line, the
    rest behind a tap): a device is its name and Remove; the rest opens under the name."""

    def test_a_device_is_one_line_with_its_details_folded_under_the_name(self):
        page = web.whole("page")
        self.assertIn('<ul class="servers" id="devices">', page)  # the list the music servers have
        draw = page[page.index("async function drawDevices"):page.index('$("devices").addEventListener')]
        row = draw[draw.index("r.devices.map"):draw.index("if (r.shared)")]
        summary = row[row.index("<summary>"):row.index("</summary>")]
        self.assertIn("esc(d.name)", summary)
        for detail in ("d.added", "d.added_by", "lastUsed(", "DEVICE_KIND"):
            self.assertNotIn(detail, summary, detail)  # not on the line...
            self.assertIn(detail, row[row.index("</summary>"):row.index("</details>")], detail)  # ...but under it
        self.assertIn('data-device="${esc(d.id)}"', row[row.index("</details>"):])  # Remove beside it, not inside
        self.assertIn("data-added=", row)
        # How a device is added is folded away too, word for word what it said.
        told = page[page.index("<h4>Devices with access</h4>"):page.index('id="devices"')]
        self.assertIn('<details class="how"><summary>How a device gets access</summary>', told)
        self.assertIn("its key reaches it encrypted to a key only it has", told)
        self.assertIn("Each has a key of its own; remove one and only it stops working.</p>", told)


class BackupsListTest(unittest.TestCase):
    """0.102: the apps' backups, a line for each device as the devices with access have: its name and Remove, the
    rest under the name. Nothing of what's in a backup is shown."""

    def test_a_devices_backups_are_one_line_with_the_details_under_the_name(self):
        page = web.whole("page")
        self.assertIn('<ul class="servers" id="backups">', page)
        draw = page[page.index("async function drawBackups"):page.index('$("backups").addEventListener')]
        summary = draw[draw.index("<summary>"):draw.index("</summary>")]
        self.assertIn("esc(b.name", summary)
        for detail in ("b.user", "b.app", "all.length", "b.at", "size"):
            self.assertNotIn(detail, summary, detail)
            self.assertIn(detail, draw[draw.index("</summary>"):draw.index("</details>")], detail)
        self.assertIn("data-backup-ids=", draw[draw.index("</details>"):])
        self.assertIn('api("api/backups")', draw)  # the page's own list, not the app's
        # The same list as the devices', down to its focus ring.
        css = page[page.index("#devices li"):]
        for rule in ("#backups li", "#backups summary", "#backups summary:focus-visible", "#backups details[open] summary b"):
            self.assertIn(rule, page, rule)
        self.assertIn("#devices .who, #backups .who", css)
        told = page[page.index('id="backups-card"'):page.index('id="backups"')]
        self.assertIn("locked on the device", told)
        self.assertIn("a forgotten one can't be reset", told)


class PhoneMenuTest(unittest.TestCase):
    def test_the_closed_menu_is_hidden_and_throws_no_shadow(self):
        """1.5.2: on a phone the menu slides out to the left. Closed, it's hidden, so its links can't be reached with the
        keyboard, and it has its shadow only while it's open (closed, the shadow lay on the page's left edge)."""
        page = web.whole("page")
        closed = re.search(r"\n  \.nav \{ position: fixed;[^}]*\}", page).group(0)
        opened = re.search(r"body\.menu-open \.nav \{[^}]*\}", page).group(0)
        self.assertIn("visibility: hidden", closed)
        self.assertNotIn("box-shadow", closed)
        self.assertIn("visibility: visible", opened)
        self.assertIn("box-shadow", opened)
        # Hidden only once it has slid out, and seen from the start as it comes in: the open menu takes the wait off and
        # sets no transition of its own, which would bring the slide back for someone who asked for reduced motion.
        self.assertIn("visibility 0s linear 0.22s", closed)
        self.assertIn("transition-delay: 0s", opened)
        self.assertNotIn("transition:", opened)
        self.assertRegex(page, r"@media \(prefers-reduced-motion: reduce\) \{ \.nav, \.scrim \{ transition: none; \} \}")
        # Closed, it can't keep the focus: that goes back to the menu button.
        self.assertIn('else if (was && ($("nav").contains(document.activeElement) || document.activeElement === document.body)) $("menu").focus();', page)

if __name__ == "__main__":
    unittest.main()
