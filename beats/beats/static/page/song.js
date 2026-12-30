// ---- one song ----
async function openSong(id, newSong, fromHistory) {
  if (newSong && !fromHistory) history.pushState({song: id}, "", "#song=" + encodeURIComponent(id));
  if (typeof showView === "function" && currentView !== "songs") showView("songs", true);
  selected = id;
  drawRows();
  const before = detail && detail.id;
  try { detail = await api("api/songs/" + encodeURIComponent(id)); } catch (e) { banner(e.message); return; }
  $("detail").hidden = false;
  $("d-title").textContent = detail.title;
  if (before !== detail.id) $("d-again-note").textContent = "";
  $("d-sub").textContent = `${detail.artist} · ${detail.album} · ${fmt(detail.duration / 60)} min${detail.suffix ? " · " + detail.suffix : ""}`;
  $("click-source").disabled = !detail.grid;
  if (!detail.grid) $("click-source").value = "model"; else if (newSong) $("click-source").value = "grid";
  if (newSong) {
    const player = $("player");
    player.src = "api/audio/" + encodeURIComponent(id);
    resetClicks();
    headerHeight(); $("detail").scrollIntoView({behavior: "smooth", block: "start"});
  }
  const r = detail.result || {};
  $("d-notes").innerHTML = (detail.verdict || []).map(([level, text]) => `<span class="note ${level}">${esc(text)}</span>`).join("")
    + (detail.error ? `<span class="note warn">${esc(detail.error)}</span>` : "");
  const facts = [
    ["Beat This! tempo", r.bpm ? fmt(r.bpm, 2) + " BPM" + (r.main_share != null ? ` (${pct(r.main_share)} of the song)` : "") : "–"],
    ["One line through every beat", r.bpm_fit ? fmt(r.bpm_fit, 2) + " BPM" : "–"],
    ["Intro (first 30 s)", fmt(r.intro_bpm, 2)], ["Outro (last 30 s)", fmt(r.outro_bpm, 2)],
    ["BPM tag", detail.tag_bpm ? fmt(detail.tag_bpm, 0) : "–"],
    ["Steady grid", detail.grid ? `${fmt(detail.grid.bpm, 2)} BPM · ${pct(detail.grid.on_grid)} of the model's beats on it · bars from ${pct(detail.grid.bar_share)} of its downbeats` : "None: the song isn't at one tempo, so the clicks follow the model's beats"],
    ["Bars", !detail.grid ? "–" : {both: "The model's downbeats and the music's changes agree", model: "From the model's downbeats (no clear changes to check them by)", changes: "Moved to where the music changes: the model's downbeats were off"}[detail.grid.downbeat_source] || "From the model's downbeats"],
    ["Phrases", !detail.grid ? "–" : phraseText(detail.grid)],
    ["Track from a mixed CD", !detail.grid || detail.grid.from_mix == null ? "–" : detail.grid.from_mix ? "Yes: full volume at both ends, so no bar 1 to count phrases from" : "No"],
    ["Beats a bar", r.beats_per_bar ? `${r.beats_per_bar} (${pct(r.bar_share)} of bars)` : "–"], ["First downbeat", r.first_downbeat_ms != null ? fmt(r.first_downbeat_ms / 1000, 2) + " s" : "–"],
    ["Steady", pct(r.steady)], ["On a straight grid", `${pct(r.grid_share)} (worst ${fmt(r.grid_ms, 0)} ms)`],
    ["Beats / downbeats", r.beat_count != null ? `${r.beat_count} / ${r.downbeat_count}` : "–"],
    ["Time", r.model_seconds ? `model ${fmt(r.model_seconds)} s · decode ${fmt(r.decode_seconds)} s · download ${fmt(r.download_seconds)} s` : "–"],
  ];
  // Essentia's trained traits (0.51): what the models said, to check on songs you know.
  const tr = detail.traits;
  const sure = (x) => x >= 0.5 ? `Yes (${pct(x)})` : `No (${pct(1 - x)})`;
  const MIREX = {mirex_passionate: "Passionate, rousing", mirex_cheerful: "Cheerful, fun", mirex_bittersweet: "Wistful, bittersweet",
    mirex_humorous: "Quirky, playful", mirex_intense: "Intense, fiery"};
  const topMirex = !tr ? null : Object.keys(MIREX).sort((a, b) => tr[b] - tr[a])[0];
  // 0.52: a third item is the way to every song the same (the lists of Voice and mood).
  const heldMoods = !tr ? [] : ["happy", "sad", "relaxed", "party", "aggressive"].filter((m) => tr[m] >= 0.5);
  const voiceFacts = !tr ? [] : [
    ["Voice", tr.voice >= 0.5 ? `Sung (${pct(tr.voice)} sure)` : `Instrumental (${pct(1 - tr.voice)} sure)`, tr.voice >= 0.5 ? null : [["instrumental", "All instrumental"]]],
    ["Whose voice", tr.voice < 0.5 ? "–" : tr.female >= 0.5 ? `A woman's (${pct(tr.female)} sure)` : `A man's (${pct(1 - tr.female)} sure)`,
      tr.voice < 0.5 ? null : tr.female >= 0.5 ? [["female", "All sung by a woman"]] : [["male", "All sung by a man"]]],
    ["Moods", heldMoods.map((m) => `${m} ${pct(tr[m])}`).join(", ") || "none strongly", heldMoods.map((m) => [m, `${LINE_NAMES[m]} songs`])],
    ["Mood group (MIREX)", `${MIREX[topMirex]} (${pct(tr[topMirex])})`],
    ["Danceable", sure(tr.danceable)], ["Electronic", sure(tr.electronic)], ["Acoustic", sure(tr.acoustic)],
    ["How positive (valence)", detail.valence != null ? `${fmt(detail.valence, 1)} of 9` : "–"],
  ];
  const genreFacts = [
    ["Its genres", heardGenres(detail.genres).map((g) => `${styleOf(g.label)} ${g.weight.toFixed(2)}`).join(", ") || "–"],
    ["All its sound said", byGenreSource(detail.genres, "sound").map((g) => `${styleOf(g.label)} ${g.weight.toFixed(2)}`).join(", ") || "–"],
    ["Its tags", byGenreSource(detail.genres, "tag").map((g) => g.label).join(", ") || "–"],
  ];
  const factCards = (list) => list.map(([k, v, to]) => `<div class="fact"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div>${
    to && to.length ? `<div class="to">${to.map(([line, text]) => `<a href="#voice=${line}">${esc(text)} ›</a>`).join("")}</div>` : ""}</div>`).join("");
  $("d-facts").innerHTML = factCards(facts.concat(voiceFacts));
  $("d-sound").innerHTML = factCards(soundFacts(detail.measure));
  $("d-genres").innerHTML = factCards(genreFacts);
  $("d-servers").innerHTML = factCards((detail.servers || []).map((x) => [x.name, x.item_id]));
  drawCurve(); drawMarks();
}
function closeSong() { $("detail").hidden = true; selected = null; detail = null; $("player").pause(); drawRows(); }
// Back (the browser's, a phone's or the ✕) closes the song; the logo goes back to all the songs.
$("d-close").addEventListener("click", () => { if (history.state && history.state.song) history.back(); else closeSong(); });
window.addEventListener("popstate", (e) => {
  const id = e.state && e.state.song;
  if (id) void openSong(id, true, true); else { if (detail) closeSong(); route(); }
});

