// ---- the libraries ----
async function refreshLibraries() {
  const asked = server;  // another one may be chosen before this one's answer is here: that one's own comes too
  let got;
  try { got = await api("api/libraries"); } catch (e) { if (server !== asked) return; libraries = []; $("libs").innerHTML = `<span class="sub">${esc(serverName())} doesn't answer: ${esc(e.message)}</span>`; return; }
  if (server !== asked) return;
  libraries = got;
  drawLibraries(); drawAgainSongs();
}
const savedIds = () => libraries.filter((l) => l.on).map((l) => l.id);
// What each ticked library gets (0.40): a library of two-hour mixes wants its loudness, not its beats. Each chip is
// a task; a crossed-out one is left out. Kept in skips (library id → the tasks left out) until Start analysis.
const TASKS = [["beats", "Beats", "Tempo, beats and phrases (Beat This!): what the DJ blends need. Slow on very long songs."], ["loudness", "Loudness & key", "LUFS, fades and the key: what the app levels the volume and mixes in key by."], ["sound", "Sound", "Moods, energy and what sounds alike (MusiCNN, CLAP): similar music and the search by words."], ["styles", "Genres", "The 400 Discogs styles by sound: the genre radios."], ["vocals", "Vocals", "Where the vocals are, bar by bar (each song's ends separated): so DJ blends never lay two voices over each other. Slow on a CPU."], ["maps", "Fingerprints", "How each song sounds every few seconds, with its loudness and drums: where DJ mixes join songs. Leave out a library of long DJ mixes."]];
let skips = null;
const savedSkips = () => Object.fromEntries(libraries.filter((l) => l.skip && l.skip.length).map((l) => [l.id, [...l.skip]]));
// The four things a library can get, as chips in line under (or beside) its name; short names so four fit a phone.
const TASK_SHORT = {beats: "Beats", loudness: "Loudness", sound: "Sound", styles: "Genres", vocals: "Vocals", maps: "Fingerprints"};
function taskChips(l, current) {
  return `<div class="gets" role="group" aria-label="What ${esc(l.name)} gets">` + TASKS.map(([id, name, hint]) => {
    const out = (current[l.id] || []).includes(id);
    return `<button type="button" data-task="${id}" data-lib="${esc(l.id)}" aria-pressed="${!out}" aria-label="${esc(name)}" title="${esc(hint)}${out ? " — left out: tap to put it back" : " — tap to leave it out"}">${TASK_SHORT[id] || name}</button>`;
  }).join("") + "</div>";
}
$("libs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-task]");
  if (!b) return;
  skips = skips || savedSkips();
  const set = new Set(skips[b.dataset.lib] || []);
  if (set.has(b.dataset.task)) set.delete(b.dataset.task); else set.add(b.dataset.task);
  if (set.size) skips[b.dataset.lib] = [...set]; else delete skips[b.dataset.lib];
  drawLibraries();
});
// Names and ids in one fixed order, as text, whatever the browser's language: only to see whether two sets are the same.
const asText = (a, b) => { const x = String(a), y = String(b); return x < y ? -1 : x > y ? 1 : 0; };
const skipsChanged = () => skips && JSON.stringify(skips, Object.keys(skips).sort(asText)) !== JSON.stringify(savedSkips(), Object.keys(savedSkips()).sort(asText));
function drawLibraries() {
  const ticked = new Set(picked || savedIds()), current = skips || savedSkips();
  $("libs").innerHTML = libraries.map((l) => {
    const on = ticked.has(l.id);
    return `<div class="lib-row" data-on="${on}"><button type="button" class="name" data-lib="${esc(l.id)}" role="switch" aria-checked="${on}" title="${on ? "On: tap to leave this library out" : "Off: tap to analyse this library"}"><span class="switch" aria-hidden="true"></span><b>${esc(l.name)}</b><span class="n">${l.songs ? `${num(l.done)} of ${num(l.songs)} songs` : on ? "not read yet" : "off"}</span></button>${on ? taskChips(l, current) : ""}</div>`;
  }).join("") || `<span class="sub">${esc(serverName())} has no music libraries.</span>`;
  const changed = (picked && [...ticked].sort(asText).join() !== savedIds().sort(asText).join()) || skipsChanged();
  $("libs-note").textContent = changed ? "Not started yet: press Start analysis" : readNote;
  const left = libraries.filter((l) => !l.on && l.songs);
  $("left-out").hidden = !left.length;
  $("left-out").innerHTML = left.map((l) => `<span class="sub">${esc(l.name)} is left out, but ${l.songs} of its songs are still here.</span><button data-remove="${esc(l.id)}" data-name="${esc(l.name)}" data-songs="${l.songs}">Remove them</button>`).join("");
}
$("libs").addEventListener("click", (e) => {
  const b = e.target.closest("button.name[data-lib]");
  if (!b) return;
  const ticked = new Set(picked || savedIds());
  if (ticked.has(b.dataset.lib)) ticked.delete(b.dataset.lib); else ticked.add(b.dataset.lib);
  picked = [...ticked];
  drawLibraries();
});
// Reading a library runs in the background (0.24.1): the page shows what's being read until it's done, then what came
// of it, instead of waiting minutes on the button with nothing to show.
let wasReading = false, readNote = "", checking = false;
function drawReading(r) {
  $("reading").hidden = !r;
  $("start").disabled = !!r || checking;
  $("start").textContent = r ? "Reading…" : checking ? "Checking…" : "Start analysis";
  $("start-now").disabled = !!r || checking; $("start-now").textContent = r ? "Reading…" : checking ? "Checking…" : "Start analysis";
  if (r) {
    wasReading = true; readNote = "";
    const secs = Math.max(0, Math.round(Date.now() / 1000 - r.started));
    $("reading-what").textContent = r.library ? `Reading ${r.library} on ${r.server_name}` + (r.libraries > 1 ? ` (library ${r.done + 1} of ${r.libraries})` : "") : `Reading ${r.server_name}'s libraries`;
    $("reading-step").textContent = (r.songs == null ? `Asking for its songs… ${secs} s` : `Matching its ${num(r.songs)} songs with those already here, so none is analysed twice… ${secs} s`) +
      (r.why === "first" ? ` · ${r.server_name} is read first, this once: its songs' file paths weren't kept before 0.23, and the new server's songs are found by those.` : "");
    return;
  }
  if (wasReading) {  // just finished: what it found, from the activity, and the libraries' new counts
    wasReading = false;
    const last = ((status || {}).events || []).find((e) => /^Library .+: \d+ songs/.test(e.message));
    readNote = last ? `Done. ${last.message}.` : "Done.";
    $("libs-note").textContent = readNote;
    void refreshLibraries(); lastCounts = ""; songsAsked = 0;
  }
}
// Start analysis (0.40): every check first, shown as a list; when none failed the ticked libraries are read for new
// songs in the background and those are analysed. A failed check says why nothing started.
// On the Overview too (0.82): the same checks beside the button there, each shown waiting while it's made; when all is
// well they fold into one line after a moment, and stay when something failed or wants a look.
const CHECK_NAMES = ["Music server", "Libraries", "Database", "Disk", "Models", "Safety"];
let checksFold = null;
function checkLines(lines) { return lines.map((c) => `<li class="${esc(c.state)}"><div><b>${esc(c.name)}</b>${c.detail ? `<span class="sub">${esc(c.detail)}</span>` : ""}</div></li>`).join(""); }
function drawChecks(r, fresh) {
  const list = $("checks"), has = !!(r && r.checks && r.checks.length);
  list.hidden = !has;
  clearTimeout(checksFold);
  if (!has) { $("now-checks").hidden = $("now-note").hidden = true; return; }
  list.innerHTML = checkLines(r.checks);
  const when = r.at ? ` (${new Date(r.at * 1000).toLocaleString()})` : "";
  $("start-note").textContent = r.ok === false ? `Not started: a check failed${when}.` : r.note || (r.reading ? "" : r.ok ? `Checked in ${r.seconds} s${when}.` : "");
  // The Overview: a report from before is only shown while it says nothing started.
  const look = r.checks.filter((c) => c.state !== "ok").length;
  $("now-checks").hidden = !(fresh || r.ok === false);
  $("now-checks").innerHTML = checkLines(r.checks);
  const said = r.ok === false ? "Not started: a check failed. Put it right, then Start analysis again."
    : !fresh ? "" : (look ? `Checked in ${r.seconds} s: ${look} to look at.` : `${r.checks.length} checks in ${r.seconds} s: all well.`) + " " + (r.note || (r.reading ? "Reading your libraries for new songs…" : "Nothing new to read."));
  $("now-note").hidden = !said; $("now-note").textContent = said;
  if (fresh && r.ok !== false && !look) checksFold = setTimeout(() => { $("now-checks").hidden = true; }, 12000);
}
function drawChecking() {
  clearTimeout(checksFold);
  const waiting = checkLines(CHECK_NAMES.map((name) => ({name, state: "wait", detail: ""})));
  for (const id of ["checks", "now-checks"]) { $(id).hidden = false; $(id).innerHTML = waiting; }
  $("now-note").hidden = true;  // the card's own line says it's checking
  $("start-note").textContent = "Checking the server, the libraries, the database, the disk and the models…";
}
async function showLastChecks() {
  try { drawChecks(await api("api/analysis/checks")); } catch (e) { /* an older Siansa Beats: no report */ }
}
async function startAnalysis(fromOverview) {
  if (checking) return;
  if (fromOverview && !libraries.length) await refreshLibraries();
  const ids = picked || savedIds();
  if (!ids.length) {
    if (fromOverview) {  // nothing to analyse yet: the libraries are chosen first
      $("now-note").hidden = false; $("now-note").innerHTML = 'No library is switched on yet. <a href="#libraries">Choose your libraries</a>, then Start analysis.';
      return;
    }
    if (!confirm("No library is ticked: stop analysing? Songs already done stay.")) return;
  }
  checking = true;
  drawReading((status || {}).reading); drawChecking();
  if (status) drawNow(status, (status.counts || {}).songs || 0, (status.counts || {}).queued || 0);
  try {
    const r = await api("api/analysis/start", {method: "POST", body: JSON.stringify({ids, skips: skips || savedSkips()})});
    banner(null);
    checking = false;
    drawChecks(r, true);
    if (r.ok) { picked = null; skips = null; }
    if (r.ok && !r.reading) $("libs-note").textContent = r.note || "";
  } catch (err) {
    banner(err.message);
    for (const id of ["checks", "now-checks", "now-note"]) $(id).hidden = true;
    $("start-note").textContent = "";
  } finally {
    checking = false;
    drawReading((status || {}).reading);
    await refreshStatus(); void statusLoop(); void refreshNowLog(); void refreshLibraries();
  }
}
$("start").addEventListener("click", () => startAnalysis(false));
$("start-now").addEventListener("click", () => startAnalysis(true));
$("left-out").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-remove]");
  if (!b || !confirm(`Remove the ${b.dataset.songs} songs of ${b.dataset.name} from Siansa Beats, with their beats and marks (a song another server has too stays)? Nothing changes on the server.`)) return;
  b.disabled = true;
  try { await api(`api/libraries/${encodeURIComponent(b.dataset.remove)}/songs`, {method: "DELETE"}); banner(null); }
  catch (err) { banner(err.message); }
  finally { await refreshLibraries(); lastCounts = ""; songsAsked = 0; void refreshStatus(); }
});

