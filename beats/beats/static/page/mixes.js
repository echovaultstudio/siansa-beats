// ---- mixes (0.53): made for a listener from their own listening ----
// part and days: another part of the week than now's, to look at (null: now).
// seen: the answers had in the last minutes by their address, so a time looked at before shows at once (0.89.1).
const mx = {user: null, part: null, days: null, data: null, open: "", asked: 0, seen: new Map(), again: 0};
function mixesUrl() {
  const q = new URLSearchParams({tz: TM_ZONE});
  if (mx.user !== null) q.set("user", mx.user);
  if (mx.part) { q.set("part", mx.part); q.set("days", mx.days || "weekdays"); }
  return "api/mixes?" + q;
}
async function refreshMixes(quiet) {
  const asked = ++mx.asked, url = mixesUrl();
  clearTimeout(mx.again);
  const had = mx.seen.get(url);
  if (had && Date.now() - had.at < 300000 && !quiet) { mx.data = had.d; drawMixes(had.d); }  // shown at once, then made sure of
  let d;
  try { d = await api(url); } catch (e) {
    if (asked === mx.asked) $("mx-note").textContent = "Siansa Beats isn't answering; try again shortly.";
    return null;
  }
  if (mx.seen.size > 40) mx.seen.clear();
  mx.seen.set(url, {at: Date.now(), d});
  if (asked !== mx.asked) return null;
  const listener = mx.data ? mx.data.user : undefined;
  mx.data = d;
  mx.tries = quiet ? (mx.tries || 0) + 1 : 0;
  drawMixes(d);
  // The AI is still naming them (a look at another time doesn't wait for it): asked again shortly, a few times.
  if (d.naming && mx.tries < 4) mx.again = setTimeout(() => refreshMixes(true), 4000);
  if (!mxSettings || listener !== d.user) void loadMixSettings();  // the settings of the listener shown
  return d;
}
// The heading's two colours for each day of the week, Sunday first.
const MX_DAY_COLOURS = [["--c8", "--c4"], ["--c1", "--c3"], ["--c3", "--c4"], ["--c7", "--c1"], ["--c2", "--c5"], ["--c5", "--c7"], ["--c4", "--c2"]];
function drawMixes(d) {
  // Today's colours; a look at the weekend on a weekday has Saturday's, at weekdays on a weekend Monday's.
  const today = new Date().getDay(), weekend = today === 0 || today === 6;
  const day = !mx.part || (d.days === "weekend") === weekend ? today : d.days === "weekend" ? 6 : 1;
  $("mx-hero").style.setProperty("--day-a", `var(${MX_DAY_COLOURS[day][0]})`);
  $("mx-hero").style.setProperty("--day-b", `var(${MX_DAY_COLOURS[day][1]})`);
  $("mx-title").textContent = `Your ${d.said}`;
  if (currentView === "mixes") $("page-name").textContent = `Mixes · ${d.said[0].toUpperCase()}${d.said.slice(1)}`;
  const now = d.shelves.find((s) => s.key === "now");
  $("mx-note").textContent = now ? now.note : "";
  $("mx-based").textContent = d.based;
  if (mxSettings) drawMixSettings();  // how long mixes are kept is shown there
  const users = d.listeners || [];
  $("mx-who").hidden = users.length < 2;
  $("mx-user").innerHTML = users.map((u) => `<option value="${esc(u)}"${u === d.user ? " selected" : ""}>${esc(u || "No name")}</option>`).join("");
  $("mx-parts").innerHTML = `<button type="button" data-part="" aria-pressed="${!mx.part}">Now</button>` +
    d.parts.map((p) => `<button type="button" data-part="${p.key}" aria-pressed="${mx.part === p.key}" title="${p.hours}">${esc(p.said[0].toUpperCase() + p.said.slice(1))}</button>`).join("");
  $("mx-days").hidden = !mx.part;
  $("mx-days").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.days === d.days)));
  const any = d.shelves.some((s) => s.mixes.length);
  $("mx-none").hidden = any;
  $("mx-none-text").textContent = d.songs ? "Not enough music sounds alike yet to make a mix." : "No song's sound is known yet. Mixes come once Sound has analysed your music.";
  // Covers wait for the AI's names (0.90): a cover
  // shown before them was drawn, loaded, then replaced by the one with its name and style. A plain tile until then.
  mx.plain = !!d.naming && (mx.tries || 0) < 3;
  const shelves = d.shelves.filter((s) => s.mixes.length).map((s) => `<div class="card mx-shelf"><h3>${esc(s.key !== "now" ? s.title : mx.part ? `For the ${d.said}` : "For now")}</h3>` +
    (s.key !== "now" && s.note ? `<p class="sub">${esc(s.note)}</p>` : "") +
    `<div class="mx-tiles">${s.mixes.map(mixTile).join("")}</div></div>`).join("");
  // Drawn again only when something of it changed: the same answer leaves every picture where it is.
  if (shelves !== mx.shown) { mx.shown = shelves; $("mx-shelves").innerHTML = shelves; }
}
function mixTile(m) {
  const first = m.songs[0] || {};
  const energy = m.energy === null ? "" : `<span class="mx-meter" title="Energy, against your library">Energy<span class="meter"><span class="done" style="width:${Math.round(m.energy * 100)}%"></span></span></span>`;
  // Its own cover, drawn by Siansa Beats (0.85). 0.90: on a plain tile it fades onto, not over its first song's cover
  // (two pictures one after the other was half of the flashing); that one only for a mix without a cover.
  const pic = m.cover ? `<span class="art mx-cover-tile">${mx.plain ? "" : `<img loading="lazy" decoding="async" alt="" src="${esc(m.cover)}&amp;size=300"${first.id ? ` data-else="${esc(artUrl("cover", first.id, 300))}"` : ""} data-in data-miss="else">`}</span>`
    : art("cover", first.id, m.name, 300, "", first.artist);
  return `<a class="ar-album" href="#mixes=${esc(m.id)}">${pic}<b>${esc(m.name)}</b>` +
    `<span class="why">${esc(m.about || m.why || `${m.songs.length} songs`)}</span>${energy}</a>`;
}
// A cover that can't be had: the mix's first song's instead, once.
function mixCoverElse(img) { const other = img.dataset.else; if (other) { delete img.dataset.else; img.src = other; } else img.remove(); }
async function openMix(id) {
  const d = mx.data || await refreshMixes();
  const m = d && d.shelves.flatMap((s) => s.mixes).find((one) => one.id === id);
  if (!m) { location.hash = "#mixes"; return; }
  mx.open = m.name;
  showView("mix", true);
  $("mx-name").textContent = m.name;
  const yours = m.own && m.own < m.songs.length ? `, ${num(m.own)} of them yours` : "";
  $("mx-why").textContent = `${[m.about, m.why].filter(Boolean).join(" · ")} ${num(m.songs.length)} songs${yours}.`.trim();
  $("mx-tags").innerHTML = [...(m.genres || []).slice(0, 2), ...(m.tags || [])].map((t) => `<span class="chip">${esc(t)}</span>`).join("");
  $("mx-songs").innerHTML = m.songs.map((s) => `<li><a href="#song=${encodeURIComponent(s.id)}">${art("cover", s.id, s.title, 96, "s", s.artist)}` +
    `<div class="t"><b>${esc(s.title)}</b><span>${esc(s.artist)}</span></div><span class="own">${s.own && m.own < m.songs.length ? "yours" : ""}</span></a></li>`).join("");
}
$("mx-parts").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-part]");
  if (!b) return;
  mx.part = b.dataset.part || null;
  if (mx.part && !mx.days) mx.days = mx.data ? mx.data.days : "weekdays";
  if (!mx.part) mx.days = null;
  // The time tapped is marked at once: the mixes follow (0.89.1).
  for (const other of $("mx-parts").querySelectorAll("button")) other.setAttribute("aria-pressed", String(other === b));
  $("mx-note").textContent = "Loading…";
  void refreshMixes();
});
$("mx-days").addEventListener("click", (e) => { const b = e.target.closest("button[data-days]"); if (b) { mx.days = b.dataset.days; void refreshMixes(); } });
$("mx-user").addEventListener("change", () => { pickListener($("mx-user").value); void refreshMixes(); });
$("mx-back").addEventListener("click", () => { location.hash = "#mixes"; });
// Mix settings (0.63): a page of its own. 0.89 (easier to find and set,
// on small phone screens too): topics as tabs, each a few cards; a card is a mix
// (with its switch) or a part of what every mix shares, and its settings are plain rows always in view. Drawn from
// what Siansa Beats says each setting is, so a new one shows by itself (under More) until it's given a place here.
var MX_PARTS = [
  ["Mixes", "Which mixes are made, and how many.", [
    {key: "now", name: "For now", say: "Mixes for this part of the day", on: "now", more: ["now_count"]},
    {key: "daily", name: "Made for you", say: "The kinds of music you play most", on: "daily", more: ["daily_count"]},
    {key: "yours", name: "Your sound", say: "From your own listening", more: ["repeat", "rediscover", "new", "sound", "deep", "forgotten", "repeat_days", "forgotten_days"]},
  ]],
  ["Covers", "The picture each mix gets. Tap one to choose it.", [
    {key: "c-now", name: "For now", more: ["cover_now"]},
    {key: "c-daily", name: "Made for you", more: ["cover_daily"]},
    {key: "c-more", name: "Your sound", more: ["cover_more", "cover_repeat", "cover_rediscover", "cover_new", "cover_sound", "cover_deep", "cover_forgotten"]},
    {key: "c-ai", name: "Automatic covers", say: "Who picks when a cover is set to Automatic", more: ["ai_covers"]},
  ]],
  ["Songs", "What goes into every mix.", [
    {key: "in", name: "What's in a mix", more: ["size", "familiar", "per_artist"]},
    {key: "out", name: "Leave out", more: ["fresh_days", "leave_genres", "leave_artists"]},
  ]],
  ["Timing", "When new mixes come, and what they follow.", [
    {key: "often", name: "How often", say: "Left alone, new mixes come at each part of the day", more: ["renew_hours", "renew_listening"], keep: true},
    {key: "around", name: "Made around", say: "What a mix follows besides your listening", more: ["time_of_day", "weekend_apart", "daylight", "season", "skips", "half_life"]},
  ]],
  ["Siansa app", "How the mixes show in the Siansa app.", [
    {key: "siansa", name: "On Home", more: ["together", "together_count", "ai_names"]},
  ]],
];
// A setting's few words, and a line under them where they need one; without it here, Siansa Beats' own words for it.
var MX_WORDS = {now_count: ["How many"], daily_count: ["How many"],
  repeat: ["On repeat", "Your most played"], rediscover: ["Rediscover", "Old favourites, back again"], new: ["New for you", "Fresh finds near your taste"],
  sound: ["Your sound", "The sound of what you play most"], deep: ["Deep cuts", "Unplayed songs from albums you love"],
  forgotten: ["Forgotten artists", "Artists you played a lot, and not lately"],
  repeat_days: ["On repeat looks back"], forgotten_days: ["Forgotten after", "For Rediscover and Forgotten artists"],
  size: ["Songs in a mix"], familiar: ["Songs you know", "The rest are new to you"], per_artist: ["By one artist, at most"],
  fresh_days: ["Songs played lately", "Left out when played in the last days. 0 leaves none out"],
  leave_genres: ["Genres", "Names, separated by commas"], leave_artists: ["Artists", "Names, separated by commas"],
  time_of_day: ["Time of day", "For the part of the day you listen in"], weekend_apart: ["Weekends", "Apart from weekdays"],
  daylight: ["Daylight", "Calmer when it's dark outside"], season: ["Season", "This time of year counts more"], skips: ["Skips", "Songs you skip count for less"],
  half_life: ["Older listening fades", "A play counts half after this long"],
  together: ["All in one row", "One row on Home, not a row for each group"], together_count: ["Cards in that row, at most"],
  ai_names: ["Names from AI", "Off: Siansa Beats' own names"], ai_covers: ["Designed by AI", "Off: Siansa Beats picks the style itself"],
  cover_repeat: ["On repeat"], cover_rediscover: ["Rediscover"], cover_sound: ["Your sound"], cover_deep: ["Deep cuts"],
  cover_new: ["New for you"], cover_forgotten: ["Forgotten artists"], cover_now: ["For now"], cover_daily: ["Made for you"], cover_more: ["Your sound"],
  renew_hours: ["New mixes"], renew_listening: ["Only when you come back", "New mixes wait until you listen again after a break"]};
