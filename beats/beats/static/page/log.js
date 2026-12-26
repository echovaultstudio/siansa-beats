// ---- the log ----
let logLines = [], logAfter = 0, logShow = "debug";
const LOG_RANK = {debug: 0, info: 1, warn: 2, error: 3};
function drawLog() {
  const box = $("log"), atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 30;
  // Requests (0.95): the request log's lines alone, at every level.
  const shown = logLines.filter((l) => logShow === "requests" ? l.where === "requests" : LOG_RANK[l.level] >= LOG_RANK[logShow]);
  box.innerHTML = shown.map((l) => `<span class="${esc(l.level)}">${new Date(l.at * 1000).toLocaleTimeString()} ${esc(l.level.toUpperCase().padEnd(5))} ${esc(l.where)}: ${esc(l.message)}</span>`).join("\n") || "Nothing yet.";
  if (atEnd) box.scrollTop = box.scrollHeight;
}
async function refreshLog(force) {
  if (!force && (document.hidden || currentView !== "log")) return;  // the lines since are asked for when it's opened
  let answer;
  try { answer = await api(`api/log?after=${logAfter}&limit=1000`); } catch (e) { return; }
  drawLogLevel(answer.level);
  if (!answer.lines.length) { if (!logAfter) drawLog(); return; }
  if (answer.lines[0].n < logAfter) logLines = [];  // the service restarted: its lines start again
  logLines = logLines.concat(answer.lines).slice(-1500);
  logAfter = logLines[logLines.length - 1].n;
  drawLog();
}
// The analysis log on the Overview (0.82; 0.88.1):
// not there, and not asked for, when nothing is analysed or the analysis has said nothing lately.
async function refreshNowLog() {
  if (document.hidden || currentView !== "overview" || !analysing()) return;
  let answer;
  try { answer = await api("api/log?limit=6&level=info&analysis=1"); } catch (e) { return; }
  const box = $("now-log");
  $("now-log-box").hidden = !analysing() || !(answer.lines || []).length;
  box.innerHTML = (answer.lines || []).map((l) => `<span class="${esc(l.level)}">${new Date(l.at * 1000).toLocaleTimeString()} ${esc(l.message)}</span>`).join("\n");
  box.scrollTop = box.scrollHeight;
}
setInterval(refreshNowLog, 3000); void refreshNowLog();
// Debug details (0.100.1: so debug isn't logged in production by
// accident): switched under Settings › Maintenance, where it isn't ticked in passing; the log only says
// whether they're on.
function drawLogLevel(level) {
  const on = level === "debug";
  if (document.activeElement !== $("log-debug")) $("log-debug").checked = on;
  $("log-debug-note").textContent = on ? "On: the log says every step. Switch it off when you're done." : "Off.";
  $("log-level-note").textContent = on ? "Debug details are on (Settings › Maintenance)" : "Debug details are off: every step is in the log once they're switched on under Settings › Maintenance";
}
$("log-debug").addEventListener("change", async (e) => {
  try {
    const set = await api("api/log/level", {method: "POST", body: JSON.stringify({level: e.target.checked ? "debug" : "info"}),
      headers: {"Content-Type": "application/json"}});
    drawLogLevel(set.level || (e.target.checked ? "debug" : "info"));
  } catch (err) {
    e.target.checked = !e.target.checked;  // not changed: the box says what's so (Gitar's review of #248)
    banner(err.message);
  }
  void refreshStatus(); void refreshLog(true);
});
// Help improve Siansa Beats (1.6.0): off until it's switched on here.
function drawHelpImprove(on) {
  if (document.activeElement !== $("help-improve")) $("help-improve").checked = !!on;
  $("help-improve-note").textContent = on ? "On: sent to errors.siansa.app." : "Off: nothing is sent.";
}
$("help-improve").addEventListener("change", async (e) => {
  try {
    const set = await api("api/improve", {method: "POST", body: JSON.stringify({on: e.target.checked}),
      headers: {"Content-Type": "application/json"}});
    drawHelpImprove(set.on);
  } catch (err) {
    e.target.checked = !e.target.checked;  // not changed: the box says what's so
    banner(err.message);
  }
  void refreshStatus();
});
document.querySelectorAll("[data-log]").forEach((b) => b.addEventListener("click", () => {
  logShow = b.dataset.log;
  document.querySelectorAll("[data-log]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  drawLog();
}));
setInterval(refreshLog, 3000);


// Where a listener's listens are from (two listeners called max): the music servers whose login
// has that very name, else what brought the listens in (a file, Last.fm, the app).
const SOURCE_NAMES = {siansa: "the app", opensubsonic: "another app", lastfm: "Last.fm", listenbrainz: "ListenBrainz", scrobbler: "the ListenBrainz address", koito: "Koito", maloja: "Maloja"};
function listenerFrom(u) {
  const servers = ((status && status.servers) || []).filter((s) => s.user && s.user === u.user).map((s) => s.name || s.kind);
  if (servers.length) return ` (${[...new Set(servers)].join(", ")})`;
  const sources = Object.keys(u.sources || {}).map((k) => SOURCE_NAMES[k] || k);
  return sources.length ? ` (from ${[...new Set(sources)].join(", ")})` : "";
}

