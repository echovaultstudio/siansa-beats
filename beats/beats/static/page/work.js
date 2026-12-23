// ---- what's being worked on (0.40.1): a bar for each kind of work, on the Overview since 0.83, so nothing runs unseen ----
// The rate of each job is taken from the last few minutes of its count, for a rough time left.
const rates = {};
function timeLeft(key, done, left) {
  const now = Date.now() / 1000;
  const r = rates[key] = rates[key] || {samples: []};
  r.samples.push([now, done]);
  while (r.samples.length > 2 && now - r.samples[0][0] > 300) r.samples.shift();
  const [t0, d0] = r.samples[0];
  const perSec = now - t0 > 20 ? (done - d0) / (now - t0) : 0;
  if (perSec <= 0 || !left) return "";
  const secs = left / perSec;
  return secs < 90 ? "about a minute left" : secs < 5400 ? `about ${Math.round(secs / 60)} min left` : secs < 172800 ? `about ${(secs / 3600).toFixed(secs < 36000 ? 1 : 0)} h left` : `about ${Math.round(secs / 86400)} days left`;
}
function job(key, title, done, total, what, failed = 0, busy = 0) {
  const w = (n) => total ? `${Math.max(0, Math.min(100, 100 * n / total))}%` : "0";
  const left = Math.max(0, total - done - failed);
  const eta = timeLeft(key, done, left);
  const complete = total > 0 && left === 0 && !busy;
  return `<div class="job"><div class="head"><b>${esc(title)}</b><span class="n">${complete ? `<span class="ok">✓</span> ` : ""}${num(done)} of ${num(total)}${failed ? ` · ${num(failed)} failed` : ""}${eta ? ` · ${eta}` : ""}</span></div>
    <div class="meter" aria-hidden="true"><span class="done" style="width:${w(done)}"></span><span class="failed" style="width:${w(failed)}"></span><span class="busy" style="width:${w(busy)}"></span></div>
    ${what ? `<div class="what"><span class="spinner" aria-hidden="true"></span>${what}</div>` : ""}</div>`;
}
function drawWork(s) {
  const jobs = [];
  const c = s.counts || {}, st = s.styles || {}, l = s.loudness || {}, so = s.sound || {};
  const who = (x) => x ? `${esc(x.artist || "")} – ${esc(x.title || "")}` : "";
  if (s.reading) jobs.push(`<div class="job"><div class="head"><b>Reading the libraries</b></div><div class="what"><span class="spinner" aria-hidden="true"></span>${esc(s.reading.library || s.reading.server_name || "")}${s.reading.songs != null ? `: matching ${num(s.reading.songs)} songs` : ": asking for its songs"}…</div></div>`);
  const toGo = (c.queued || 0) + BUSY.reduce((n, k) => n + (c[k] || 0), 0);
  jobs.push(job("beats", "Beats", c.done || 0, (c.songs || 0) - (c.skipped || 0), s.current ? `${who(s.current)} · ${esc(s.current.step)}` : "", c.failed || 0, toGo));
  if (st.switch) {
    if (st.switch.phase === "marking") jobs.push(`<div class="job"><div class="head"><b>Genres by sound</b><span class="n">${st.switch.for_seconds} s</span></div><div class="what"><span class="spinner" aria-hidden="true"></span>Switching to ${esc(st.switch.model_name)}: marking ${num(st.switch.songs)} songs to be heard again…</div></div>`);
    else jobs.push(job("styles", `Genres by sound · hearing every song again with ${st.switch.model_name}`, st.done || 0, st.switch.doubted || st.total || 0, st.current ? who(st.current) : "waiting for the queue to be empty", st.failed || 0));
  } else if (st.available) {
    jobs.push(job("styles", "Genres by sound", st.done || 0, st.total || 0, st.current ? who(st.current) : "", st.failed || 0));
  }
  // Every thing that's measured has its bar, also when it's done, so the page says what's complete.
  // Loudness and key known (0.78.2): a song whose ends
  // are still due has its loudness and key all the same, so the ends have their own bar.
  const lTotal = l.total ?? ((l.measured || 0) + (l.waiting || 0) + (l.failed || 0)), lWhole = l.whole ?? l.measured ?? 0;
  jobs.push(job("loudness", "Loudness & key", lWhole, lTotal, l.measuring && lWhole < lTotal ? who(l.measuring) : "", l.failed || 0));
  if (l.whole != null && l.whole > (l.measured || 0)) jobs.push(job("ends", "Song ends", l.measured || 0, lTotal, l.measuring ? who(l.measuring) : "", l.failed || 0));
  if (so.hears !== false) jobs.push(job("sound", "Sound", so.heard ?? so.sound ?? 0, so.wanted ?? so.songs ?? 0, so.hearing ? who(so.hearing) : "", (so.sources || {}).failed || 0));
  // Where the vocals are (0.60): the songs done (separated, or instrumental by the voice model) of those with beats.
  const v = s.vocals;
  if (v && v.available) jobs.push(job("vocals", "Vocals", (v.separated || 0) + (v.none || 0), (v.separated || 0) + (v.none || 0) + (v.waiting || 0) + (v.failed || 0),
    v.working ? who(v.working) : "", v.failed || 0));
  // Each end's neural fingerprint (0.78): its own bar.
  const fp = s.fingerprints;
  if (fp && fp.available) jobs.push(job("fingerprints", "Fingerprints", fp.done || 0, fp.total || 0, fp.working ? who(fp.working) : "", fp.failed || 0));
  if (s.regridding) jobs.push(job("regrid", "Working out beats again", s.regridding.done, s.regridding.total, ""));
  if (st.switch && $("style-note").textContent.indexOf("…") < 0) $("style-note").innerHTML = st.switch.phase === "marking" ? `Switching to ${esc(st.switch.model_name)}: marking ${num(st.switch.songs)} songs to be heard again (${st.switch.for_seconds} s)…` : `${esc(st.switch.model_name)}: ${num(st.done || 0)} of ${num(st.switch.doubted || 0)} songs heard again so far. <a href="#overview">Progress is on the Overview.</a>`;
  $("work").innerHTML = jobs.join("") + (!toGo && !s.current && !st.current && !l.measuring && !so.hearing && !s.reading && !(v && v.working) && !(fp && fp.working) ? `<div class="sub">Nothing is running now. Start analysis looks for new songs; what's new is analysed as it comes.</div>` : "");
}