// What a number counts, said after it.
var MX_UNITS = {now_count: "mixes", daily_count: "mixes", repeat_days: "days", forgotten_days: "days", size: "songs", familiar: "%", per_artist: "songs",
  fresh_days: "days", half_life: "days", together_count: "cards"};
// A row that shows only while a switch is on.
var MX_NEEDS = {together_count: "together"};
var mxSettings = null;  // var: read by refreshMixes, which may run before this line
var mxOpen = new Set();  // the mixes whose own covers are open on the page
var mxTab = "mixes";  // the topic shown (#mixsettings=covers)
var mxSamples = null;  // each cover style shown small: {style: picture}
function plural(n, one, many) { return `${n} ${n === 1 ? one : many}`; }
function mxTabKey(title) { return title.toLowerCase().replace(/\W+/g, ""); }
// Whether any of a card's settings isn't as it comes.
function mxTuned(line, d, by) {
  const same = (a, b) => Array.isArray(a) ? a.length === b.length && a.every((x, i) => x === b[i]) : a === b;
  return [line.on, ...line.more].filter((n) => by[n]).some((n) => !same(d.settings[n], by[n].default));
}
// Another listener was picked: an edit is sent for the listener the settings were read for, so they're read again, and a
// first tap on Everything back was for the other one.
function dropMixSettings() { mxSettings = null; mxResetAsked = 0; }
async function loadMixSettings() {
  const user = mx.data ? mx.data.user : "", picked = mx.user;
  let got;
  try { got = await api(`api/mixes/settings?user=${encodeURIComponent(user || "")}`); }
  catch (e) { $("mx-set-note").textContent = e.message; return; }
  if (picked !== mx.user) return;  // another listener was picked meanwhile: theirs are asked for
  mxSettings = got;
  drawMixSettings();
  if (!mxSamples) {  // the small pictures of each style, once; the choices are named without them
    try { mxSamples = (await api("api/mixes/cover-samples")).samples || {}; } catch (e) { mxSamples = {}; }
    if (mxSettings) drawMixSettings();  // gone when another listener was picked meanwhile: drawn with theirs
  }
}
// A cover's styles, in words (0.88); 0.89: a group's can also be a mix of all, and Your sound's each their own.
const COVER_WORDS = {auto: "Automatic", mix: "A mix of all", own: "Each its own", duotone: "Duotone", collage: "Collage of covers", backdrop: "Blurred backdrop", halftone: "Halftone", slices: "Slices",
  artists: "Artist collage", mixed: "Albums and artists", mono: "Black and white mosaic", burst: "Cover burst"};
