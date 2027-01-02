"""What the page does by itself, run in node with a made-up browser (tests/page_in_node.js): the order it asks in as it
opens, the song that's playing, the numbers that follow a listen, and the sign while an answer is on its way."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from beats import web  # noqa: E402
from test_page_script import _scripts  # noqa: E402

SILENT = "Siansa Beats isn't answering; try again shortly."
NBSP = "\u00a0"

# What the service says in every test, unless the test says otherwise: a listener with a history, nothing playing.
SERVICE = """
const listens = (changes, plays) => ({user: "max", changes, all: {listens: plays, first: 1700000000}, playing: [], recent: [], importing: {},
  users: [{user: "max", listens: plays, sources: {}}, {user: "johanna", listens: 2, sources: {}}],
  period: {label: "December 2026", year: 2026, month: 12}, totals: {listens: plays, seconds: 7200}, chart: {points: []}, top: {artists: [], albums: [], songs: []}, genres: []});
answer["api/listens"] = listens(1, 10);
answer["api/listens/now"] = {playing: [], changes: 1};
answer["api/status"] = {counts: {songs: 1, done: 1}, servers: [], events: [], libraries: {}};
answer["api/style/models"] = {models: [], chosen: "", picked: true};
answer["api/analysis/checks"] = {checks: []};
answer["api/genres"] = {styles: {available: false}};
answer["api/libraries"] = [];
const count = (path) => asked.filter(([, one]) => one.replace(/\\?.*/, "") === path).length;
const song = (left, title = "Porcelain") => ({user: "johanna", artist: "Moby", title, left});
"""

# The script's functions that do nothing here: they draw what needs a real page.
QUIET = ("drawMonth", "drawMachine", "drawPeople", "drawServers", "drawStatus", "drawNow", "drawWork", "drawStart", "drawTiles", "drawSetup",
         "drawVocalsAlone", "refreshSongs", "refreshBad")


@unittest.skipUnless(shutil.which("node"), "needs node")
class ThePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.script = "\n".join(_scripts(web.whole("page")))

    def steps(self, steps, quiet=(), inside=""):
        """What ``steps`` (JavaScript, see page_in_node.js) give back; nothing may have gone wrong on the way. ``quiet``:
        more of the script's functions that do nothing here; ``inside``: said at the script's end, with its own names."""
        program = os.path.join(self.folder.name, "program.js")
        with open(program, "w", encoding="utf-8") as f:
            f.write(f"""require({json.dumps(os.path.join(HERE, "page_in_node.js"))}).run(() => {{
{self.script}
{" = ".join((*QUIET, *quiet))} = () => {{}};
{inside}
}}, async ({{at, answer, slow, asked, stored, open, pass, show}}) => {{
{SERVICE}
{steps}
}});
""")
        ran = subprocess.run(["node", program], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        got = json.loads(ran.stdout)
        self.assertEqual(got["wrong"], [])
        return got["given"]

    # ---- in what order it asks ----

    def test_a_page_asks_for_what_it_shows_first_and_for_the_rest_after(self):
        """1.4.5: Listening's own question was among the last of a dozen, and waited behind them."""
        got = self.steps("""
slow["api/listens"] = 1200; slow["api/status"] = 400; slow["api/style/models"] = 300;
await open("#listening");
await pass(2500);
return asked.map(([at, one]) => [at, one.replace(/\\?.*/, "")]);
""")
        self.assertEqual(got[:2], [[0, "api/listens"], [0, "api/listens/now"]])
        self.assertEqual(got[2:], [[1200, "api/status"], [1600, "api/libraries"], [1600, "api/style/models"],
                                   [1900, "api/analysis/checks"], [1900, "api/genres"]])

    def test_the_rest_waits_three_seconds_at_most(self):
        got = self.steps("""
slow["api/portal"] = 20000; answer["api/portal"] = {}; answer["api/mixes"] = {said: "evening", parts: [], shelves: []};
await open("#portal");
await pass(3500);
return asked.map(([at, one]) => [at, one.replace(/\\?.*/, "")]);
""")
        self.assertEqual(got[:4], [[0, "api/mixes"], [0, "api/portal"], [0, "api/on-this-day"], [3000, "api/status"]])

    def test_the_overview_asks_for_the_status_at_once(self):
        got = self.steps("""
await open("#overview");
await pass(100);
return asked[0];
""")
        self.assertEqual(got, [0, "api/status"])

    def test_the_status_is_asked_seldom_where_none_of_it_shows(self):
        """1.4.5: it counts over the whole library, and slowed the page's own answers down."""
        got = self.steps("""
answer["api/status"].counts.queued = 5;  // songs are being analysed
await open("#listening");
await pass(60000);
const there = count("api/status");
await open("#overview");  // its numbers may be 15 s old by now: asked for as it opens
await pass(100);
const opened = count("api/status") - there;
await pass(20000);
return [there, opened, count("api/status") - there - opened];
""")
        self.assertEqual(got, [4, 1, 10])

    def test_a_late_answer_about_another_servers_libraries_isnt_shown(self):
        got = self.steps("""
await open("#overview");
await pass(5000);
answer["api/libraries"] = (address) => [{id: "1", name: address.includes("server=a") ? "First" : "Second", on: true, songs: 1, done: 1}];
slow["api/libraries"] = 3000;
at("server").on.change[0]({target: {value: "a"}});
await pass(100);
slow["api/libraries"] = 0;
at("server").on.change[0]({target: {value: "b"}});
await pass(5000);
return ["First", "Second"].filter((name) => at("libs").innerHTML.includes(name));
""")
        self.assertEqual(got, ["Second"])

    # ---- Listening's settings ----

    def test_where_listens_are_sent_on_to(self):
        """1.9: Last.fm and ListenBrainz, each with its form or how it goes, and its switch."""
        got = self.steps("""
const said = (id) => [at(`tm-${id}`).hidden, at(`tm-${id}-state`).textContent];
answer["api/listens"].users[0].to_listenbrainz = {connected: true, name: "max lb", place: "koito.example", sent: 3, waiting: 1, turned_away: 0, error: "koito.example: HTTP 500 (tried again later)"};
await open("#listening");
await pass(1000);
const first = [said("lastfm"), said("listenbrainz")];
answer["api/listens/to-listenbrainz"] = {};
at("tm-lb-token").value = " token ";
at("tm-listenbrainz").on.submit[0]({preventDefault() {}});
await pass(1000);
return [first, at("tm-lb-token").value, count("api/listens/to-listenbrainz"), count("api/listens")];
""")
        self.assertEqual(got, [[
            [False, "Send max's new listens on to a Last.fm account, as they come in. Listens from a file aren't sent."],
            [True, "max's new listens are sent on to max lb on koito.example: 3 sent, 1 waiting. koito.example: HTTP 500 (tried again later)"]],
            "", 1, 2])

    # ---- Listening, while it's looked at ----

    def test_a_song_comes_and_goes_without_the_page_being_loaded_again(self):
        got = self.steps("""
const shown = () => [at("tm-now").hidden, at("tm-now-what").innerHTML.includes("Porcelain"), at("tm-now-what").innerHTML.includes("johanna")];
at("tm-now").hidden = true;
await open("#listening");
await pass(10000);
const before = shown(), asks = count("api/listens");
answer["api/listens/now"].playing = [song(200)];
await pass(3000);
const playing = shown();
at("tm-now-what").innerHTML += "<!-- as it was drawn -->";
answer["api/listens/now"].playing = [song(197)];
await pass(3000);
const kept = at("tm-now-what").innerHTML.endsWith("<!-- as it was drawn -->");
answer["api/listens/now"].playing = [];
await pass(3000);
return {before, playing, kept, after: shown(), asks: count("api/listens") - asks};
""")
        self.assertEqual(got, {"before": [True, False, False], "playing": [False, True, True], "kept": True, "after": [True, False, False],
                               "asks": 0})

    def test_a_song_goes_on_time_when_the_service_doesnt_answer(self):
        got = self.steps("""
answer["api/listens/now"].playing = [song(20), song(8, "Honey")];
await open("#listening");
await pass(1000);
delete answer["api/listens/now"];  // from here on: no answer
const titles = () => ["Porcelain", "Honey"].filter((title) => at("tm-now-what").innerHTML.includes(title)), seen = [titles()];
for (const ms of [6500, 1000, 11000, 1000]) { await pass(ms); seen.push(titles()); }
return {seen, hidden: at("tm-now").hidden};
""")
        self.assertEqual(got, {"seen": [["Porcelain", "Honey"], ["Porcelain", "Honey"], ["Porcelain"], ["Porcelain"], []], "hidden": True})

    def test_the_numbers_follow_a_listen_and_are_asked_for_once(self):
        got = self.steps("""
await open("#listening");
await pass(5000);
const before = count("api/listens"), said = at("tm-sub").textContent;
answer["api/listens"] = listens(2, 11); answer["api/listens/now"].changes = 2;
slow["api/listens"] = 7000;  // a busy service: the next looks at what's playing come before this answer
await pass(12000);
const follows = count("api/listens") - before, now = at("tm-sub").textContent;
await pass(30000);
return {follows, still: count("api/listens") - before - follows, said, now};
""")
        self.assertEqual((got["follows"], got["still"]), (1, 0))
        self.assertTrue(got["said"].startswith("10 plays") and got["now"].startswith("11 plays"), got)

    def test_a_page_nobody_looks_at_asks_nothing_and_goes_on_when_its_seen(self):
        got = self.steps("""
await open("#listening");
await pass(4000);
show(false);
await pass(4000);  // what was under way
const before = asked.length;
await pass(120000);
const away = asked.length - before;
answer["api/listens/now"].playing = [song(200)];
show(true);
await pass(50);
return [away, at("tm-now-what").innerHTML.includes("Porcelain")];
""")
        self.assertEqual(got, [0, True])

    # ---- the sign while an answer is on its way ----

    def test_the_portal_says_what_its_working_out_until_its_there(self):
        got = self.steps("""
const portal = (range) => ({user: "max", range, listeners: ["max"], sides: [], times: [], charts: [], then_now: [], forgotten: null, heading: null, map: {points: []}, songs: 1, listens: 1});
answer["api/portal"] = (address) => portal(new URL(address, "http://beats/").searchParams.get("range"));
answer["api/mixes"] = {user: "max", said: "evening", parts: [], shelves: []};
const box = at("pt-loads"), sign = box.querySelector(".loading"), old = at("pt-body");
box.children = [sign, old];
const buttons = at("pt-ranges").all = ["90", "year", "all"].map((range) => Object.assign(at("range-" + range), {dataset: {range}}));
const press = (range) => { for (const work of at("pt-ranges").on.click) work({target: {closest: () => at("range-" + range)}}); };
const looks = () => ({says: sign.textContent, faded: !!old.inert, waits: box.classList.contains("waiting"), marked: buttons.filter((b) => b.attrs["aria-pressed"] === "true").map((b) => b.dataset.range).join()});
slow["api/portal"] = 2000;
await open("#portal");
const seen = [looks()];
await pass(2000); seen.push(looks());
press("year"); await pass(1000); seen.push(looks());
press("all"); await pass(1500); seen.push(looks());  // the last year's answer came: it isn't the one waited for
await pass(500); seen.push(looks());
delete answer["api/portal"]; press("90"); await pass(2000); seen.push({...looks(), note: at("pt-sub").textContent});
return {seen, mixes: count("api/mixes"), kept: stored["beats-portal-range"]};
""")
        nothing = {"says": "", "faded": False, "waits": False}
        waits = {"faded": True, "waits": True}
        self.assertEqual(got["seen"], [
            {"says": "Working out the last 90 days…", **waits, "marked": "90"},
            {**nothing, "marked": "90"},
            {"says": "Working out the last year…", **waits, "marked": "year"},
            {"says": "Working out all your listening…", **waits, "marked": "all"},
            {**nothing, "marked": "all"},
            {**nothing, "marked": "all", "note": SILENT},  # no answer: the one there was stays, marked as what it is
        ])
        self.assertEqual(got["mixes"], 1)  # the mixes are the same for every stretch
        self.assertEqual(got["kept"], "all")  # the stretch it opens on next time is the one shown, too

    def test_a_month_pressed_while_a_year_is_on_its_way_is_that_years(self):
        """It opened the month of the year that was still shown."""
        got = self.steps("""
answer["api/listens"] = (address) => {
  const q = new URL(address, "http://beats/").searchParams, year = +q.get("year") || null, month = +q.get("month") || null;
  return {...listens(1, 10), period: {year, month, label: "?"}, months: year === 2026 ? [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 4, 6] : [0, 0, 10, 0, 0, 0, 0, 0, 0, 0, 0, 0]};
};
const buttons = (id, key, values) => at(id).all = at(id).children = values.map((value) => Object.assign(at(id + value), {dataset: {[key]: String(value)}}));
buttons("tm-months", "month", ["", 3, 11]);
const press = (id, value) => { for (const work of at(id).on.click) work({target: {closest: () => at(id + value)}}); };
const pick = (year) => { at("tm-years").value = String(year); for (const work of at("tm-years").on.change) work({}); };
const marked = () => [at("tm-years").value, at("tm-months").all.filter((b) => b.attrs["aria-pressed"] === "true").map((b) => b.dataset.month).join()];
const pale = () => at("tm-months").all.filter((b) => b.classList.contains("empty")).map((b) => b.dataset.month).join();
const looks = () => [at("lt-label").textContent, ...marked(), pale(), at("lt-sub").textContent, at("page-name").textContent];
await open("#machine"); await pass(1000);
const seen = [looks()];
slow["api/listens"] = 1000;
pick(2024); seen.push(looks());  // which of its months have nothing isn't known yet
press("tm-months", 3); seen.push(looks());
await pass(1500); seen.push(looks());
delete answer["api/listens"];
pick(2026); await pass(1500); seen.push(looks());
return seen;
""")
        march = ["March 2024", "2024", "3", "11", "10 plays · 2.0 hours", "Portal · March 2024"]
        self.assertEqual(got, [
            ["November 2026", "2026", "11", "3", "10 plays · 2.0 hours", "Portal · November 2026"],
            ["2024", "2024", "", "", NBSP, "Portal · 2024"],
            ["March 2024", "2024", "3", "", NBSP, "Portal · March 2024"],
            march,
            [*march[:4], SILENT, march[5]],  # no answer: the month there was stays, named and marked as what it is
        ])

    def test_another_listeners_numbers_are_never_the_chosen_ones(self):
        got = self.steps("""
answer["api/listens"] = (address) => {
  const user = new URL(address, "http://beats/").searchParams.get("user") || "max";
  if (user === "anna") throw new TypeError("Failed to fetch");
  return {...listens(1, user === "max" ? 10 : 2), user};
};
const box = at("lm-loads"), sign = box.querySelector(".loading");
const looks = () => [at("tm-sub").textContent, sign.textContent, box.classList.contains("bare")];
const pick = async (user) => { at("tm-user").value = user; for (const work of at("tm-user").on.change) work({}); };
await open("#listening"); await pass(1000);
const seen = [looks()];
slow["api/listens"] = 1000;
for (const user of ["johanna", "anna", "max"]) { await pick(user); seen.push(looks()); await pass(1500); seen.push(looks()); }
return seen;
""")
        waits = [NBSP, "Working out this month…", False]
        self.assertEqual(got, [["10 plays · 2.0 hours so far", "", False], waits, ["2 plays · 2.0 hours so far", "", False],
                               waits, [SILENT, "", True], waits, ["10 plays · 2.0 hours so far", "", False]])

    def test_the_years_are_the_chosen_listeners_and_stay_as_they_are_when_a_listen_comes(self):
        """Another listener's years could be pressed until an answer came, and a new listen took the focus from the one pressed."""
        got = self.steps("""
let plays = 6;
answer["api/listens"] = (address) => {
  const user = new URL(address, "http://beats/").searchParams.get("user") || "max";
  if (user === "anna") throw new TypeError("Failed to fetch");
  return {...listens(1, user === "new" ? 0 : 10), user, period: {year: 2026, month: 11}, months: [], years: user === "max" ? [{year: 2025, listens: 4}, {year: 2026, listens: plays}] : [{year: 2026, listens: 2}]};
};
const years = at("tm-years"), of2026 = Object.assign(at("of2026"), {value: "2026"});
years.all = [of2026];
const unsaid = () => at("tm-years-pick").classList.contains("unsaid");
const looks = () => [unsaid() ? "" : years.textContent, unsaid() ? "" : of2026.textContent, at("tm-travel").hidden, at("lt-empty").hidden];
const pick = (user) => { at("lt-user").value = user; for (const work of at("lt-user").on.change) work({}); };
at("lt-empty").hidden = true;
await open("#machine"); await pass(1000);
const seen = [looks()];
years.innerHTML += "<!-- as it was written -->";
plays = 7; await pass(60000); seen.push(looks());
const kept = years.innerHTML.includes("as it was written");
slow["api/listens"] = 1000;
for (const user of ["johanna", "anna", "new", "max"]) { pick(user); seen.push(looks()); await pass(1500); seen.push(looks()); }
return {seen, kept, lists: ["tm-user", "lt-user", "pt-user"].map((id) => at(id).value)};
""", inside='drawMachine = () => { $("lt-empty").hidden = true; };')
        waits = ["", "", False, True]
        self.assertEqual(got["seen"], [
            ["All time20262025", "2026 · 6 plays", False, True],
            ["All time20262025", "2026 · 7 plays", False, True],
            waits, ["All time2026", "2026 · 2 plays", False, True],
            waits, waits,  # no answer
            waits, ["", "", True, False],  # no listens: nothing to travel to
            ["", "", False, False], ["All time20262025", "2026 · 7 plays", False, True],  # and back: drawn again, though it's what was drawn last
        ])
        self.assertTrue(got["kept"])
        self.assertEqual(got["lists"], ["max"] * 3)  # one listener for all of them

    def test_a_year_with_nothing_played_is_in_the_list_while_its_shown(self):
        """1.5.1: a listener's last month opens first, also when it's in a year they played nothing in."""
        got = self.steps("""
answer["api/listens"] = (address) => {
  const q = new URL(address, "http://beats/").searchParams, year = +q.get("year") || null, month = +q.get("month") || null;
  return {...listens(1, 10), period: {year, month, label: "?"}, years: [{year: 2009, listens: 4}, {year: 2024, listens: 6}]};
};
const looks = () => [at("tm-years").value, at("tm-years").textContent];
await open("#machine"); await pass(1000);
const seen = [looks()];
for (const year of ["2009", ""]) {
  at("tm-years").value = year; for (const work of at("tm-years").on.change) work({});
  await pass(1000); seen.push([...looks(), at("lt-label").textContent]);
}
return seen;
""")
        self.assertEqual(got, [["2026", "All time202620242009"], ["2009", "All time20242009", "2009"], ["", "All time20242009", "All time"]])

    def test_on_this_day_is_the_same_in_every_stretch(self):
        """1.5: asked for once, and there with no song's sound known as well: the note then says that the part below comes."""
        got = self.steps("""
const portal = (range, songs) => ({user: "max", range, listeners: ["max"], sides: [], times: [], charts: [], then_now: [], forgotten: null, heading: null, map: {points: []}, songs, listens: 9});
let known = 0;
answer["api/portal"] = (address) => portal(new URL(address, "http://beats/").searchParams.get("range"), known);
answer["api/mixes"] = {user: "max", said: "evening", parts: [], shelves: []};
const list = (id, name, about, count) => ({id, name, about, why: "What you played then.", key: id, cover: null, genres: [], tags: [], own: count,
  songs: Array.from({length: count}, (_, n) => ({id: `s${n}`, title: `Song ${n}`, artist: "A", album: "", own: true, plays: n ? 1 : 1200}))});
answer["api/on-this-day"] = {user: "max", lists: [list("day", "A year ago today", "23 December 2025", 3), list("year_ago", "December, last year", "December 2025", 5)]};
const looks = () => ({card: !at("pt-onday-card").hidden && !at("pt-same").hidden, body: !at("pt-body").hidden, note: at("pt-empty").hidden ? "" : at("pt-empty").textContent.split(".")[1].trim()});
const press = (range) => { for (const work of at("pt-ranges").on.click) work({target: {closest: () => Object.assign(at("range-" + range), {dataset: {range}})}}); };
await open("#portal"); await pass(500);
const seen = [looks()], tiles = at("pt-onday").textContent;
known = 40; press("year"); await pass(500); seen.push(looks());
await open("#portal=day"); await pass(100);
const songs = at("pt-mix-songs").textContent, why = at("pt-mix-why").textContent;
answer["api/on-this-day"] = {user: "johanna", lists: [list("day", "A year ago today", "23 December 2025", 3)]};  // another listener's isn't shown
await open("#portal"); await pass(301000); press("all"); await pass(500); seen.push(looks());
return {seen, tiles, songs, why, asked: count("api/on-this-day")};
""")
        self.assertEqual(got["seen"], [
            {"card": True, "body": False, "note": "This part comes once your music is analysed"},
            {"card": True, "body": False, "note": "Try a longer stretch"},
            {"card": False, "body": False, "note": "Try a longer stretch"}])
        # When it's from where the name doesn't say it, else how many songs; and on a list's own page how often each was played.
        self.assertRegex(got["tiles"], r"A year ago today23 December 2025.*December, last year5 songs")
        self.assertRegex(got["songs"], r"Song 0A1[,.\u202f\u00a0 ]?200 plays.*Song 1A1 play.*Song 2A1 play$")
        self.assertEqual(got["why"], "23 December 2025 · What you played then. 3 songs.")
        self.assertEqual(got["asked"], 2)  # once for the first two stretches, and again minutes later

    def test_another_listeners_mixes_are_never_the_chosen_ones(self):
        """The former listener's stayed there in full, when the chosen one's couldn't be had."""
        got = self.steps("""
answer["api/portal"] = {user: "johanna", range: "90"};
answer["api/mixes"] = (address) => {
  const q = new URL(address, "http://beats/").searchParams, user = q.get("user") || "max", part = q.get("part") || "evening";
  if (user === "johanna" && part === "night") throw new TypeError("Failed to fetch");
  return {user, part, days: "weekdays", said: part, based: `${user}'s ${part}.`, parts: ["evening", "night"].map((key) => ({key, said: key, hours: ""})), shelves: []};
};
const looks = () => [at("mx-title").textContent, at("mx-based").textContent, at("mx-note").textContent, at("mx-loads").classList.contains("bare"), at("mx-rest").hidden];
const press = (part) => { for (const work of at("mx-parts").on.click) work({target: {closest: () => ({dataset: {part}})}}); };
await open("#portal"); await pass(1000);
press("night"); await pass(1000);
const seen = [looks()];
at("pt-user").value = "johanna"; for (const work of at("pt-user").on.change) work({}); await pass(1000); seen.push(looks());
press(""); await pass(1000); seen.push(looks());
return seen;
""", quiet=("loadMixSettings", "drawPortal"))
        self.assertEqual(got, [["For the night", "max's night.", "", False, False], ["For the night", "", SILENT, True, True], ["For now", "johanna's evening.", "", False, False]])

    def test_the_mix_settings_open_in_the_mixes_place_and_close_again(self):
        """1.13: the button's own address, so Back closes them too; a link to the former Mixes page opens Your Sound."""
        got = self.steps("""
answer["api/mixes"] = {user: "max", part: "evening", days: "weekdays", said: "evening", based: "", parts: [], shelves: []};
const looks = () => [at("pt-mixes").hidden, at("mx-set").hidden, at("pt-set-open").attrs["aria-pressed"], document.title, location.hash];
const press = () => { for (const work of at("pt-set-open").on.click) work({}); };
await open("#portal"); await pass(1000);
const seen = [looks()];
press(); await open(location.hash); await pass(500); seen.push(looks());
press(); await open(location.hash); await pass(500); seen.push(looks());
await open("#overview"); await pass(500);
await open("#mixes"); await pass(500); seen.push(looks());
return seen;
""", quiet=("loadMixSettings", "refreshPortal"))
        mixes = [False, True, "false", "Portal · Your Sound · Siansa Beats", "#portal"]
        self.assertEqual(got, [mixes, [True, False, "true", "Mix settings · Siansa Beats", "#mixsettings"], mixes, mixes])

    def test_a_former_listeners_late_answer_is_let_go(self):
        """1.13: it put the former listener's name back at the top, over the chosen one's settings."""
        got = self.steps("""
const portal = (user) => ({user, range: "90", listeners: ["max", "johanna"], sides: [], times: [], charts: [], then_now: [], forgotten: null, heading: null, map: {points: []}, songs: 1, listens: 1});
answer["api/portal"] = (address) => portal(new URL(address, "http://beats/").searchParams.get("user") || "max");
answer["api/mixes"] = (address) => ({user: new URL(address, "http://beats/").searchParams.get("user") || "max", listeners: ["max", "johanna"], said: "evening", parts: [], shelves: []});
slow["api/portal"] = 5000;
await open("#portal"); await pass(500);
at("tm-user").value = "johanna"; for (const work of at("tm-user").on.change) work({});
await open("#mixsettings"); await pass(8000);
return at("pt-user").value;
""", quiet=("loadMixSettings",))
        self.assertEqual(got, "johanna")

    def test_for_now_keeps_its_times_of_day_when_this_one_has_no_mix(self):
        """1.13: only For now switched off in the settings takes its card, and the way to another time of day, away."""
        got = self.steps("""
const daily = {key: "daily", mixes: [{id: "daily-1", name: "One", songs: [], energy: null, cover: null}]};
const mixes = (...shelves) => ({user: "max", said: "evening", parts: [], songs: 40, based: "", shelves});
const seen = [];
for (const now of [[{key: "now", note: "", mixes: []}], []]) {
  answer["api/mixes"] = mixes(...now, daily);
  await open("#portal"); await pass(500);
  seen.push([at("mx-now-card").hidden, at("mx-none").hidden]);
  for (const work of at("mx-parts").on.click) work({target: {closest: () => ({dataset: {part: "night"}})}});
  await pass(500); seen.push([at("mx-now-card").hidden, at("mx-none").hidden]);
  for (const work of at("mx-parts").on.click) work({target: {closest: () => ({dataset: {part: ""}})}});
  await open("#overview"); await pass(500);
}
return seen;
""", quiet=("refreshPortal",))
        self.assertEqual(got, [[False, False], [False, False], [True, False], [True, False]])

    def test_nothing_is_waited_for_once_its_known_that_there_are_no_listens(self):
        got = self.steps("""
answer["api/listens"] = listens(1, 0);
const sign = at("lt-loads").querySelector(".loading"), seen = [];
await open("#machine"); await pass(1000);
slow["api/listens"] = 1000;
for (let s = 0; s < 70; s++) { await pass(1000); seen.push([at("lt-label").textContent, at("lt-sub").textContent, sign.textContent].join("|")); }
return [count("api/listens"), [...new Set(seen)], at("lt-empty").hidden];
""")
        self.assertEqual(got, [4, ["Time Machine|No listens yet.|"], False])  # asked twice, for two periods each

    def test_a_time_of_day_is_named_at_once_and_the_one_there_was_stays_without_an_answer(self):
        got = self.steps("""
const said = {early: "early morning", evening: "evening"};
const parts = Object.entries(said).map(([key, name]) => ({key, said: name, hours: "05:00–09:00"}));
answer["api/mixes"] = (address) => {
  const part = new URL(address, "http://beats/").searchParams.get("part") || "evening";
  return {user: "max", part, days: "weekdays", said: said[part], based: `From the ${part}.`, parts, shelves: [{key: "now", note: `Note on the ${part}`, mixes: []}]};
};
at("mx-parts").all = ["", "early", "evening"].map((part) => Object.assign(at("part-" + part), {dataset: {part}}));
at("mx-days").all = ["weekdays", "weekend"].map((days) => Object.assign(at("days-" + days), {dataset: {days}}));
const press = (id, button) => { for (const work of at(id).on.click) work({target: {closest: () => at(button)}}); };
const marked = (id) => at(id).all.filter((b) => b.attrs["aria-pressed"] === "true").map((b) => Object.values(b.dataset)[0]).join();
const looks = () => [at("mx-title").textContent, marked("mx-parts"), at("mx-days").hidden ? "" : marked("mx-days"), at("mx-loads").querySelector(".loading").textContent,
  at("mx-note").classList.contains("unsaid") ? "" : at("mx-note").textContent];
await open("#portal"); await pass(1000);
const seen = [looks()];
slow["api/mixes"] = 1000;
press("mx-parts", "part-early"); seen.push(looks());
await pass(1500); seen.push(looks());
delete answer["api/mixes"];
press("mx-days", "days-weekend"); seen.push(looks());
await pass(1500); seen.push(looks());
return seen;
""", quiet=("loadMixSettings", "refreshPortal"))
        making = "Making your mixes…"
        self.assertEqual(got, [
            ["For now", "", "", "", "Note on the evening"],
            ["For the early morning", "early", "weekdays", making, ""],
            ["For the early morning", "early", "weekdays", "", "Note on the early"],
            ["For the early morning", "early", "weekend", making, ""],
            ["For the early morning", "early", "weekdays", "", SILENT],
        ])

    def test_the_time_machine_names_and_marks_the_year_at_once_and_asks_for_it_beside_the_rest(self):
        got = self.steps("""
answer["api/listens"] = (address) => {
  const q = new URL(address, "http://beats/").searchParams, year = +q.get("year") || null, month = +q.get("month") || null;
  return {...listens(1, 10), period: {year, month, label: [month, year].filter(Boolean).join("/")}};
};
await open("#machine");
await pass(1000);
const first = [at("lt-label").textContent, asked.slice(0, 2).map(([ms, one]) => [ms, one.replace("&tz=UTC", "")])];
slow["api/listens"] = 1000;
at("tm-years").value = "2025"; for (const work of at("tm-years").on.change) work({});
const sign = at("lt-loads").querySelector(".loading");
const pressed = [at("lt-label").textContent, sign.textContent, at("tm-years").value];
await pass(1000);
return {first, pressed, then: [at("lt-label").textContent, sign.textContent]};
""")
        self.assertEqual(got, {
            "first": ["November 2026", [[0, "api/listens?year=2026&month=11"], [0, "api/listens?year=2026&month=12"]]],
            "pressed": ["2025", "Working out 2025…", "2025"],
            "then": ["2025", ""],
        })


if __name__ == "__main__":
    unittest.main()
