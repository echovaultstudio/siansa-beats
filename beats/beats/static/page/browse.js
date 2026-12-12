// ---- Browse (0.84): artists, albums or songs, by a letter or a search, a page at a time ----
// br.artist and br.album are where the user tapped down to: an artist's albums, an album's songs.
const br = {kind: "artists", letter: "", look: false, artist: null, album: null, limit: SHOWN, groups: null};
const KIND_WORDS = {artists: "artists", albums: "albums", songs: "songs"};
function songsPath() {
  const q = new URLSearchParams({limit: br.limit, show: filter});
  if ($("search").value.trim()) q.set("find", $("search").value.trim());
  if (br.letter) q.set("letter", br.letter);
  if (br.artist != null) q.set("artist", br.artist);
  if (br.album != null) q.set("album", br.album);
  return "api/songs?" + q;
}
function groupsPath() {
  const q = new URLSearchParams({kind: br.kind, limit: br.limit});
  if ($("search").value.trim()) q.set("find", $("search").value.trim());
  if (br.letter) q.set("letter", br.letter);
  if (br.look) q.set("look", "1");
  if (br.kind === "albums" && br.artist != null) q.set("artist", br.artist);
  return "api/browse?" + q;
}
async function refreshSongs() {
  songsAsked = Date.now();
  drawBrowse();
  if (br.kind !== "songs") {
    const asked = groupsPath();
    let found;
    try { found = await api(asked); } catch (e) { return; }
    if (asked !== groupsPath() || br.kind === "songs") return;  // changed meanwhile: a newer answer is on its way
    br.groups = found;
    drawGroups();
    return;
  }
  const asked = songsPath();
  let found;
  try { found = await api(songsPath()); } catch (e) { return; }
  if (asked !== songsPath()) return;  // the search changed meanwhile: a newer answer is on its way
  songs = found;
  drawRows();
  if (selected && detail && detail.state !== songs.find((s) => s.id === selected)?.state) void openSong(selected, false);
}
// The controls: which kind is looked for, the letters, where the user is, and the filters that fit the kind.
function drawBrowse() {
  const songsKind = br.kind === "songs";
  document.querySelectorAll("[data-kind]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.kind === br.kind));
  $("search").placeholder = songsKind ? "Search songs, artists, albums or genres" : `Search ${KIND_WORDS[br.kind]}`;
  $("br-groups").hidden = songsKind; $("br-table").hidden = !songsKind;
  $("br-look-box").hidden = songsKind; $("br-filters").hidden = !songsKind;
  const there = br.groups && !songsKind ? new Set(br.groups.letters) : null;
  $("br-letters").innerHTML = ["", "#", ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"].map((l) =>
    `<button data-letter="${l}" aria-pressed="${br.letter === l}"${there && l && !there.has(l) ? " disabled" : ""}${l ? "" : ' title="Every letter"'}>${l || "All"}</button>`).join("");
  const crumbs = [];
  if (br.artist != null) crumbs.push(`<button class="more" data-up="artist">Artists</button> › <b>${esc(br.artist || "Unknown artist")}</b>`);
  if (br.album != null) crumbs.push(`${br.artist != null ? "" : '<button class="more" data-up="album">Albums</button> › '}<b>${esc(br.album || "Unknown album")}</b>`);
  $("br-crumbs").innerHTML = crumbs.join(" › ");
}
function drawGroups() {
  drawBrowse();
  const g = br.groups, albums = br.kind === "albums";
  if (!g) return;
  const many = (n, one) => `${num(n)} ${one}${n === 1 ? "" : "s"}`;
  $("br-groups").innerHTML = g.rows.map((r) => {
    const under = albums ? `${r.artist != null ? esc(r.artist || "Unknown artist") : many(r.others, "artist")} · ${many(r.songs, "song")}` : `${many(r.others, "album")} · ${many(r.songs, "song")}`;
    const state = r.failed ? `<span class="state failed">${num(r.failed)} failed</span>` : r.done >= r.songs ? `<span class="state done">all analysed</span>` : `<span class="state">${num(r.done)} of ${num(r.songs)} analysed</span>`;
    return `<li><button data-name="${esc(r.name)}"><span class="name">${esc(r.name || (albums ? "Unknown album" : "Unknown artist"))}</span><span class="sub">${under}</span>${state}</button></li>`;
  }).join("") || `<li class="empty">${$("search").value.trim() || br.letter || br.look ? "Nothing here. Try another letter or word." : 'No songs yet: choose the libraries to analyse under <a href="#libraries">Libraries</a>.'}</li>`;
  $("br-more").hidden = g.rows.length >= g.total;
  $("shown-note").hidden = g.rows.length >= g.total;
  $("shown-note").textContent = `${num(g.rows.length)} of ${num(g.total)} ${KIND_WORDS[br.kind]}.`;
}
function browseTo(change) {
  Object.assign(br, {limit: SHOWN}, change);
  void refreshSongs(); exportLinks();
}
document.querySelectorAll("[data-kind]").forEach((b) => b.addEventListener("click", () => browseTo({kind: b.dataset.kind, artist: null, album: null, groups: null})));
$("br-letters").addEventListener("click", (e) => { const b = e.target.closest("button[data-letter]"); if (b && !b.disabled) browseTo({letter: b.dataset.letter}); });
$("br-look").addEventListener("change", (e) => browseTo({look: e.target.checked}));
$("br-more").addEventListener("click", () => { br.limit += SHOWN; void refreshSongs(); });
// An artist opens its albums, an album its songs; the trail goes back up.
$("br-groups").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-name]");
  if (!b) return;
  $("search").value = "";
  if (br.kind === "artists") browseTo({kind: "albums", artist: b.dataset.name, letter: "", look: false, groups: null});
  else browseTo({kind: "songs", album: b.dataset.name, letter: "", groups: null});
  $("br-look").checked = false;
});
$("br-crumbs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-up]");
  if (!b) return;
  if (b.dataset.up === "artist") browseTo({kind: "artists", artist: null, album: null, groups: null});
  else browseTo({kind: "albums", album: null, groups: null});
});
function differs(s) { return (s.verdict || []).some(([level]) => level === "warn"); }
function drawRows() {
  drawBrowse();
  if (br.kind !== "songs") return;
  const more = songs.length >= br.limit;  // as many as asked for: there may be more
  $("br-more").hidden = !more || br.limit >= 1000;
  $("shown-note").hidden = !more;
  $("shown-note").textContent = `The first ${num(songs.length)} songs.`;
  const shown = songs;  // found and filtered by the service
  if (!shown.length) {
    $("rows").innerHTML = `<tr><td colspan="9" class="empty">${$("search").value.trim() || filter !== "all" || br.letter || br.album != null ? "Nothing here. Try another letter or word." : 'No songs yet: choose the libraries to analyse under <a href="#libraries">Libraries</a>.'}</td></tr>`;
    return;
  }
  $("rows").innerHTML = shown.map((s) => {
    const r = s.result || {};
    const state = BUSY.includes(s.state) ? "busy" : s.state;
    return `<tr data-id="${esc(s.id)}" aria-selected="${s.id === selected}">
      <td><div class="big">${esc(s.title)}${s.marks ? ` <span class="sub" style="color:var(--mark)" title="Your section marks">◆ ${s.marks}</span>` : ""}</div><div class="sub">${esc(s.artist)}</div></td>
      <td>${genreChips(s.genres)}</td>
      <td class="num">${s.tag_bpm ? fmt(s.tag_bpm, 0) : "–"}</td>
      <td class="num"><span class="big">${fmt(r.bpm, 2)}</span><div class="sub">${fmt(r.intro_bpm)} / ${fmt(r.outro_bpm)}</div></td>
      <td class="num">${r.beats_per_bar ? r.beats_per_bar + " beats" : "–"}<div class="sub">${r.phrase_source === "sound" || r.phrase_source === "mix: sound" ? "phrases: sound" : r.phrase_source === "bar 1" ? "phrases: bar 1" : r.from_mix ? "mix: no phrases" : r.beats_per_bar ? pct(r.bar_share) : ""}</div></td>
      <td class="num">${pct(r.steady)}<div class="sub">grid ${pct(r.grid_share)}</div></td>
      <td class="num">${soundCell(s.sound)}</td>
      <td>${(s.verdict || []).map(([level, text]) => `<span class="note ${level}">${esc(text)}</span>`).join("") || (s.error ? `<span class="note warn">${esc(s.error)}</span>` : "")}</td>
      <td><span class="state ${esc(state)}">${s.state === "skipped" ? "no beats (left out)" : esc(s.state || "–")}</span>${r.model_seconds ? `<div class="sub">${fmt(r.model_seconds)} s</div>` : ""}</td>
    </tr>`;
  }).join("");
}
$("rows").addEventListener("click", (e) => { const tr = e.target.closest("tr[data-id]"); if (tr) void openSong(tr.dataset.id, true); });
function songsChanged() {
  clearTimeout(songsTimer);
  br.limit = SHOWN;
  songsTimer = setTimeout(refreshSongs, 250);
}
$("search").addEventListener("input", songsChanged);
document.querySelectorAll("[data-filter]").forEach((b) => b.addEventListener("click", () => {
  filter = b.dataset.filter;
  document.querySelectorAll("[data-filter]").forEach((x) => x.setAttribute("aria-pressed", x === b));
  songsChanged();
}));
function exportLinks() {
  const q = new URLSearchParams({show: filter});
  if (br.kind === "songs" && $("search").value.trim()) q.set("find", $("search").value.trim());
  $("export-csv").href = forServer("api/export.csv?" + q);
  $("export-json").href = forServer("api/export.json?" + q);
  $("export-failed").href = forServer("api/failed/export");
}
exportLinks();
$("search").addEventListener("input", exportLinks);
document.querySelectorAll("[data-filter]").forEach((b) => b.addEventListener("click", exportLinks));