const COVER_SAYS = {auto: "Picked to fit each mix", mix: "A different style for each mix", own: "Choose for each mix below"};
// The small picture of a choice: the style drawn by Siansa Beats, four of them for a mix of all, a sign for the rest.
function mxCoverPic(choice) {
  const got = mxSamples || {};
  if (got[choice]) return `<span class="mx-cover-pic"><img alt="" src="${got[choice]}"></span>`;
  if (choice === "mix" && got.duotone) return `<span class="mx-cover-pic quad">${["artists", "slices", "burst", "duotone"].map((n) => `<img alt="" src="${got[n] || got.duotone}">`).join("")}</span>`;
  const sign = choice === "own" ? '<path d="M8 10h10v10H8zM24 13h16v4H24zM8 28h10v10H8zM24 31h16v4H24z" fill="currentColor"/>'
    : choice === "mix" ? '<path d="M8 8h14v14H8zM26 8h14v14H26zM8 26h14v14H8zM26 26h14v14H26z" fill="currentColor"/>'
    : choice === "auto" ? '<path d="M24 5l4.5 14.5L43 24l-14.5 4.5L24 43l-4.5-14.5L5 24l14.5-4.5z" fill="currentColor"/>' : "";
  return `<span class="mx-cover-pic">${sign ? `<svg viewBox="0 0 48 48" aria-hidden="true">${sign}</svg>` : ""}</span>`;
}
// How often new mixes come, in words: "at most every 6 hours", "at most once a day", "at most every 3 days".
function renewWords(hours) {
  return !hours ? "at each part of the day" : hours < 24 ? `at most every ${hours} hours` : hours === 24 ? "at most once a day" : hours === 168 ? "at most once a week" : hours % 24 ? `at most every ${hours} hours` : `at most every ${hours / 24} days`;
}
// How far one tap of − or + takes a number: by one for a short range, by more for a long one.
function mxStep(x) { const range = x.high - x.low; return range <= 20 ? 1 : range <= 180 ? 5 : 30; }
// The choices of a cover as pictures to tap, the chosen one marked.
function mxCovers(x, v) {
  return `<div class="mx-covers" role="radiogroup" aria-label="${esc((MX_WORDS[x.name] || [x.label])[0])}: cover">` + x.options.map((o) =>
    `<button type="button" class="mx-cover" role="radio" id="mxs-${x.name}-${o}" aria-checked="${o === v}" data-pick="${x.name}" data-value="${o}"${COVER_SAYS[o] ? ` title="${esc(COVER_SAYS[o])}"` : ""}>` +
    `${mxCoverPic(o)}<span>${esc(COVER_WORDS[o] || o)}</span></button>`).join("") + `</div>`;
}
function mxSettingRow(x, v) {
  const id = `mxs-${x.name}`, [words, say] = MX_WORDS[x.name] || [x.label];
  const text = (tag, more = "") => `<${tag} class="mx-row-text"${more}><b>${esc(words)}</b>${say ? `<span class="note">${esc(say)}</span>` : ""}</${tag}>`;
  // A slider (0.86): 0 is each part of the day, then by 6 hours up to a week.
  if (x.name === "renew_hours") return `<div class="mx-row wide"><label class="mx-row-text" for="${id}"><b>${esc(words)}</b><span class="note" id="${id}-said">${esc(renewWords(v))}</span></label>` +
    `<input type="range" id="${id}" data-set="${x.name}" min="${x.low}" max="${x.high}" step="6" value="${v}" aria-describedby="${id}-said"></div>`;
  if (x.kind === "on") return `<label class="mx-row" for="${id}">${text("span")}<input type="checkbox" class="mx-switch" id="${id}" data-set="${x.name}" ${v ? "checked" : ""}></label>`;
  // One of a few (0.88: a mix's cover style): pictures to pick from; a mix of Your sound opens its own under its line.
  if (x.kind === "choice") return `<details class="mx-own" data-own="${x.name}"${mxOpen.has(x.name) ? " open" : ""}><summary id="${id}">${mxCoverPic(v)}<span class="mx-row-text"><b>${esc(words)}</b><span class="note">${esc(COVER_WORDS[v] || v)}</span></span></summary>${mxCovers(x, v)}</details>`;
  // A number: − and + a finger wide, and the number itself can be typed.
  if (x.kind === "number") return `<div class="mx-row">${text("label", ` for="${id}"`)}<span class="mx-step"><button type="button" data-step="-1" data-for="${x.name}" aria-label="Less: ${esc(words)}"${v <= x.low ? " disabled" : ""}>−</button>` +
    `<input type="number" inputmode="numeric" id="${id}" data-set="${x.name}" min="${x.low}" max="${x.high}" value="${v}">${MX_UNITS[x.name] ? `<span class="mx-unit">${esc(MX_UNITS[x.name])}</span>` : ""}<button type="button" data-step="1" data-for="${x.name}" aria-label="More: ${esc(words)}"${v >= x.high ? " disabled" : ""}>+</button></span></div>`;
  return `<div class="mx-row wide">${text("label", ` for="${id}"`)}<input type="text" id="${id}" data-set="${x.name}" value="${esc(v.join(", "))}" placeholder="None" autocapitalize="words"></div>`;
}
function drawMixSettings() {
  const d = mxSettings, by = Object.fromEntries(d.described.map((x) => [x.name, x]));
  const held = document.activeElement && $("mx-set-groups").contains(document.activeElement) ? document.activeElement.id : "";
  $("mx-set-who").textContent = d.user ? `For ${d.user}. The Siansa app changes the same.` : "The Siansa app changes the same.";
  const placed = new Set(MX_PARTS.flatMap(([, , lines]) => lines.flatMap((l) => [l.on, ...l.more])));
  const rest = d.described.map((x) => x.name).filter((n) => !placed.has(n));
  const parts = MX_PARTS.concat(rest.length ? [["More", "", [{key: "more", name: "More", more: rest}]]] : []);
  const part = parts.find(([title]) => mxTabKey(title) === mxTab) || parts[0];
  $("mx-set-tabs").innerHTML = parts.map(([title, , lines]) => {
    const changed = lines.some((l) => mxTuned(l, d, by));
    return `<a href="#mixsettings=${mxTabKey(title)}"${title === part[0] ? ' aria-current="page"' : ""}>${esc(title)}${changed ? '<span class="count" title="Something here is changed">•</span>' : ""}</a>`;
  }).join("");
  $("mx-set-tabs").querySelector("[aria-current]")?.scrollIntoView({block: "nearest", inline: "nearest"});
  const [, sub, lines] = part;
  $("mx-set-groups").innerHTML = (sub ? `<p class="sub">${esc(sub)}</p>` : "") + lines.filter((l) => (l.on && by[l.on]) || l.more.some((n) => by[n])).map((l) => {
    const v = d.settings, tuned = mxTuned(l, d, by), off = l.on && by[l.on] && !v[l.on];
    let more = l.more.filter((n) => by[n] && (!MX_NEEDS[n] || v[MX_NEEDS[n]]));
    let body, say = l.say || "";
    const group = more.find((n) => /^cover_(now|daily|more)$/.test(n));
    if (group) {  // a group's covers: its choice as pictures, and each mix's own under it where that's the choice
      say = COVER_SAYS[v[group]] || COVER_WORDS[v[group]] || "";
      body = mxCovers(by[group], v[group]) + (v[group] === "own" ? more.filter((n) => n !== group).map((n) => mxSettingRow(by[n], v[n])).join("") : "");
    } else body = more.map((n) => mxSettingRow(by[n], v[n])).join("") + (l.keep ? MX_KEEP : "");
    return `<div class="mx-card${off ? " off" : ""}" data-line="${l.key}"><div class="mx-card-head"><span class="mx-row-text"><h3>${esc(l.name)}</h3>${say ? `<span class="note">${esc(say)}</span>` : ""}</span>` +
      (tuned ? `<button type="button" class="mx-reset" data-auto="${l.key}" aria-label="${esc(l.name)}: back to how it came">Reset</button>` : "") +
      (l.on && by[l.on] ? `<input type="checkbox" class="mx-switch" id="mxs-${l.on}" data-set="${l.on}" aria-label="${esc(l.name)}" ${v[l.on] ? "checked" : ""}>` : "") +
      `</div>${body}</div>`;
  }).join("");
  const kept = $("mx-keep"), days = mx.data && mx.data.keep_days;
  if (kept && days) {
    if (![...kept.options].some((o) => +o.value === days)) kept.add(new Option(`${days} days`, days));
    kept.value = String(days);
  }
  if (held) $(held)?.focus({preventScroll: true});  // drawn again after a change: the control in hand stays in hand
}
// How long a mix given out stays playable (for everyone: Siansa Beats' own setting, not a listener's).
var MX_KEEP = `<label class="mx-row" for="mx-keep"><span class="mx-row-text"><b>Keep a mix playable for</b><span class="note" id="mx-keep-note" role="status">After it was made, from the app's recent plays</span></span><select id="mx-keep">` +
  [1, 3, 7, 14, 30, 90].map((n) => `<option value="${n}">${n} day${n === 1 ? "" : "s"}</option>`).join("") + `</select></label>`;
