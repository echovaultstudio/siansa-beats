// ---- the Portal (1.3): a stretch of a listener's listening as things to play ----
// Your Sound: the daily mixes, On this day (1.5), the sides, the sound map, where the listening is heading, then and now,
// forgotten favourites, the times of the week and the charts. range: the stretch it's made from ("90", "year" or "all");
// the daily mixes and On this day are the same in each. onDay: On this day's lists; days: its answers, by what was asked.
const pt = {user: null, range: "90", data: null, asked: 0, open: "", shown: "", onDay: [], days: new Map()};
try { const kept = localStorage.getItem("beats-portal-range"); if (["90", "year", "all"].includes(kept)) pt.range = kept; } catch (e) { /* private window */ }
// A side's colour, by its place: the charts' own colours, in an order that keeps neighbours apart.
const PT_COLOURS = ["--c1", "--c3", "--c5", "--c4", "--c7"];
const PT_RANGE_SAID = {"90": "the last 90 days", year: "the last year", all: "all your listening"};
function ptColour(i) { return i < 0 ? "var(--faint)" : `var(${PT_COLOURS[i % PT_COLOURS.length]})`; }
function ptShare(share) { return `${Math.round(share * 100)}%`; }
// On this day's answer, kept a few minutes as the daily mixes' is; null when none came.
async function askOnDay(url) {
  const had = pt.days.get(url);
  if (had && Date.now() - had.at < 300000) return had.d;
  try {
    const d = await api(url);
    if (pt.days.size > 20) pt.days.clear();
    pt.days.set(url, {at: Date.now(), d});
    return d;
  } catch (e) { return null; }
}
async function refreshPortal() {
  const asked = ++pt.asked, q = new URLSearchParams({tz: TM_ZONE, range: pt.range}), m = new URLSearchParams({tz: TM_ZONE});
  if (pt.user !== null) { q.set("user", pt.user); m.set("user", pt.user); }
  const waits = !pt.data || pt.data.range !== pt.range;
  drawPortalRange(pt.range);
  if (waits) $("pt-sub").textContent = ptSaid(pt.range);
  loading("pt-loads", waits ? `Working out ${PT_RANGE_SAID[pt.range]}…` : "");
  // The daily mixes are the same for every stretch: asked for once in a few minutes, so another stretch waits for its
  // own answer alone (1.4.5).
  const mixesAt = "api/mixes?" + m, had = mixesHad(mixesAt);
  const daily = had && !had.naming ? had : askMixes(mixesAt).catch(() => null);
  let d, mixes, onDay;
  try {
    [d, mixes, onDay] = await Promise.all([api("api/portal?" + q), daily, askOnDay("api/on-this-day?" + m)]);
  } catch (e) {
    if (asked !== pt.asked) return null;
    if (pt.data) { keepRange(pt.data.range); drawPortalRange(pt.range); }  // the one that's still shown
    loading("pt-loads", pt.data ? "" : null);
    $("pt-sub").textContent = SILENT;
    return null;
  }
  if (asked !== pt.asked) return null;
  loading("pt-loads", "");
  pt.data = d;
  pt.daily = mixes && mixes.user === d.user ? (mixes.shelves.find((s) => s.key === "daily") || {mixes: []}).mixes : [];
  if (mixes && mixes.user === d.user) mx.data = mixes;  // a daily mix opens on the mixes' own page, from the same answer
  pt.onDay = onDay && onDay.user === d.user ? onDay.lists : [];
  drawPortal(d);
  return d;
}
// Every mix the Portal opens, wherever it is.
function ptMixes(d) {
  return [...pt.onDay, ...d.sides, ...(d.heading ? [d.heading.mix] : []), ...d.then_now.map((x) => x.mix), ...(d.forgotten ? [d.forgotten] : []),
    ...d.times.map((x) => x.mix), ...d.charts.map((x) => x.mix)];
}
// A mix as a tile: its cover (its first song's when it has none), its name and a line under it.
function ptTile(m, line) {
  const first = m.songs[0] || {};
  const pic = m.cover ? `<span class="art mx-cover-tile"><img loading="lazy" decoding="async" alt="" src="${esc(m.cover)}&amp;size=300"${first.id ? ` data-else="${esc(artUrl("cover", first.id, 300))}"` : ""} data-in data-miss="else"></span>`
    : art("cover", first.id, m.name, 300, "", first.artist);
  return `<a class="ar-album" href="#portal=${encodeURIComponent(m.id)}">${pic}<b>${esc(m.name)}</b><span class="why">${esc(line || m.about || `${m.songs.length} songs`)}</span></a>`;
}
// The line under one of On this day's: when it's from where its name doesn't say, else how many songs.
function ptOnDayLine(m) { return m.id === "day" || m.id === "last_month" ? m.about : `${num(m.songs.length)} songs`; }
function ptMoved(pair, unit, digits) {
  const [before, after] = pair;
  if (before === null || after === null) return "";
  const say = (v) => unit === "%" ? `${Math.round(v * 100)}%` : `${v.toFixed(digits)} ${unit}`;
  return `${say(before)} → ${say(after)}`;
}
// The stretch chosen is kept in this browser.
function keepRange(range) {
  pt.range = range;
  try { localStorage.setItem("beats-portal-range", range); } catch (e) { /* private window */ }
}
// The stretch chosen is marked and said at once: its mixes follow.
function drawPortalRange(range) {
  $("pt-ranges").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.range === range)));
}
const ptSaid = (range) => `Mixes made from ${PT_RANGE_SAID[range]}, new each day. The Siansa app shows them under Portal.`;
function drawPortal(d) {
  const users = d.listeners || [];
  $("pt-who").hidden = users.length < 2;
  $("pt-user").innerHTML = users.map((u) => `<option value="${esc(u)}"${u === d.user ? " selected" : ""}>${esc(u || "No name")}</option>`).join("");
  drawPortalRange(d.range);
  const any = d.sides.length || d.heading || d.forgotten || d.times.length || d.charts.length || d.then_now.length || d.map.points.length >= 3 || pt.daily.length;
  $("pt-sub").textContent = ptSaid(d.range);
  // On this day needs no song's sound: with it alone this says why the rest isn't there, above it.
  $("pt-empty").hidden = !!any;
  $("pt-empty").textContent = !d.songs ? `No song's sound is known yet. ${pt.onDay.length ? "The rest of the Portal" : "The Portal"} comes once your music is analysed.` :
    d.listens ? `Not enough was played in ${PT_RANGE_SAID[d.range]} yet. Try a longer stretch.` :
    "Nothing here yet. Turn on Scrobble to Siansa Beats in the Siansa app (Settings › Scrobbling), or bring in a history under Listening's cog.";
  $("pt-body").hidden = !any && !pt.onDay.length;
  // Drawn again only when something of it changed: the same answer leaves every picture where it is.
  // Everything shown counts, the numbers too; not the hour it was asked at.
  const key = JSON.stringify([{...d, at: 0}, [...pt.daily, ...pt.onDay].map((m) => [m.key, m.name, m.cover, m.songs.length])]);
  if (key === pt.shown) return;
  pt.shown = key;
  $("pt-daily-card").hidden = !pt.daily.length;
  $("pt-daily").innerHTML = pt.daily.map(mixTile).join("");
  $("pt-onday-card").hidden = !pt.onDay.length;
  $("pt-onday").innerHTML = pt.onDay.map((m) => ptTile(m, ptOnDayLine(m))).join("");
  $("pt-sides-card").hidden = !d.sides.length;
  $("pt-sides").innerHTML = d.sides.map((s, i) => `<a class="pt-side" href="#portal=${esc(s.id)}" style="--c: ${ptColour(i)}">` +
    `<span class="pt-share">${ptShare(s.share)} of your plays</span><b>${esc(s.name)}</b>` +
    `<span class="pt-chips">${(s.genres || []).slice(0, 2).map((g) => `<span class="chip">${esc(g)}</span>`).join("")}</span>` +
    `<span class="pt-facts">${[s.tempo ? `${Math.round(s.tempo)} BPM` : "", s.energy === null ? "" : `Energy ${Math.round(s.energy * 100)}%`, s.when ? s.when.said : ""].filter(Boolean).map((said) => esc(said)).join(" · ")}</span></a>`).join("");
  drawPortalMap(d);
  const h = d.heading;
  $("pt-heading-card").hidden = !h;
  if (h) {
    $("pt-heading-said").textContent = h.said === "Steady" ? "Lately you've stayed where you are." : `Lately you've moved: ${h.said.toLowerCase()}.`;
    $("pt-moves").innerHTML = [["Tempo", ptMoved(h.tempo, "BPM", 0)], ["Energy", ptMoved(h.energy, "%")], ["Mood", ptMoved(h.mood, "%")]]
      .filter(([, said]) => said).map(([name, said]) => `<dt>${name}</dt><dd>${esc(said)}</dd>`).join("");
    $("pt-next").innerHTML = ptTile(h.mix);
  }
  $("pt-then-card").hidden = !d.then_now.length;
  $("pt-then").innerHTML = d.then_now.map((x) => ptTile(x.mix, [x.tempo ? `${Math.round(x.tempo)} BPM` : "", (x.mix.genres || [])[0] || ""].filter(Boolean).join(" · "))).join("");
  $("pt-forgotten-card").hidden = !d.forgotten;
  $("pt-forgotten").innerHTML = d.forgotten ? ptTile(d.forgotten, `${d.forgotten.songs.length} songs`) : "";
  $("pt-times-card").hidden = !d.times.length;
  $("pt-times").innerHTML = d.times.map((t, i) => `<li><a href="#portal=${esc(t.mix.id)}" style="--c: ${ptColour(i + 1)}"><i aria-hidden="true"></i>` +
    `<span class="t"><b>${esc(t.said)}</b><span>${esc([t.hours, (t.mix.genres || [])[0], `${ptShare(t.share)} of your plays`].filter(Boolean).join(" · "))}</span></span></a></li>`).join("");
  $("pt-charts-card").hidden = !d.charts.length;
  const most = Math.max(...d.charts.map((c) => c.share), 0.0001);
  $("pt-charts").innerHTML = d.charts.map((c, i) => `<li style="--c: ${ptColour(i)}"><span class="g">${esc(c.genre)}</span>` +
    `<span class="meter" aria-hidden="true"><span class="done" style="width:${Math.round(c.share / most * 100)}%"></span></span>` +
    `<span class="n">${ptShare(c.share)}</span><a class="btn" href="#portal=${encodeURIComponent(c.mix.id)}">Open mix</a></li>`).join("");
}
// The songs played most as dots, each in its side's colour, with where all the stretch's listening sits (a ring) and
// where the last days' do (a filled dot), a dashed line from one to the other.
function drawPortalMap(d) {
  const map = d.map, W = 100, H = 56, pad = 4;
  $("pt-map-card").hidden = map.points.length < 3;
  if (map.points.length < 3) return;
  const at = (x, y) => [pad + x * (W - 2 * pad), pad + (1 - y) * (H - 2 * pad)];
  const dots = map.points.map((p) => { const [x, y] = at(p.x, p.y); return `<circle cx="${x.toFixed(2)}" cy="${y.toFixed(2)}" r="0.9" fill="${ptColour(p.side)}"${p.side >= 0 ? ` data-side="${p.side}"` : ""}/>`; }).join("");
  let move = "";
  if (map.all && map.now) {
    const [ax, ay] = at(...map.all), [nx, ny] = at(...map.now);
    move = `<line x1="${ax}" y1="${ay}" x2="${nx}" y2="${ny}" class="pt-move"/><circle cx="${ax}" cy="${ay}" r="1.8" class="pt-all"/><circle cx="${nx}" cy="${ny}" r="1.8" class="pt-now"/>`;
  }
  $("pt-map").innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Your most played songs as dots, in ${d.sides.length} groups">${dots}${move}</svg>`;
  $("pt-map-legend").innerHTML = d.sides.map((s, i) => `<li style="--c: ${ptColour(i)}"><i></i><a href="#portal=${esc(s.id)}">${esc(s.name)}</a></li>`).join("") +
    (move ? '<li class="pt-key-all"><i></i>All of it</li><li class="pt-key-now"><i></i>The last 30 days</li>' : "");
}
$("pt-map").addEventListener("click", (e) => {
  const dot = e.target.closest("[data-side]"), side = dot && pt.data && pt.data.sides[+dot.dataset.side];
  if (side) location.hash = "#portal=" + side.id;
});
async function openPortalMix(id) {
  const d = pt.data || await refreshPortal();
  const m = d && ptMixes(d).find((one) => one.id === id);
  if (!m) { location.hash = "#portal"; return; }
  pt.open = m.name;
  showView("portalmix", true);
  $("pt-mix-name").textContent = m.name;
  const yours = m.own && m.own < m.songs.length ? `, ${num(m.own)} of them yours` : "";
  $("pt-mix-why").textContent = `${[m.about, m.why].filter(Boolean).join(" · ")} ${num(m.songs.length)} songs${yours}.`.trim();
  $("pt-mix-tags").innerHTML = [...(m.genres || []).slice(0, 2), ...(m.tags || [])].map((t) => `<span class="chip">${esc(t)}</span>`).join("");
  $("pt-mix-songs").innerHTML = m.songs.map((s) => `<li><a href="#song=${encodeURIComponent(s.id)}">${art("cover", s.id, s.title, 96, "s", s.artist)}` +
    `<div class="t"><b>${esc(s.title)}</b><span>${esc(s.artist)}</span></div><span class="own">${s.plays ? `${num(s.plays)} ${s.plays === 1 ? "play" : "plays"}` : s.own && m.own < m.songs.length ? "yours" : ""}</span></a></li>`).join("");
}
$("pt-ranges").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-range]");
  if (!b) return;
  keepRange(b.dataset.range);
  void refreshPortal();
});
$("pt-user").addEventListener("change", () => { pickListener($("pt-user").value); void refreshPortal(); });
$("pt-back").addEventListener("click", () => { location.hash = "#portal"; });