$("d-again").addEventListener("click", async () => {
  if (!detail) return;
  const what = $("d-part").value, id = detail.id;
  $("d-again").disabled = true;
  $("d-again-note").textContent = "";
  try {
    const got = await api(`api/songs/${encodeURIComponent(id)}/analyse`, {method: "POST", body: JSON.stringify(what ? {what} : {})});
    banner(null);
    // Another song may have been opened meanwhile: this isn't said of that one.
    if (detail && detail.id === id) $("d-again-note").textContent = got.queued ? "Will be done again" : "Nothing to do again";
  } catch (e) { banner(e.message); }
  $("d-again").disabled = false;
  void refreshStatus();
});
$("d-remove").addEventListener("click", async () => {
  if (!detail) return;
  await api("api/songs/" + encodeURIComponent(detail.id), {method: "DELETE"});
  closeSong(); if (history.state && history.state.song) history.replaceState(null, "", "#songs"); void refreshStatus();
});

// ---- drawing ----
// The chart's height in CSS pixels comes from its height attribute, read once: the drawing buffer is that times the
// screen's pixel ratio, and reading it back each frame made the charts grow on phones (ratio 2.6) until they went
// white. The buffer is only reset when the size changes, as resetting it clears and reallocates it.
// The sticky header wraps to two or three lines on a phone: a song scrolled into view lands just below it.
function headerHeight() { document.documentElement.style.setProperty("--header-h", document.querySelector("header").offsetHeight + "px"); }
headerHeight();
window.addEventListener("resize", headerHeight);
function sizeCanvas(canvas) {
  if (!canvas.dataset.h) canvas.dataset.h = canvas.getAttribute("height");
  const ratio = window.devicePixelRatio || 1, w = canvas.clientWidth, h = Number(canvas.dataset.h);
  const W = Math.round(w * ratio), H = Math.round(h * ratio);
  if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; canvas.style.height = h + "px"; }
  const g = canvas.getContext("2d"); g.setTransform(ratio, 0, 0, ratio, 0, 0);
  return [g, w, h];
}
function drawBeatView() {
  const canvas = $("beatview"); if ($("detail").hidden) return;
  const [g, w, h] = sizeCanvas(canvas), now = $("player").currentTime || 0, span = 8;
  const t0 = now - span / 2, x = (t) => (t - t0) / span * w;
  g.clearRect(0, 0, w, h);
  if (!detail) return;
  const [beats, downs, other, phrases] = shownBeats();
  g.fillStyle = css("--mark");  // the marks made by ear, under the beats
  for (const m of detail.marks || []) if (m.seconds >= t0 && m.seconds <= t0 + span) { g.fillRect(x(m.seconds) - 3, 0, 6, h); }
  g.font = "11px " + css("--mono");
  for (const s of sectionsFound()) {  // the breakdowns and drops Beats found, with their name along the top
    const t = s.ms / 1000; if (t < t0 || t > t0 + span) continue;
    g.fillStyle = css(s.kind === "drop" ? "--drop" : "--cut"); g.fillRect(x(t) - 2, 18, 4, h - 28); g.fillText(s.kind, x(t) + 5, 30);
  }
  g.fillStyle = css("--faint");  // the other set, small along the bottom, to see where they part
  for (const b of other) if (b >= t0 && b <= t0 + span) g.fillRect(x(b) - 1, h - 8, 2, 6);
  for (const b of beats) {
    if (b < t0 || b > t0 + span) continue;
    const isDown = near(downs, b), isPhrase = isDown && near(phrases, b);
    g.fillStyle = isPhrase ? css("--ok") : isDown ? css("--amber") : css("--frost");
    const bh = isDown ? h - 28 : (h - 28) * 0.55;
    g.fillRect(x(b) - (isPhrase ? 2.5 : 1.5), h - 10 - bh, isPhrase ? 5 : 3, bh);
    if (isDown) {
      const barNo = downs.findIndex((d) => Math.abs(d - b) < 0.03) + 1;
      g.fillText(isPhrase ? `${barNo} · phrase ${phrases.findIndex((d) => Math.abs(d - b) < 0.03) + 1}` : String(barNo), x(b) + 4, 14);
    }
  }
  g.fillStyle = css("--text"); g.fillRect(w / 2 - 1, 0, 2, h);
  g.fillStyle = css("--faint"); g.fillText(fmt(now, 2) + " s", w / 2 + 6, h - 2);
}
function drawCurve() {
  const canvas = $("curve"); if (!detail) return;
  const [g, w, h] = sizeCanvas(canvas), r = detail.result || {};
  const dur = detail.duration || (detail.beats || []).slice(-1)[0] || 1, pts = detail.tempo_curve || [];
  g.clearRect(0, 0, w, h);
  const values = pts.map((q) => q[1]).concat([detail.tag_bpm, r.bpm].filter((v) => v));
  if (!values.length) { g.fillStyle = css("--faint"); g.fillText("Not analysed yet", 12, 20); return; }
  let lo = Math.min(...values), hi = Math.max(...values);
  lo = Math.floor((lo - 5) / 10) * 10; hi = Math.ceil((hi + 5) / 10) * 10;
  const x = (t) => 40 + (t / dur) * (w - 50), y = (v) => 10 + (1 - (v - lo) / (hi - lo)) * (h - 30);
  g.fillStyle = css("--line"); const end = detail.end_seconds || 30;
  g.fillRect(x(0), 10, x(end) - x(0), h - 30); g.fillRect(x(Math.max(0, dur - end)), 10, x(dur) - x(Math.max(0, dur - end)), h - 30);
  g.strokeStyle = css("--line"); g.fillStyle = css("--faint"); g.font = "11px " + css("--mono"); g.lineWidth = 1;
  for (let v = lo; v <= hi; v += (hi - lo > 80 ? 20 : 10)) { g.beginPath(); g.moveTo(40, y(v)); g.lineTo(w - 10, y(v)); g.stroke(); g.fillText(String(v), 6, y(v) + 4); }
  const line = (v, color, from = 0, to = dur, dash = []) => { if (!v) return; g.strokeStyle = color; g.setLineDash(dash); g.lineWidth = 2; g.beginPath(); g.moveTo(x(from), y(v)); g.lineTo(x(to), y(v)); g.stroke(); g.setLineDash([]); };
  line(detail.tag_bpm, css("--ok"), 0, dur, [6, 4]);
  g.fillStyle = css("--ok");  // the phrase starts, as ticks along the top
  for (const t of (detail.grid && detail.grid.phrases) || []) g.fillRect(x(t) - 1, 10, 2, 8);
  g.fillStyle = css("--mark");  // the marks made by ear, along the bottom
  for (const m of detail.marks || []) g.fillRect(x(m.seconds) - 2, h - 28, 4, 10);
  for (const s of sectionsFound()) { g.fillStyle = css(s.kind === "drop" ? "--drop" : "--cut"); g.fillRect(x(s.ms / 1000) - 2, h - 40, 4, 10); }
  if (pts.length) { g.strokeStyle = css("--amber"); g.lineWidth = 2; g.beginPath(); pts.forEach(([t, v], i) => i ? g.lineTo(x(t), y(v)) : g.moveTo(x(t), y(v))); g.stroke(); }
  const now = $("player").currentTime || 0; g.fillStyle = css("--text"); g.fillRect(x(now) - 1, 10, 2, h - 30);
  g.fillStyle = css("--faint"); g.fillText("0", 40, h - 4); g.fillText(fmt(dur / 60) + " min", w - 60, h - 4);
}
$("beatview").addEventListener("click", (e) => {
  const rect = e.target.getBoundingClientRect(), player = $("player");
  player.currentTime = Math.max(0, (player.currentTime || 0) + ((e.clientX - rect.left) / rect.width - 0.5) * 8);
});
$("curve").addEventListener("click", (e) => {
  if (!detail) return; const rect = e.target.getBoundingClientRect(), dur = detail.duration || 1;
  $("player").currentTime = Math.max(0, ((e.clientX - rect.left - 40) / (rect.width - 50)) * dur);
});
window.addEventListener("resize", () => { drawBeatView(); drawCurve(); });