$("mx-set-groups").addEventListener("click", (e) => {
  if (!mxSettings) return;
  const pick = e.target.closest("[data-pick]"), step = e.target.closest("[data-step]"), auto = e.target.closest("[data-auto]");
  const by = Object.fromEntries(mxSettings.described.map((x) => [x.name, x]));
  if (pick) {
    if (mxSettings.settings[pick.dataset.pick] !== pick.dataset.value) void saveMixSettings({[pick.dataset.pick]: pick.dataset.value});
  } else if (step) {  // − or +: to the next step of its range
    const x = by[step.dataset.for], by_ = mxStep(x), now = mxSettings.settings[x.name];
    const next = Math.max(x.low, Math.min(x.high, (+step.dataset.step > 0 ? Math.floor(now / by_) + 1 : Math.ceil(now / by_) - 1) * by_));
    if (next !== now) void saveMixSettings({[x.name]: next});
  } else if (auto) {  // that card's settings back to how they came
    const line = MX_PARTS.flatMap(([, , lines]) => lines).find((l) => l.key === auto.dataset.auto);
    if (line) void saveMixSettings(Object.fromEntries([line.on, ...line.more].filter((n) => by[n]).map((n) => [n, by[n].default])));
  }
});
// Which mixes' own covers are open, kept over a redraw (a details' toggle doesn't bubble: caught on its way down).
$("mx-set-groups").addEventListener("toggle", (e) => {
  const own = e.target.dataset && e.target.dataset.own;
  if (own) { if (e.target.open) mxOpen.add(own); else mxOpen.delete(own); }
}, true);
$("mx-set-back").addEventListener("click", () => { location.hash = "#mixes"; });
$("mx-set-groups").addEventListener("change", async (e) => {
  const el = e.target.closest("[data-set]");
  if (!el || !mxSettings) return;
  const n = el.dataset.set, x = mxSettings.described.find((d) => d.name === n);
  const value = x.kind === "on" ? el.checked : x.kind === "number" ? Math.max(x.low, Math.min(x.high, Math.round(+el.value) || 0)) : x.kind === "choice" ? el.value : el.value.split(",").map((w) => w.trim()).filter(Boolean);
  await saveMixSettings({[n]: value});
});
$("mx-set-groups").addEventListener("input", (e) => { if (e.target.id === "mxs-renew_hours") $("mxs-renew_hours-said").textContent = renewWords(+e.target.value); });
// Everything back: asked twice, as it can't be taken back.
var mxResetAsked = 0;
$("mx-set-reset").addEventListener("click", async () => {
  if (!mxSettings) return;
  if (Date.now() - mxResetAsked > 6000) {
    mxResetAsked = Date.now();
    $("mx-set-reset").textContent = "Tap again to put everything back";
    setTimeout(() => { $("mx-set-reset").textContent = "Everything back to how it came"; }, 6000);
    return;
  }
  mxResetAsked = 0;
  $("mx-set-reset").textContent = "Everything back to how it came";
  await saveMixSettings(Object.fromEntries(mxSettings.described.map((x) => [x.name, x.default])));
});
async function saveMixSettings(changes) {
  $("mx-set-note").textContent = "Saving…";
  try {
    const user = mxSettings.user, got = await api("api/mixes/settings", {method: "POST", body: JSON.stringify({user, settings: changes})});
    mx.seen.clear();
    if (!mxSettings || mxSettings.user !== user) return;  // saved, and another listener is shown by now
    mxSettings = got;
    drawMixSettings();
    // A cover's style shows at once; what's in a mix shows in the next ones.
    $("mx-set-note").textContent = Object.keys(changes).every((n) => n.startsWith("cover_")) ? "Saved. Covers changed." : "Saved. Shows in your next mixes.";
    void refreshMixes();
  } catch (err) { $("mx-set-note").textContent = err.message; }
}
$("mx-again").addEventListener("click", async () => {
  if (!mxSettings) return;
  $("mx-again").disabled = true;
  $("mx-set-note").textContent = "Making them again…";
  try {
    await api("api/mixes/again", {method: "POST", body: JSON.stringify({user: mxSettings.user})});
    mx.seen.clear();
    await refreshMixes();
    $("mx-set-note").textContent = "Made again";
  } catch (err) { $("mx-set-note").textContent = err.message; }
  $("mx-again").disabled = false;
});
$("mx-set-groups").addEventListener("change", async (e) => {
  if (e.target.id !== "mx-keep") return;
  $("mx-keep-note").textContent = "Saving…";
  try { const got = await api("api/mixes/keep", {method: "POST", body: JSON.stringify({days: +$("mx-keep").value})}); if (mx.data) mx.data.keep_days = got.keep_days; $("mx-keep-note").textContent = `Kept ${got.keep_days} days`; }
  catch (e) { $("mx-keep-note").textContent = e.message; }
});

