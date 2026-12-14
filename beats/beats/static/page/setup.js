// ---- setup ----
function drawSetup(s) {
  const yes = (v, on, off) => `<span class="${v ? "yes" : "no"}">${v ? on : off}</span>`, cn = s.connections || {};
  $("setup-connections").innerHTML = [
    ["Page password", yes(cn.password, "set", "none: anyone on your network can open this page")],
    ["One key for every app", yes(cn.api_key, "set (from before 0.97: listed under Devices with access)", "none")],
    ["Kept secrets", `encrypted with a key ${cn.secret_key === "container" ? "from the container (BEATS_SECRET_KEY)" : "in the data folder (secret.key)"}`],
  ].map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
  $("pw-set").textContent = cn.password ? "Change password" : "Set password";
  $("pw-remove").hidden = !cn.password;
  $("key-new").disabled = !cn.password; $("key-new").title = cn.password ? "" : "Set the page's password first: without one the page is open and the app needs no key";
  const left = cn.left_in_container || [];
  $("left-card").hidden = !left.length; $("left-names").textContent = left.join(", ");
  $("setup-model").innerHTML = [
    ["Beat tracker", `Beat This! ${esc(s.model)}`],
    ["Runs on", s.model_loaded ? esc(s.device_name && s.device_name !== "CPU" ? "GPU " + s.device_name : "CPU") : esc(s.device) + " (loads with the first song)"],
    ["Half precision", s.float16 ? "on" : "off"],
    ["Genre model", (s.styles || {}).available ? `${esc((s.styles || {}).model_name || "Discogs-EffNet")} on the ${esc((s.styles || {}).device || "CPU")}${(s.styles || {}).precision === "fp16" ? ", half precision" : ""}` : "not in this image"],
    ["Version", esc(s.version)], ["Running for", `${Math.floor((s.uptime_seconds || 0) / 3600)} h ${Math.floor((s.uptime_seconds || 0) % 3600 / 60)} min`],
  ].map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
  $("setup-address").textContent = location.origin + location.pathname.replace(/\/$/, "");
  $("rest-address").textContent = location.origin + location.pathname.replace(/\/$/, "");
  $("setup-key").innerHTML = cn.api_key ? "Key: the app's key made under Access (make a new one there if you no longer have it)." : cn.password ? "Key: this page's password (or make the app a key of its own under Access)." : "Key: none needed (no password is set).";
}