// The beats shown and clicked: the steady grid when the song has one and it's picked, else the model's own.
function shownBeats() {
  const grid = detail && detail.grid, model = [detail?.beats || [], detail?.downbeats || []];
  if (grid && $("click-source").value === "grid") return [grid.beats, grid.downbeats, model[0], grid.phrases || []];
  return [...model, grid ? grid.beats : [], []];
}
const near = (list, t) => list.some((d) => Math.abs(d - t) < 0.03);
$("click-source").addEventListener("change", () => { resetClicks(); drawBeatView(); drawMarks(); });

// Where the phrases come from (phrase_source): every 8 bars from bar 1 (how dance tracks are made), moved by the
// sound when it's sure, or for a track from a mixed CD the sound alone.
function phraseText(g) {
  const every = g.phrases && g.phrases.length ? `every ${g.phrase_bars} bars from ${fmt(g.phrases[0], 2)} s` : "";
  const heard = g.phrase_big != null ? ` (${g.phrase_big_on || 0} of ${g.phrase_big} big changes on them)` : "";
  return {
    "bar 1": `Every ${g.phrase_bars} bars from bar 1, as dance tracks are made`,
    "sound": `From the sound: ${every}${heard}`,
    "mix: sound": `From the sound (a mix track): ${every}${heard}`,
    "mix: none": "None: a mix track, and the sound isn't sure where they start",
  }[g.phrase_source] || (every ? `${every[0].toUpperCase()}${every.slice(1)}` : "–");
}