// ---- controls ----
$("pause").addEventListener("click", async () => { await api(status?.paused ? "api/resume" : "api/pause", {method: "POST"}); void refreshStatus(); });
$("all-again").addEventListener("click", async () => {
  if (confirm("Analyse every song again, all of it? For a big library that can take days. What's known now stays in use until each song is done.")) {
    await api("api/analyse-all", {method: "POST"}); void refreshStatus();
  }
});
// The status is asked every 2 s while songs are being analysed, every 6 s when nothing is, and not at all while the
// page is in a tab nobody's looking at (0.23.0: it asked every 2 s whatever happened, with the log and the genres).
// Every 15 s while the page shown has none of its numbers (1.4.5): they're counted over the whole library, and that
// slowed the Portal's and Listening's own answers down.
const UNCOUNTED = ["portal", "portalmix", "machine", "listening", "artist", "mixes", "mix", "mixsettings"];
let statusTimer = null, statusTurn = 0;
// Whether something is analysed now: for 15 s after the last sign of it, so the log doesn't come and go between songs.
let analysedAt = 0;
const analysing = () => Date.now() - analysedAt < 15000;
const working = () => { const c = (status || {}).counts || {}; return !!(status && (status.current || status.next || status.regridding || status.reading || c.queued || BUSY.some((k) => c[k]))); };
async function statusLoop() {
  clearTimeout(statusTimer);
  const turn = ++statusTurn;
  if (!document.hidden) await refreshStatus();
  if (turn !== statusTurn) return;  // asked for again meanwhile: that one goes on, not both
  statusTimer = setTimeout(statusLoop, UNCOUNTED.includes(currentView) ? 15000 : working() ? 2000 : 6000);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) { void statusLoop(); if (currentView === "log") void refreshLog(); } });