// ---- the AI service that names the mixes (0.54) ----
const ai = {data: null};
async function refreshAi() {
  try { ai.data = await api("api/ai"); } catch (e) { return; }
  drawAi(true);
}
function drawAi(fill) {
  const d = ai.data;
  if (!d) return;
  if (fill) {
    $("ai-provider").innerHTML = d.providers.map((p) => `<option value="${p.key}"${p.key === d.provider ? " selected" : ""}>${esc(p.label)}</option>`).join("");
    $("ai-on").checked = d.on;
    $("ai-model").value = d.model;
    $("ai-address").value = d.address;
    $("ai-key").value = "";
  }
  const p = d.providers.find((x) => x.key === $("ai-provider").value) || d.providers[0];
  $("ai-address-row").hidden = !p.own_address;
  $("ai-key-row").hidden = !p.needs_key && !p.own_address;
  $("ai-key").placeholder = d.has_key && $("ai-provider").value === d.provider ? "Saved: type a new one to change it" : p.needs_key ? "Needed" : "Only if it asks for one";
  $("ai-model").placeholder = p.model;
  $("ai-hint").textContent = p.hint;
  if (fill) $("ai-note").textContent = d.error ? "Last try: " + d.error : d.ready ? "In use" : d.on ? "Not ready: something's missing" : "";
}
function aiTyped() {
  const typed = {provider: $("ai-provider").value, model: $("ai-model").value.trim(), address: $("ai-address").value.trim()};
  if ($("ai-key").value.trim()) typed.key = $("ai-key").value.trim();
  return typed;
}
$("ai-provider").addEventListener("change", () => {
  const p = ai.data && ai.data.providers.find((x) => x.key === $("ai-provider").value);
  if (p) $("ai-model").value = $("ai-provider").value === ai.data.provider ? ai.data.model : p.model;
  drawAi(false);
});
$("ai-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("ai-note").textContent = "Saving…";
  try { ai.data = await api("api/ai", {method: "POST", body: JSON.stringify({on: $("ai-on").checked, ...aiTyped()})}); drawAi(true); }
  catch (err) { $("ai-note").textContent = err.message; }
});
$("ai-test").addEventListener("click", async () => {
  $("ai-note").textContent = "Asking…";
  try {
    const got = await api("api/ai/test", {method: "POST", body: JSON.stringify(aiTyped())});
    $("ai-note").textContent = got.ok ? `Works: it said "${got.said}"` : got.said;
    // The service's models, to pick one from in the Model box (0.71).
    $("ai-models").innerHTML = (got.models || []).map((m) => `<option value="${esc(m)}"></option>`).join("");
  }
  catch (err) { $("ai-note").textContent = err.message; }
});

