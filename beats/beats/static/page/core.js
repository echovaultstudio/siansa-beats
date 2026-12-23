"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const fmt = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v)) ? "–" : Number(v).toFixed(d);
const num = (n) => (n ?? 0).toLocaleString();
const pct = (v) => (v === null || v === undefined) ? "–" : Math.round(v * 100) + "%";
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const BUSY = ["downloading", "decoding", "ready", "analysing"];
const SHOWN = 25;  // artists, albums or songs listed at once (0.84; 200 songs before): Show more brings the next
let songs = [], filter = "all", selected = null, detail = null, lastCounts = "", status = null;
let songsAsked = 0, songsTimer = null, libraries = [], picked = null;
let genreList = [];  // the genres as the Genres page lists them (drawGenreBars)  // picked: the ticks not started yet

// The music server whose songs the pages show: none chosen means the default one. Kept in this browser.
let server = null;
try { server = localStorage.getItem("beats-server") || null; } catch (e) { /* private window */ }
// A request about a server's songs names it; the servers themselves, the log and similar music don't.
function forServer(path) {
  if (!server || !path.startsWith("api/") || /^api\/(servers|access|log|health|debug|v1\/similar)/.test(path)) return path;
  return path + (path.includes("?") ? "&" : "?") + "server=" + encodeURIComponent(server);
}
let signingOut = false, asking = 0;  // asking: how many questions have no answer yet
// A question that never gets its answer (the service was restarted, a phone changed networks) is given up after a
// minute, or the patience given (1.4.5): what's asked every few seconds waited for it for good, until the page was
// loaded again. No answer is said in these words, not in the browser's ("Failed to fetch").
const SILENT = "Siansa Beats isn't answering; try again shortly.";
async function api(path, {patience = 60000, ...options} = {}) {
  const reads = !options.method || options.method === "GET";
  let r, body;
  asking += 1;
  try {
    r = await fetch(forServer(path), {headers: {"Content-Type": "application/json"},
      ...(reads && AbortSignal.timeout ? {signal: AbortSignal.timeout(patience)} : {}), ...options});
    body = r.headers.get("Content-Type")?.includes("json") ? await r.json() : await r.text();
  } catch (e) { throw new Error(SILENT, {cause: e}); } finally { asking -= 1; }
  // Signed out (the session ended, or the password changed elsewhere): the sign-in page takes over.
  if (r.status === 401 && !signingOut) { signingOut = true; location.reload(); }
  if (!r.ok) throw new Error(body?.error || r.statusText);
  return body;
}
// What the page being opened doesn't ask for itself is asked after it has its answers, or has waited 3 s for them, one
// thing after the other (1.4.5). A browser asks a service six things at a time, and opening any page asked a dozen, its
// own among the last: while songs were analysed it waited seconds for its turn.
async function askAfterwards(works) {
  const opened = Date.now();
  while (asking && Date.now() - opened < 3000) await new Promise((done) => setTimeout(done, 50));
  for (const work of works) {
    try { await work(); } catch (e) { console.error(e); }  // one that goes wrong doesn't keep the others from their turn
  }
}
// The numbers of the box `id` are on their way (1.4.5): its sign says `words` beside the turning ring, over what the box
// showed until then, which fades and can't be pressed. "" once they've come; null when they didn't, and what the box has
// isn't theirs: it shows nothing. The styles hold the sign back for a moment, so a quick answer doesn't flash.
function loading(id, words) {
  const box = $(id), sign = box.querySelector(".loading");
  box.classList.toggle("waiting", !!words);
  box.classList.toggle("bare", words === null);
  for (const part of box.children) if (part !== sign) part.inert = !!words;
  if (sign.textContent !== (words || "")) sign.innerHTML = words ? `<span class="spinner" aria-hidden="true"></span><span>${esc(words)}</span>` : "";
}
const NBSP = "\u00a0";  // in a line whose words aren't known yet, so it keeps its height
// An error stays until it's closed (or the same action works next time); the page's refresh never clears it.
function banner(text) { $("banner").hidden = !text; $("banner-text").textContent = text || ""; }
$("banner-close").addEventListener("click", () => banner(null));
// Pictures: what to do when one arrives or can't be had is said on the picture itself (data-in, data-miss) and done
// here, by one listener for the whole page. So no script is written into the page's markup, and the browser is told to
// run none there (0.99, beats/web.py). A picture's load and error don't bubble: they're caught on the way down.
document.addEventListener("load", (e) => {
  if (e.target instanceof HTMLImageElement && "in" in e.target.dataset) e.target.classList.add("in");
}, true);
document.addEventListener("error", (e) => {
  const img = e.target;
  if (!(img instanceof HTMLImageElement)) return;
  if (img.dataset.miss === "remove") img.remove();
  else if (img.dataset.miss === "blank") img.replaceWith(Object.assign(document.createElement("span"), {className: "dv-blank"}));
  else if (img.dataset.miss === "else") mixCoverElse(img);  // a mix's cover: its first song's instead (mixes.js)
}, true);
function offline(text) { $("offline").hidden = !text; $("offline").textContent = text || ""; }