// ---- the style model to hear genres with (0.39) ----
let styleModels = null;
// Vocals for DJ blends (0.60): the box and how far it is; whether it's switched on (0.61), for the Get started step.
let vocals = null;
async function refreshVocals() {
  let v;
  try { v = await api("api/vocals"); } catch (e) { $("vocals-state").textContent = e.message; return; }
  vocals = v;
  if (document.activeElement !== $("vocals-only")) $("vocals-only").checked = v.only_sung;
  if (document.activeElement !== $("vocals-on")) $("vocals-on").checked = !!v.on;
  $("vocals-on").disabled = !v.available;
  $("vocals-more").hidden = !v.on || !v.available;
  // The warning in this machine's own numbers, once there are any: the median of the latest songs.
  $("vocals-times").textContent = v.vocal_seconds && v.analysis_seconds ?
    ` On this machine a song has taken about ${fmt(v.vocal_seconds, 0)} s for its vocals, against ${fmt(v.analysis_seconds, 0)} s for the rest of its analysis.` :
    v.vocal_seconds ? ` On this machine a song has taken about ${fmt(v.vocal_seconds, 0)} s for its vocals.` : "";
  const done = v.separated + v.none, all = done + v.waiting + v.failed;
  $("vocals-state").textContent = !v.available ? "Not in this image: the vocal separation model is missing." :
    !v.on ? (done ? `Switched off. The vocals of ${num(done)} songs found before stay in use.` : "Switched off.") :
    `${num(done)} of ${num(all)} songs done: ${num(v.separated)} separated, ${num(v.none)} instrumental` +
    (v.failed ? `, ${num(v.failed)} couldn't be read` : "") +
    (v.working ? `. Now: ${v.working.artist} – ${v.working.title}` : v.waiting ? `. ${num(v.waiting)} waiting` : "") +
    (v.alone ? ". Only vocals: the rest of the analysis waits" : "") +
    (v.last_seconds ? ` (the last took ${v.last_seconds} s)` : "") + ".";
}
// What's being worked on now, in the Overview's Now card (0.60.3, the owner: "one progress bar in the overview panel
// that shows if something is working, what is working and what stage it is at"): the kind of analysis and how far it
// is, the song and its step. The first that's running, in the order they take turns.
function nowWork(s, total, queued) {
  const c = s.counts || {}, st = s.styles || {}, l = s.loudness || {}, so = s.sound || {}, tr = s.traits || {}, v = s.vocals || {};
  const who = (x) => x ? `${x.artist || ""} – ${x.title || ""}` : "";
  const beats = {done: c.done || 0, total: (c.songs || 0) - (c.skipped || 0)};
  const fp = s.fingerprints || {};
  if (checking) return {kind: "Checking", what: "Checking before analysing", step: ""};
  if (s.current) return {kind: "Beats", what: who(s.current), step: `${s.current.step} for ${fmt(s.current.for_seconds)} s` + (s.next ? ` · next: ${who(s.next)} (${s.next.step})` : ""), ...beats};
  if (s.reading && !queued) return {kind: "Reading the libraries", what: `Reading ${s.reading.server_name}'s libraries`,
    step: `${s.reading.library || "Starting"}: ${s.reading.songs == null ? "asking for its songs…" : `matching its ${num(s.reading.songs)} songs with those already here…`}`};
  if (s.regridding) return {kind: "Working out beats again", what: "Working out songs again from their saved beats", step: "an update changed how; no model needed", done: s.regridding.done, total: s.regridding.total};
  if (s.next) return {kind: "Beats", what: who(s.next), step: `${s.next.step} for ${fmt(s.next.for_seconds)} s`, ...beats};
  if (l.measuring) return {kind: "Loudness & key", what: who(l.measuring), step: "measuring", done: l.measured || 0, total: l.total || 0};
  if (so.hearing) return {kind: "Sound", what: who(so.hearing), step: "hearing it", done: so.heard ?? so.sound ?? 0, total: so.wanted ?? so.songs ?? 0};
  if (fp.working) return {kind: "Fingerprints", what: who(fp.working), step: "fingerprinting it", done: fp.done || 0, total: fp.total || 0};
  if (st.current) return {kind: "Genres", what: who(st.current), step: "hearing its styles", done: st.done || 0, total: st.total || 0};
  if (tr.available && (tr.total || 0) > (tr.scored || 0)) return {kind: "Voice and mood", what: "Scoring songs", step: "from the sound already heard", done: tr.scored || 0, total: tr.total || 0};
  const vDone = (v.separated || 0) + (v.none || 0), vAll = vDone + (v.waiting || 0) + (v.failed || 0);
  // Not while it's switched off (0.61.4), nor while every song left is one it can't do yet (0.61.1, the owner:
  // "looking for song even though it's done").
  if (v.available && (v.working || v.alone || (v.on && (v.waiting || 0) > (v.stuck || 0) && v.state !== "all done"))) {
    const what = v.working ? who(v.working) : v.alone ? "Only vocals" : "Vocals";
    const step = v.working ? `${v.working.step || "finding its vocals"} for ${fmt(v.working.for_seconds, 0)} s` :
      v.state === "waits for the rest of the analysis" ? "waits for the rest of the analysis" :
      v.state === "resting" ? `${num(v.stepped_past || 0)} songs can't be done yet; looking again in a minute` :
      v.state === "starting" ? "starting" : "looking for the next song…";
    return {kind: "Vocals", what, step: step + (v.alone ? " · only vocals: the rest carries on after" : ""), done: vDone, total: vAll, waits: !v.working};
  }
  return null;
}
function drawNow(s, total, queued) {
  const w = nowWork(s, total, queued);
  if (s.paused) analysedAt = 0;  // first: work can still be listed while paused
  else if ((w && !w.waits) || queued) analysedAt = Date.now();
  if (!analysing()) $("now-log-box").hidden = true;
  if (w) {
    $("now-what").textContent = w.what;
    $("now-step").textContent = w.step;
  } else if (s.paused) {
    $("now-what").textContent = "Paused"; $("now-step").textContent = `${queued} waiting`;
  } else {
    $("now-what").textContent = total ? (queued ? "Starting the next song…" : "All done") : "No songs yet";
    $("now-step").innerHTML = total ? "" : (libraries.some((l) => l.on) ? "Reading the libraries…" : 'Choose the libraries to analyse under <a href="#libraries">Libraries</a>.');
  }
  // With nothing to count (checking, reading a library) the bar moves instead, and says what it's doing.
  const bar = !!(w && w.total), moving = !!w && !bar && (checking || !!s.reading);
  $("now-bar").hidden = !bar && !moving;
  $("now-bar").classList.toggle("busy", moving);
  if (moving) { $("now-meter").style.width = ""; $("now-count").textContent = w.kind + "…"; }
  if (bar) {
    $("now-meter").style.width = `${Math.max(0, Math.min(100, 100 * w.done / w.total))}%`;
    $("now-count").textContent = `${w.kind}: ${num(w.done)} of ${num(w.total)}`;
  }
}
// Only vocals (0.60.2, the owner: "no way to start only it"): shown while songs wait for their vocals; pressed again,
// it stops and the rest carries on.
function drawVocalsAlone(v) {
  document.querySelectorAll("[data-vocals-alone]").forEach((b) => {
    b.hidden = !v || !v.available || !v.on || (!v.alone && !(v.waiting > 0));
    b.textContent = v && v.alone ? "Stop only vocals" : "Only vocals";
    b.setAttribute("aria-pressed", String(!!(v && v.alone)));
  });
}
document.querySelectorAll("[data-vocals-alone]").forEach((b) => b.addEventListener("click", async () => {
  const on = b.getAttribute("aria-pressed") !== "true";
  b.disabled = true;
  try { drawVocalsAlone(await api("api/vocals", {method: "POST", body: JSON.stringify({alone: on})})); } catch (e) { banner(e.message); }
  b.disabled = false;
  void refreshStatus();
  void refreshVocals();
}));
$("vocals-on").addEventListener("change", async () => {
  const on = $("vocals-on").checked;
  $("vocals-on").disabled = true;
  try { await api("api/vocals", {method: "POST", body: JSON.stringify({on})}); }
  catch (e) { banner(e.message); }
  await refreshVocals();
  void refreshStatus();
  if (status) drawStart(status);
});
// Follow tempo changes (0.75): one switch.
async function refreshFollow() {
  try { const f = await api("api/beats/follow"); if (document.activeElement !== $("follow-on")) $("follow-on").checked = !!f.on; }
  catch (e) { /* an older service: the box stays as it is */ }
}
$("follow-on").addEventListener("change", async () => {
  try { await api("api/beats/follow", {method: "POST", body: JSON.stringify({on: $("follow-on").checked})}); }
  catch (e) { banner(e.message); }
  void refreshFollow();
});
$("vocals-only").addEventListener("change", async () => {
  try { await api("api/vocals", {method: "POST", body: JSON.stringify({only_sung: $("vocals-only").checked})}); void refreshVocals(); }
  catch (e) { banner(e.message); }
});
async function drawStyleModels() {
  try { styleModels = await api("api/style/models"); } catch (e) { return; }
  $("style-choices").innerHTML = styleModels.models.map((m) => {
    const on = m.id === styleModels.chosen;
    return `<label class="choice" role="radio" aria-checked="${on}" aria-disabled="${!m.available}">
      <input type="radio" name="style-model" value="${esc(m.id)}" ${on ? "checked" : ""} ${m.available ? "" : "disabled"}>
      <span><b>${esc(m.name)}</b><span class="sub">${esc(m.blurb)}</span>${m.good ? `<span class="sub"><b>Good:</b> ${esc(m.good)}</span>` : ""}${m.risk ? `<span class="sub"><b>Watch out:</b> ${esc(m.risk)}</span>` : ""}<span class="cost">${esc(m.cost)}${m.available ? "" : " Not in this image."}</span></span>
    </label>`;
  }).join("");
  $("style-first").hidden = !!styleModels.picked;
  if (status) drawStart(status);
  $("style-choices").querySelectorAll("input").forEach((input) => input.addEventListener("change", () => chooseStyleModel(input.value)));
}
/**
 * What a change of genre model means, asked before it's made (0.58, the owner, 18 Nov: whether old values are kept, what
 * no longer works while it listens and after, and a warning when switching halfway through). Null: nothing to ask (no
 * song heard yet: the first choice at setup).
 */