// ---- section marks: where a section is heard to start, to check the phrases against ----
// Each mark is kept where it was tapped; it's shown at the bar it's nearest the start of (a tap comes a little late).
function markBar(t) {
  const [, downs, , phrases] = shownBeats();
  if (!downs.length) return null;
  let i = 0;
  for (let k = 0; k < downs.length; k++) if (Math.abs(downs[k] - t) < Math.abs(downs[i] - t)) i = k;
  const earlier = phrases.filter((p) => p <= downs[i] + 0.03);
  const last = earlier.length ? downs.findIndex((d) => Math.abs(d - earlier[earlier.length - 1]) < 0.03) : -1;
  return {bar: i + 1, phraseBar: last >= 0 ? i - last : null, hasPhrases: phrases.length > 0};
}
const clock = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, "0")}`;
function drawMarks() {
  const list = (detail && detail.marks) || [];
  $("d-marks").innerHTML = list.length ? list.map((m) => {
    const at = markBar(m.seconds);
    const where = !at ? "" : !at.hasPhrases ? ` · bar ${at.bar}` : at.phraseBar === 0 ? ` · bar ${at.bar} · on a phrase start ✓` :
      ` · bar ${at.bar} · ${at.phraseBar === null ? "before the first phrase" : at.phraseBar + " bars after a phrase start"}`;
    return `<span class="chip"><button data-jump="${m.seconds}" title="Play from just before it">${clock(m.seconds)}${where}</button>` +
      `<button data-unmark="${m.id}" aria-label="Take this mark away">✕</button></span>`;
  }).join("") : `<span class="hint">Tap <b>Section starts here</b> (or press M) on every drop, breakdown and big change you hear.</span>`;
  drawSections();
}
// ---- the breakdowns and drops Beats found (0.49.0), against the marks made by ear ----
function sectionsFound() { return (detail && detail.sections && detail.sections.found) || []; }
// A breakdown or drop and a mark agree within a bar of each other (a tap comes a little late, and may be a bar off).
function sectionsAgree(found, marks, barS) {
  const near = (a, list) => list.some((b) => Math.abs(a - b) <= barS);
  const at = found.map((s) => s.ms / 1000), tapped = marks.map((m) => m.seconds);
  return {agree: at.filter((t) => near(t, tapped)).length, missed: tapped.filter((t) => !near(t, at)).length};
}
function drawSections() {
  const box = $("d-sections");
  if (!detail || !detail.sections) { box.innerHTML = detail ? '<span class="hint">Breakdowns and drops: none worked out for this song (no beat grid or sound levels yet).</span>' : ""; return; }
  const found = sectionsFound(), marks = detail.marks || [];
  const chips = found.map((s) => {
    const sure = s.db == null ? "" : ` · bass ${s.kind === "drop" ? "+" : "−"}${fmt(s.db, 0)} dB${s.db >= 10 ? " · clear" : " · faint"}`;
    return `<span class="chip ${s.kind}"><button data-jump="${s.ms / 1000}" title="Play from just before it">${s.kind === "drop" ? "Drop" : "Breakdown"} ${clock(s.ms / 1000)}${sure}</button></span>`;
  }).join("");
  const bpm = detail.grid && detail.grid.bpm, barS = bpm ? 4 * 60 / bpm : 2;
  let line;
  if (!found.length) line = "Beats found no breakdown or drop in this song.";
  else if (!marks.length) line = "Tap <b>Section starts here</b> on the breakdowns and drops you hear, to see whether Beats agrees.";
  else {
    const r = sectionsAgree(found, marks, barS);
    line = `Your marks agree with ${r.agree} of the ${found.length} Beats found, within a bar.` + (r.missed ? ` ${r.missed === 1 ? "1 of your marks has" : r.missed + " of your marks have"} nothing of Beats' near it (a breakdown or drop it missed, or another kind of change).` : "");
  }
  const sent = detail.sections.sent ? "" : " Not sent to the app yet: worked out now from the song.";
  box.innerHTML = `<span class="hint">Found by Beats, where the bass drops out (breakdown) or comes back (drop):</span>${chips}<span class="hint">${line}${sent}</span>`;
}
$("d-sections").addEventListener("click", (e) => {
  const jump = e.target.closest("[data-jump]");
  if (jump) { const p = $("player"); p.currentTime = Math.max(0, Number(jump.dataset.jump) - 4); p.play(); }
});
async function addMark() {
  if (!detail || !selected) return;
  const at = Math.max(0, ($("player").currentTime || 0) - 0.15);  // a tap comes about 150 ms after the sound
  try { detail.marks = (await api(`api/songs/${encodeURIComponent(selected)}/marks`, {method: "POST", body: JSON.stringify({seconds: at})})).marks; }
  catch (e) { banner("Couldn't save the mark: " + e.message); return; }
  drawMarks(); drawCurve(); drawBeatView();
}
$("mark").addEventListener("click", addMark);
document.addEventListener("keydown", (e) => {
  if ((e.key === "m" || e.key === "M") && !$("detail").hidden && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) { e.preventDefault(); void addMark(); }
});
$("d-marks").addEventListener("click", async (e) => {
  const jump = e.target.closest("[data-jump]"), unmark = e.target.closest("[data-unmark]");
  if (jump) { const p = $("player"); p.currentTime = Math.max(0, Number(jump.dataset.jump) - 4); p.play(); }
  if (unmark) {
    try { detail.marks = (await api(`api/songs/${encodeURIComponent(selected)}/marks/${unmark.dataset.unmark}`, {method: "DELETE"})).marks; }
    catch (err) { banner("Couldn't take the mark away: " + err.message); return; }
    drawMarks(); drawCurve(); drawBeatView();
  }
});