// ---- status ----
let badCount = -1;
async function refreshBad() {
  let rows;
  try { rows = await api("api/bad-blends"); } catch (e) { return; }
  $("tab-blends").textContent = rows.length ? String(rows.length) : "";
  $("bad").innerHTML = (rows.length ? "" : '<li class="sub">None marked: in Siansa Dev, the button over the cover during a DJ blend marks one.</li>') + rows.map((b) => {
    const d = b.details || {};
    const facts = [b.technique, d.bars ? `${d.bars} bars` : "", d.from_bpm && d.to_bpm ? `${d.from_bpm} → ${d.to_bpm} BPM` : "",
      d.from_rhythm != null && d.to_rhythm != null ? `confidence ${Math.round(d.from_rhythm * 100)} % / ${Math.round(d.to_rhythm * 100)} %` : "",
      d.at_ms != null ? `at ${Math.floor(d.at_ms / 60000)}:${String(Math.floor(d.at_ms / 1000) % 60).padStart(2, "0")} of the old song` : ""].filter(Boolean).join(" · ");
    // What the app heard (Siansa Dev, grid check): how far each song's kicks fell from its beat grid; 20 ms is off.
    const off = (ms, which) => ms == null ? "" : `${which} kicks ${ms > 0 ? "+" : ""}${ms} ms${Math.abs(ms) > 20 ? " (off)" : ""}`;
    const grid = [off(d.from_grid_off_ms, "old song"), off(d.to_grid_off_ms, "new song")].filter(Boolean).join(", ");
    const why = d.why ? `<br><span class="sub">${esc(d.why)}</span>` : "";
    const song = (id, title, artist) => title ? `<a href="#" data-open="${esc(id)}">${esc(artist || "")} – ${esc(title)}</a>` : `<span>${esc(id)} (not here)</span>`;
    return `<li><time>${new Date(b.at * 1000).toLocaleString()}</time>${song(b.from_id, b.from_title, b.from_artist)} → ${song(b.to_id, b.to_title, b.to_artist)}<br>${esc(facts)}${grid ? `<br>Off the beat grid? ${esc(grid)}` : ""}${why}<br>`
      + `<button data-again="${b.id}" title="Works the beats out again for both songs. It helps when the first analysis went wrong; a song that's hard to read usually comes out the same.">Analyse both again</button> `
      + `<button data-unbad="${b.id}">Remove</button></li>`;
  }).join("");
}
$("bad-clear").addEventListener("click", async () => {
  if (badCount <= 0 || !confirm(`Take all ${badCount} bad blends away? Download them first if you still want them.`)) return;
  await api("api/bad-blends", {method: "DELETE"});
  badCount = -1; void refreshStatus();
});
$("bad").addEventListener("click", async (e) => {
  const open = e.target.closest("[data-open]");
  if (open) { e.preventDefault(); void openSong(open.dataset.open); return; }
  const again = e.target.closest("[data-again]");
  if (again) {
    try {
      const r = await api(`api/bad-blends/${again.dataset.again}/analyse`, {method: "POST"});
      again.textContent = r.songs.length ? "In the queue" : "Not here";
      again.disabled = true;
      void refreshStatus();
    } catch (err) { banner(err.message); }
    return;
  }
  const un = e.target.closest("[data-unbad]");
  if (un) { await api(`api/bad-blends/${un.dataset.unbad}`, {method: "DELETE"}); badCount = -1; void refreshStatus(); }
});

async function refreshStatus() {
  try {
    status = await api("api/status");
    offline(null);
  } catch (e) {
    // The chosen server was taken away (on another device): back to the default one.
    if (server && /No server/.test(e.message)) { chooseServer(null); return; }
    offline(e.message === SILENT ? SILENT : "The service doesn't answer: " + e.message); return;
  }
  const s = status, c = s.counts, total = c.songs || 0;
  drawServers(s);
  drawReading(s.reading);
  if (s.bad_blends !== badCount) { badCount = s.bad_blends; void refreshBad(); }
  const done = c.done || 0, failed = c.failed || 0, queued = c.queued || 0, skipped = c.skipped || 0;
  const busy = BUSY.reduce((n, k) => n + (c[k] || 0), 0);
  drawStatus(s);
  drawNow(s, total, queued);
  $("pause").textContent = s.paused ? "Carry on" : "Pause";
  drawVocalsAlone(s.vocals);
  const failedCount = (s.counts || {}).failed || 0;
  $("export-failed").hidden = !failedCount;
  $("export-failed").textContent = `Download failed songs (${failedCount})`;
  const read = (s.libraries || {}).read_at;
  if (!$("start").disabled) $("start-note").textContent = read ? `Last looked for new songs ${new Date(read * 1000).toLocaleString()}.` : "";
  $("device-note").hidden = !s.device_note; $("device-note").textContent = s.device_note || "";
  const times = songs.filter((x) => x.result).map((x) => x.result.model_seconds).filter((x) => x);
  const avg = times.length ? times.reduce((a, b) => a + b, 0) / times.length : null;
  $("counts").innerHTML = `<span><b>${total}</b> songs</span><span><b>${done}</b> done</span><span><b>${queued + busy}</b> to go</span><span><b>${failed}</b> failed</span>` + (skipped ? `<span><b>${skipped}</b> without beats, by their library's choice</span>` : "") +
    (avg ? `<span>about <b>${fmt(avg)}</b> s a song in the model</span>` : "") +
    (s.regridding ? `<span>working out again: <b>${s.regridding.done}</b> of ${s.regridding.total}</span>` : "") +
    (s.last_error ? `<span>last error: ${esc(s.last_error)}</span>` : "");
  drawWork(s);
  const event = (e) => `<li class="${esc(e.level)}"><time>${new Date(e.at * 1000).toLocaleTimeString()}</time>${esc(e.message)}</li>`;
  $("events").innerHTML = s.events.map(event).join("") || `<li>Nothing yet.</li>`;
  drawStart(s); drawTiles(s); drawSetup(s);
  const key = JSON.stringify(c) + (s.current ? s.current.id + s.current.step : "");
  // A library is a big list: asked again at most every 15 s while songs are being analysed.
  if (key !== lastCounts && Date.now() - songsAsked > 15000) { lastCounts = key; void refreshSongs(); void refreshLibraries(); }
}