function styleSwitchWarning(to) {
  const m = styleModels || {};
  const heard = m.heard || 0, doubted = m.old || 0, total = m.total || 0;
  if (heard + doubted === 0) return null;
  const halfway = (m.switching || doubted > 0)
    ? `A switch is still under way: ${num(heard)} of ${num(heard + doubted)} songs have been heard with the model in use. Switching again now hears all of them once more, the ${num(heard)} already done included, so it takes longer. Nothing is taken away until each song is heard again.`
    : (total > heard && heard > 0)
      ? `The first listen isn't finished: ${num(heard)} of ${num(total)} songs have genres. Switching now hears those ${num(heard)} again too; the rest are heard once, with the new model.`
      : null;
  return [
    halfway ? `⚠ ${halfway}` : null,
    `Switch to ${to.name}? ${num(heard + doubted)} songs are heard again with it. ${to.cost}`,
    "",
    "What's kept: each song keeps its genres, still in use, until it's heard again. Then they're replaced: the two are never kept side by side.",
    "While it listens: genres are partly old and partly new; genre pages, the app's genres and the mixes by kind of music change song by song. Beats, DJ blends, loudness, keys, moods, similar music and the search by words keep working as they are.",
    "After: the old genres are gone. Going back means hearing every song again.",
  ].filter((line) => line !== null).join("\n");
}
async function chooseStyleModel(id) {
  const model = (styleModels?.models || []).find((m) => m.id === id) || {name: id, cost: ""};
  const name = model.name;
  const ask = styleSwitchWarning(model);
  if (ask && !confirm(ask)) { void drawStyleModels(); return; }
  $("style-note").textContent = "Switching…";
  try {
    const r = await api("api/style/model", {method: "POST", body: JSON.stringify({model: id})});
    styleModels = r;
    $("style-note").innerHTML = r.doubted ? `${esc(name)} from now on: ${num(r.doubted)} songs are marked to be heard again with it, then heard while the queue is empty. <a href="#overview">Progress is on the Overview.</a>` : `${esc(name)} is in use.`;
    void drawStyleModels(); void statusLoop();
  } catch (e) { $("style-note").textContent = e.message; void drawStyleModels(); }
}
void drawStyleModels();