// ---- clicks on the beats, timed by the audio clock ----
let audioCtx = null, clickGain = null, scheduled = new Set(), lastPos = 0;
function ensureAudio() {
  if (audioCtx) return;
  audioCtx = new AudioContext();
  const source = audioCtx.createMediaElementSource($("player"));
  source.connect(audioCtx.destination);
  clickGain = audioCtx.createGain(); clickGain.gain.value = Number($("click-volume").value); clickGain.connect(audioCtx.destination);
}
function resetClicks() { scheduled = new Set(); }
function click(at, down, phrase) {
  const osc = audioCtx.createOscillator(), env = audioCtx.createGain();
  osc.frequency.value = phrase ? 2640 : down ? 1760 : 1100;
  env.gain.setValueAtTime(0.0001, at); env.gain.exponentialRampToValueAtTime(1, at + 0.002); env.gain.exponentialRampToValueAtTime(0.0001, at + 0.05);
  osc.connect(env); env.connect(clickGain); osc.start(at); osc.stop(at + 0.06);
}
function scheduleClicks() {
  const player = $("player");
  if (!audioCtx || !detail || player.paused || !$("clicks").checked) return;
  const pos = player.currentTime;
  if (Math.abs(pos - lastPos) > 0.5) resetClicks();
  lastPos = pos;
  const offset = audioCtx.currentTime - pos, [beats, downs, , phrases] = shownBeats();
  beats.forEach((b, i) => {
    if (b >= pos + 0.02 && b < pos + 0.35 && !scheduled.has(i)) {
      scheduled.add(i);
      click(b + offset, near(downs, b), near(phrases, b));
    }
  });
}
$("player").addEventListener("play", () => { ensureAudio(); audioCtx.resume(); resetClicks(); });
$("player").addEventListener("seeked", resetClicks);
$("click-volume").addEventListener("input", (e) => { if (clickGain) clickGain.gain.value = Number(e.target.value); });
setInterval(scheduleClicks, 60);
(function frame() { drawBeatView(); if (detail && !$("player").paused) drawCurve(); requestAnimationFrame(frame); })();

