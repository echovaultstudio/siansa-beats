// ---- the menu: a drawer on a phone; folded away or not on a wide screen (0.42), remembered ----
const WIDE = window.matchMedia("(min-width: 901px)");
function menu(open) {
  const was = document.body.classList.contains("menu-open");
  document.body.classList.toggle("menu-open", open);
  $("menu").setAttribute("aria-expanded", String(open));
  if (open) $("nav").querySelector('[aria-current="page"]')?.focus();
  // Closed, the drawer is hidden and can't keep the focus (1.5.2): it goes back to the button that opens it, also after ✕
  // or a tap beside the drawer, which leaves the focus on nothing.
  else if (was && ($("nav").contains(document.activeElement) || document.activeElement === document.body)) $("menu").focus();
}
function foldMenu(folded) {
  document.body.classList.toggle("nav-folded", folded);
  $("menu").setAttribute("aria-expanded", String(!folded));
  $("menu").title = folded ? "Show the menu" : "Hide the menu";
  try { localStorage.setItem("beats-nav-folded", folded ? "1" : ""); } catch (e) { /* no storage: not remembered */ }
}
try { if (localStorage.getItem("beats-nav-folded") === "1") foldMenu(true); } catch (e) { /* no storage */ }
$("menu").addEventListener("click", () => {
  if (WIDE.matches) foldMenu(!document.body.classList.contains("nav-folded"));
  else menu(true);
});
$("menu-close").addEventListener("click", () => menu(false));
$("scrim").addEventListener("click", () => menu(false));
$("nav").addEventListener("click", (e) => { if (e.target.closest("a")) menu(false); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && document.body.classList.contains("menu-open")) { menu(false); $("menu").focus(); } });

// ---- for phones: shorter lists, folding cards, back to the top ----
const PHONE = window.matchMedia("(max-width: 700px)");
const capOpen = new Set();  // lists shown in full, by id: a refresh doesn't shorten them again
function capList(el) {
  const n = +el.dataset.cap, items = [...el.children].filter((c) => !c.classList.contains("cap-more"));
  const all = !PHONE.matches || capOpen.has(el.id) || items.length <= n + 2;
  items.forEach((c, i) => { c.hidden = !all && i >= n; });
  let more = el.nextElementSibling && el.nextElementSibling.classList.contains("cap-more") ? el.nextElementSibling : null;
  if (all || el.hidden) { if (more) more.hidden = true; if (all) return; }
  if (!more) {
    more = document.createElement("button");
    more.type = "button";
    more.className = "cap-more";
    more.addEventListener("click", () => { capOpen.add(el.id); capList(el); });
    el.after(more);
  }
  more.hidden = el.hidden;  // a list not shown now (another tab's) shows no button either
  more.textContent = `Show all ${num(items.length)}`;
}
document.querySelectorAll("[data-cap]").forEach((el) => {
  new MutationObserver(() => capList(el)).observe(el, {childList: true});
  capList(el);
});
PHONE.addEventListener?.("change", () => document.querySelectorAll("[data-cap]").forEach(capList));
// A card marked data-fold opens and closes by its heading; on a phone it starts closed (data-fold="open": open).
function foldKey(card) { return "beats-fold-" + (card.id || card.querySelector("h3")?.textContent.trim()); }
document.querySelectorAll(".card[data-fold]").forEach((card) => {
  const head = card.querySelector(":scope > h3, :scope > .card-head h3");
  if (!head) return;
  card.classList.add("foldable");
  let kept = null;
  try { kept = localStorage.getItem(foldKey(card)); } catch (e) { /* private window */ }
  card.classList.toggle("folded", kept ? kept === "folded" : PHONE.matches && card.dataset.fold !== "open");
  head.setAttribute("role", "button");
  head.tabIndex = 0;
  const flip = () => {
    const folded = card.classList.toggle("folded");
    head.setAttribute("aria-expanded", String(!folded));
    try { localStorage.setItem(foldKey(card), folded ? "folded" : "open"); } catch (e) { /* private window */ }
  };
  head.setAttribute("aria-expanded", String(!card.classList.contains("folded")));
  head.addEventListener("click", flip);
  head.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(); } });
});
const toTop = document.createElement("button");
toTop.type = "button"; toTop.className = "to-top"; toTop.textContent = "↑ Top"; toTop.hidden = true;
toTop.setAttribute("aria-label", "Back to the top of the page");
toTop.addEventListener("click", () => window.scrollTo({top: 0, behavior: "smooth"}));
document.body.append(toTop);
window.addEventListener("scroll", () => { toTop.hidden = window.scrollY < window.innerHeight * 1.5; }, {passive: true});