// ---- access, set here (0.24.0) ----
$("pw-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const password = $("pw-new").value;
  if (password.length < 8) { $("pw-note").textContent = "At least 8 characters."; return; }
  try {
    await api("api/access/password", {method: "POST", body: JSON.stringify({password})});
    $("pw-new").value = ""; $("pw-note").textContent = "Set. Your browser asks for it now (user name siansa).";
    void statusLoop();
  } catch (err) { $("pw-note").textContent = err.message; }
});
$("pw-remove").addEventListener("click", async () => {
  if (!confirm("Remove the page's password? Anyone on your network can then open this page and use its API. The app's key goes with it.")) return;
  try { await api("api/access/password", {method: "DELETE"}); $("key-shown").hidden = true; $("pw-note").textContent = "Removed."; void statusLoop(); }
  catch (err) { $("pw-note").textContent = err.message; }
});
$("key-new").addEventListener("click", async () => {
  const name = $("key-name").value.trim();
  if (!name) { $("pw-note").textContent = "Name the key first: what it's for."; return; }
  try {
    const r = await api("api/access/key", {method: "POST", body: JSON.stringify({name})});
    $("key-text").textContent = r.key; $("key-shown").hidden = false; $("key-name").value = ""; $("pw-note").textContent = "";
    void drawDevices();
  } catch (err) { $("pw-note").textContent = err.message; }
});
$("key-copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("key-text").textContent); $("key-copy").textContent = "Copied"; }
  catch (e) { const r = document.createRange(); r.selectNodeContents($("key-text")); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); }
});

