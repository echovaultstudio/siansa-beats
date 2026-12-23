// Runs the page's script in node: made-up elements, a clock of its own, and a service that answers what the test says.
// It's run in a folder that has page.js, the page's script, and steps.js, the test's steps: the body of an async function
// that returns what the test looks at. The steps have: at(id), an element, with `all` (what its querySelectorAll finds)
// and `on` (its listeners); answer[path] = a value, or a function of the question's address; slow[path] = ms until that
// answer; asked, [[ms since the start, address]]; quiet, the script's functions that do nothing here (they draw what
// needs a real page); open(hash) goes to a page; pass(ms) lets time go by; show(seen) puts the tab in front or away;
// page(code) runs code beside the script, for its own names.
const fs = require("fs"), vm = require("vm");

// What some HTML says: all that's outside its tags.
const words = (html) => html.split("<").map((part, n) => n ? part.slice(part.indexOf(">") + 1) : part).join("");

function element(id) {
  const has = new Set(), found = {};
  return {
    id, hidden: false, dataset: {}, style: {setProperty() {}}, children: [], innerHTML: "", value: "", on: {}, all: [], attrs: {},
    classList: {contains: (c) => has.has(c), add: (c) => has.add(c), remove: (c) => has.delete(c), toggle: (c, on) => ((on ?? !has.has(c)) ? has.add(c) : has.delete(c))},
    addEventListener(what, work) { (this.on[what] = this.on[what] || []).push(work); },
    setAttribute(name, value) { this.attrs[name] = value; }, removeAttribute(name) { delete this.attrs[name]; }, getAttribute(name) { return this.attrs[name] ?? null; },
    querySelector(what) { return found[what] = found[what] || element(what); }, querySelectorAll() { return this.all; }, closest: (what) => element(what),
    append() {}, getBoundingClientRect: () => ({width: 0, height: 0}), getContext: () => new Proxy({}, {get: () => () => ({}), set: () => true}),
    get textContent() { return words(this.innerHTML); }, set textContent(said) { this.innerHTML = String(said); },
    get firstChild() { return element("text"); },
  };
}
const elements = {}, at = (id) => elements[id] = elements[id] || element(id);

const start = Date.UTC(2026, 11, 23, 12);
const clock = {now: start, last: 0, set: new Map()};
const later = (work, ms = 0, every = 0) => { clock.set.set(++clock.last, {work, at: clock.now + ms, every}); return clock.last; };
const stop = (id) => { clock.set.delete(id); };
const settled = () => new Promise((done) => setImmediate(done));  // everything that waits on nothing but answers has run
async function pass(ms) {
  const end = clock.now + ms;
  for (await settled(); ; await settled()) {
    const [id, due] = [...clock.set].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at || a[0] - b[0])[0] || [];
    if (!due) break;
    clock.now = Math.max(clock.now, due.at);
    if (due.every) due.at = clock.now + due.every; else stop(id);
    due.work();
  }
  clock.now = end;
}
class Clock extends Date { constructor(...when) { if (when.length) super(...when); else super(clock.now); } static now() { return clock.now; } }

const answer = {}, slow = {}, asked = [], quiet = [], wrong = [];
async function fetch(address) {
  const path = address.replace(/\?.*/, "");
  asked.push([clock.now - start, address]);
  if (slow[path]) await new Promise((done) => later(done, slow[path]));
  const said = typeof answer[path] === "function" ? answer[path](address) : answer[path];
  if (said === undefined) throw new TypeError("Failed to fetch");  // no answer
  return {ok: true, status: 200, headers: {get: () => "application/json"}, json: async () => JSON.parse(JSON.stringify(said))};
}

const document = Object.assign(element("document"), {getElementById: at, createElement: element, body: element("body"), documentElement: element("html"), hidden: false, baseURI: "http://beats/", title: ""});
const listeners = {};
const browser = {
  document, fetch, URL, URLSearchParams, Intl, Date: Clock, performance: {now: () => clock.now}, navigator: {}, innerWidth: 1000, innerHeight: 800,
  console: {...console, error: (e) => wrong.push(String(e && e.stack || e))}, location: {hash: "", href: "http://beats/", reload() {}},
  history: {replaceState() {}, length: 1}, localStorage: {getItem: () => null, setItem() {}, removeItem() {}}, matchMedia: () => element("media"),
  setTimeout: (work, ms) => later(work, ms), setInterval: (work, ms) => later(work, ms, ms), clearTimeout: stop, clearInterval: stop, requestAnimationFrame: (work) => later(work, 16),
  scrollTo() {}, addEventListener: (what, work) => { (listeners[what] = listeners[what] || []).push(work); }, AbortSignal: {timeout: () => undefined},
};
browser.window = browser;
const show = (seen) => { document.hidden = !seen; for (const work of document.on.visibilitychange || []) work({}); };

process.on("unhandledRejection", (e) => { wrong.push(String(e && e.stack || e)); });
(async () => {
  const script = fs.readFileSync("page.js", "utf8"), steps = fs.readFileSync("steps.js", "utf8");
  const context = vm.createContext(browser), page = (code) => vm.runInContext(code, context);
  let opened = false;
  const open = async (hash) => {
    browser.location.hash = hash;
    if (opened) for (const work of listeners.hashchange) work({});
    else {
      page(script);
      for (const one of quiet) page(`${one} = () => {}`);  // before the first answer: nothing is drawn while the script runs
    }
    opened = true;
    await settled();
  };
  const names = {at, answer, slow, asked, quiet, open, pass, show, page};
  const given = await new Function(...Object.keys(names), `return (async () => {${steps}})();`)(...Object.values(names));
  await settled();
  process.stdout.write(JSON.stringify({given, wrong}));
  process.exit(0);
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