// ---- pages ----
// One page at a time, chosen in the side menu (tabs on a phone) and kept in the address (#songs, #song=<id>), so Back
// and a bookmark work.
const VIEWS = ["overview", "libraries", "songs", "portal", "portalmix", "machine", "listening", "mix", "artist", "loudness", "keys", "genres", "voice", "trait", "similar", "blends", "activity", "setup", "report"];
// 0.83: three pages hold several parts, shown as tabs. A tab is a page of its own (Your music, Activity's others), a
// part of Settings (its cards are marked data-part), or the log, which is Activity with Show detail on. The old
// addresses (#setup, #log, #blends…) still open the same thing.
const SETUP_TABS = {setup: "servers", analysis: "analysis", ai: "ai", access: "access", connect: "connect", maintenance: "maintenance"};
const SETUP_SUBS = {servers: "Your music servers.", analysis: "What analyses your music, and how.", ai: "The AI service that names your mixes.",
  access: "Who may open this page, the key the Siansa app uses, and the apps' backups.", connect: "How the Siansa app, or another app, connects.",
  maintenance: "Cleaning the database, the log's debug details and doing analysis again. Rarely needed."};
const FAMILIES = {
  portal: {name: "Portal", tabs: [["portal", "Your Sound"], ["machine", "Time Machine"]]},
  music: {name: "Your music", tabs: [["loudness", "Loudness"], ["keys", "Keys"], ["genres", "Genres"], ["voice", "Voice and mood"], ["similar", "Similar music"]]},
  settings: {name: "Settings", tabs: [["setup", "Servers"], ["analysis", "Analysis"], ["ai", "AI"], ["access", "Access"], ["connect", "Connect apps"], ["maintenance", "Maintenance"]]},
  activity: {name: "Activity", tabs: [["activity", "Activity"], ["blends", "Bad blends"], ["report", "Debug report"]]},
};
const TAB_OF = {trait: "voice", log: "activity", portalmix: "portal", mix: "portal", mixsettings: "portal"};  // marked as that tab
function familyOf(view) { return Object.keys(FAMILIES).find((f) => FAMILIES[f].tabs.some(([v]) => v === (TAB_OF[view] || view))) || null; }
let currentView = null;
function showView(view, keepHash) {
  if (!VIEWS.includes(view) && !SETUP_TABS[view] && !["log", "mixsettings"].includes(view)) view = "overview";
  const before = currentView;
  currentView = view;
  if (UNCOUNTED.includes(before) && !UNCOUNTED.includes(view)) void statusLoop();  // the numbers it shows may be 15 s old
  const section = SETUP_TABS[view] ? "setup" : view === "log" ? "activity" : view === "mixsettings" ? "portal" : view;
  const family = familyOf(view), tab = TAB_OF[view] || view;
  document.querySelectorAll("main > section[data-view]").forEach((sec) => sec.classList.toggle("on", sec.dataset.view === section));
  document.querySelectorAll(".nav [data-view]").forEach((a) => {
    if (a.dataset.view === view || (family && a.dataset.family === family)) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  const tabName = family ? FAMILIES[family].tabs.find(([v]) => v === tab)[1] : "";
  const named = family ? (tabName === FAMILIES[family].name ? tabName : `${FAMILIES[family].name} · ${tabName}`) : document.querySelector(`.nav [data-view="${view}"]`)?.firstChild.textContent.trim() || "";
  if (named) $("page-name").textContent = named;
  $("family-tabs").hidden = !family;
  if (family) $("family-tabs").innerHTML = FAMILIES[family].tabs.map(([v, label]) => `<a href="#${v}"${v === tab ? ' aria-current="page"' : ""}>${esc(label)}${v === "blends" ? `<span class="count">${esc($("tab-blends").textContent)}</span>` : ""}</a>`).join("");
  if (section === "setup") {
    document.querySelectorAll('section[data-view="setup"] [data-part]').forEach((card) => card.classList.toggle("tab-off", card.dataset.part !== SETUP_TABS[view]));
    $("setup-sub").textContent = SETUP_SUBS[SETUP_TABS[view]];
  }
  if (section === "activity") {  // the log is Activity in detail
    const detail = view === "log";
    $("act-detail").checked = detail; $("events-card").hidden = detail; $("log-card").hidden = !detail;
  }
  if (!keepHash && location.hash !== "#" + view) history.replaceState(null, "", "#" + view);
  document.title = `${named || "Overview"} · Siansa Beats`;
  if (view === "genres") void refreshGenres(true);
  if (view === "log") void refreshLog(true);
  if (view === "overview" && typeof refreshNowLog === "function") void refreshNowLog();
  if (view === "loudness" || view === "keys") void refreshLoudness();
  if (view === "similar") drawSimilarStatus();
  if (view === "voice") void refreshVoice(true);
  if (view === "trait") {  // part of Voice and mood: its menu entry stays marked
    document.querySelector('.nav [data-view="voice"]')?.setAttribute("aria-current", "page");
    $("page-name").textContent = "Voice and mood · " + (LINE_NAMES[trait.line] || "Songs");
    document.title = `${LINE_NAMES[trait.line] || "Voice and mood"} · Siansa Beats`;
  }
  if (view === "listening" || view === "machine") void refreshListening();
  if (view === "listening") void watchPlaying();
  if (section === "portal") {  // the Mix settings are Your Sound with the settings in the mixes' place
    const set = view === "mixsettings";
    $("pt-set-open").setAttribute("aria-pressed", String(set));
    $("pt-mixes").hidden = $("pt-about").hidden = set; $("mx-set").hidden = $("mx-set-about").hidden = !set;
  }
  if (view === "portal") { void refreshMixes(); void refreshPortal(); }
  if (view === "portalmix") {
    $("page-name").textContent = "Portal · " + (pt.open || "Mix");
    document.title = `${pt.open || "Mix"} · Siansa Beats`;
  }
  if (section === "setup") { void refreshAi(); void refreshVocals(); void refreshFollow(); }
  if (view === "access") { void drawDevices(); void drawBackups(); }
  if (view === "mix") {
    $("page-name").textContent = "Portal · " + (mx.open || "Mix");
    document.title = `${mx.open || "Mix"} · Siansa Beats`;
  }
  document.body.classList.toggle("no-top", view === "mixsettings");  // its own bar is at the foot there
  if (view === "mixsettings") {
    $("page-name").textContent = "Portal · Mix settings";
    document.title = "Mix settings · Siansa Beats";
    if (!mx.data) void refreshMixes(); else if (!mxSettings) void loadMixSettings();
  }
  if (view === "artist") {  // part of Listening: its menu entry stays marked
    document.querySelector('.nav [data-view="listening"]')?.setAttribute("aria-current", "page");
    $("page-name").textContent = "Listening · " + (ar.name || "Artist");
  }
}
// Going back or forward to another address fires popstate and then hashchange, and both handlers route: the second
// call for the same address straight after the first is let go, so each page asks the service once.
let lastRoute = {hash: null, at: 0};
function route() {
  if (location.hash === "#mixes") history.replaceState(null, "", "#portal");  // a page of its own before 1.13
  const now = performance.now();
  if (location.hash === lastRoute.hash && now - lastRoute.at < 150) return;
  lastRoute = {hash: location.hash, at: now};
  const a = location.hash.match(/^#artist=(.+)$/);
  if (a) { showView("artist", true); void openArtist(decodeURIComponent(a[1])); return; }
  const t = location.hash.match(/^#mixsettings=(\w+)$/);
  if (t) { mxTab = t[1]; showView("mixsettings", true); if (mxSettings) drawMixSettings(); return; }
  const o = location.hash.match(/^#portal=(.+)$/);
  if (o) { void openPortalMix(decodeURIComponent(o[1])); return; }
  const x = location.hash.match(/^#mixes=([\w-]+)$/);
  if (x) { void openMix(x[1]); return; }
  const v = location.hash.match(/^#voice=(\w+)$/);
  if (v && LINE_NAMES[v[1]]) { trait.line = v[1]; showView("trait", true); void openTrait(v[1]); return; }
  const m = location.hash.match(/^#song=(.+)$/);
  if (m) { showView("songs", true); if (selected !== decodeURIComponent(m[1])) { history.replaceState({song: decodeURIComponent(m[1])}, "", location.hash); void openSong(decodeURIComponent(m[1]), true, true); } return; }
  showView(location.hash.slice(1) || "overview", true);
}
window.addEventListener("hashchange", () => { route(); window.scrollTo({top: 0}); });
$("act-detail").addEventListener("change", (e) => { location.hash = e.target.checked ? "#log" : "#activity"; });