// ---- the devices with access (0.96, 0.97) ----
// Each device with access (0.96, 0.97): its kind, when it was added, when it was last used and by what, and Remove.
const DEVICE_KIND = {tv: "TV", phone: "Phone", app: "Key"};
function lastUsed(when, by) {
  if (!when) return "Not used yet";
  return `Last used ${new Date(when * 1000).toLocaleString()}` + (by ? ` by ${by}` : "");
}
async function drawDevices() {
  let r;
  try { r = await api("api/devices"); } catch (e) { return; }
  // One line each (0.101.3, the owner, 13 Dec 2026: "all on one line and an i symbol or similar for more info"): the
  // name and Remove. What it is, when it was added and last used opens under the name, as the page's other details do.
  const rows = r.devices.map((d) =>
    `<li><div class="who"><details><summary><b>${esc(d.name)}</b></summary>
      <div class="sub">${esc(DEVICE_KIND[d.kind] || "Device")} · added ${esc(new Date(d.added * 1000).toLocaleDateString())}${d.added_by ? " by " + esc(d.added_by) : ""}</div>
      <div class="sub">${esc(lastUsed(d.used, d.by))}</div></details></div>
    <div class="acts"><button type="button" data-device="${esc(d.id)}" data-added="${r.devices.filter((t) => t.added_by_id === d.id).length}">Remove</button></div></li>`);
  if (r.shared) rows.push(`<li><div class="who"><details><summary><b>One key for every app</b></summary>
      <div class="sub">From before 0.97, shared by whatever was given it</div>
      <div class="sub">${esc(lastUsed(r.shared.used, r.shared.by))}</div></details></div>
    <div class="acts"><button type="button" data-shared="1">Remove</button></div></li>`);
  $("devices").innerHTML = rows.length ? rows.join("") : '<li class="sub">None yet.</li>';
}
$("devices").addEventListener("click", async (e) => {
  const id = e.target.dataset?.device, shared = e.target.dataset?.shared;
  if (shared) {
    if (!confirm("Remove the one key every app shared? Every app given it stops working until it has a key of its own.")) return;
    try { await api("api/access/key", {method: "DELETE"}); void drawDevices(); void statusLoop(); } catch (err) { $("pw-note").textContent = err.message; }
    return;
  }
  const added = Number(e.target.dataset?.added || 0);
  if (!id || !confirm("Remove this one's access? Its key stops working: it needs adding again to reach Siansa Beats." +
    (added ? ` The ${added === 1 ? "TV" : added + " TVs"} it added lose${added === 1 ? "s" : ""} theirs too.` : ""))) return;
  try { await api("api/devices/" + encodeURIComponent(id), {method: "DELETE"}); void drawDevices(); }
  catch (err) { $("pw-note").textContent = err.message; }
});
void drawDevices();

// The apps' backups (0.102): a line for each device, its name and Remove; whose it is, how many are kept and the
// newest open under the name, as a device's details do. What's in a backup is never shown: it's locked on the device.
async function drawBackups() {
  let r;
  try { r = await api("api/backups"); } catch (e) { return; }
  const groups = new Map();
  for (const b of r.backups) {
    const key = b.user + "\n" + b.device;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(b);
  }
  const rows = [...groups.values()].map((all) => {
    const b = all[0];  // the newest
    const size = b.size < 1024 * 1024 ? `${Math.max(1, Math.round(b.size / 1024))} kB` : `${(b.size / 1024 / 1024).toFixed(1)} MB`;
    return `<li><div class="who"><details><summary><b>${esc(b.name || DEVICE_KIND[b.kind] || "Device")}</b></summary>
      <div class="sub">${esc(DEVICE_KIND[b.kind] || "Device")} · ${esc(b.user || "nobody")}${b.app ? " · Siansa " + esc(b.app) : ""}</div>
      <div class="sub">${all.length} kept · the newest ${esc(new Date(b.at * 1000).toLocaleString())} · ${size}</div></details></div>
    <div class="acts"><button type="button" data-backup-user="${esc(b.user)}" data-backup-ids="${esc(all.map((x) => x.id).join(","))}">Remove</button></div></li>`;
  });
  $("backups").innerHTML = rows.length ? rows.join("") : '<li class="sub">None yet.</li>';
}
$("backups").addEventListener("click", async (e) => {
  const ids = e.target.dataset?.backupIds;
  if (!ids || !confirm("Remove this device's backups from Siansa Beats? They can't be brought back.")) return;
  // Each on its own: one that went meanwhile (the device sent a newer backup and its oldest was let go) doesn't
  // stop the rest. Whatever is still there after is drawn, and says so.
  let failed = "";
  for (const id of ids.split(",")) {
    try { await api("api/backups/" + encodeURIComponent(id) + "?user=" + encodeURIComponent(e.target.dataset.backupUser), {method: "DELETE"}); }
    catch (err) { if (err.message !== "No such backup") failed = err.message; }
  }
  $("backups-note").textContent = failed;
  void drawBackups();
});
void drawBackups();

