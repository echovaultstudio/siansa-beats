// ---- genres as bars ----
function drawGenreBars() {
  const find = ($("genre-find").value || "").trim().toLowerCase();
  const shown = genreList.filter((g) => !find || g.name.toLowerCase().includes(find) || (g.label || "").toLowerCase().includes(find));
  const most = Math.max(1, ...genreList.map((g) => g.songs));
  $("genre-top").innerHTML = shown.map((g) => `<div class="hbar" title="${esc(g.label)}"><span class="name">${esc(g.name)}</span><span class="track"><span style="width:${100 * g.songs / most}%"></span></span><span class="n">${num(g.songs)}</span></div>`).join("") || '<p class="sub">No genres yet.</p>';
}
$("genre-find").addEventListener("input", drawGenreBars);

$("about-fetch").addEventListener("click", async () => {
  $("about-fetch").disabled = true;
  try { await api("api/genres/about/fetch", {method: "POST"}); } catch (e) { banner(e.message); }
  setTimeout(() => refreshGenres(true), 1500);
});

// ---- voice and mood (0.52) ----
// Each line of the page as it's said: who sings, the moods, the sound, and MIREX's five mood groups by plain names.
const LINE_NAMES = {female: "Sung by a woman", male: "Sung by a man", instrumental: "Instrumental",
  happy: "Happy", sad: "Sad", relaxed: "Relaxed", party: "Party", aggressive: "Aggressive",
  danceable: "Danceable", acoustic: "Acoustic", electronic: "Electronic",
  mirex_cheerful: "Cheerful, fun", mirex_bittersweet: "Wistful, bittersweet", mirex_passionate: "Passionate, rousing",
  mirex_intense: "Intense, fiery", mirex_humorous: "Quirky, playful"};
let voiceAt = 0;
async function refreshVoice(force) {
  // Asked when the page is on show, and at most every 30 s.
  if (!force && (document.hidden || currentView !== "voice" || Date.now() - voiceAt < 30000)) return;
  voiceAt = Date.now();
  let v;
  try { v = await api("api/voice"); } catch (e) { return; }
  drawVoice(v);
}
function drawVoice(v) {
  $("v-off").hidden = v.available;
  $("v-tiles").hidden = $("v-cards").hidden = !v.available;
  if (!v.available) return;
  const total = v.total || 0, scored = v.scored || 0, left = Math.max(0, total - scored);
  $("v-tiles").innerHTML = [
    tile("#voice", "Scored", num(scored), total, left ? `${num(left)} to go` : total ? "all songs" : "no songs yet", [["done", scored]]),
    tile("#voice", "Sung", num(v.sung), null, scored ? `${Math.round(100 * v.sung / scored)}% of the songs scored` : "nothing scored yet", null),
  ].join("");
  const of = (group) => v.lines.filter((l) => l.group === group);
  const share = (n) => total ? 100 * n / total : 0;
  // The voices: one bar of the whole library, the part not scored yet left empty, and a line each.
  $("v-split").innerHTML = of("voice").map((l) => `<span class="${l.key}" style="width:${share(l.songs)}%"></span>`).join("");
  $("v-voice").innerHTML = of("voice").map((l) => {
    const inner = `<span class="dot ${l.key}"></span><span class="name">${LINE_NAMES[l.key]}</span><span class="n">${num(l.songs)}</span><span class="share">${Math.round(share(l.songs))}%</span>`;
    return l.songs ? `<a class="line" href="#voice=${l.key}">${inner}<span class="go" aria-hidden="true">›</span></a>` : `<div class="line none">${inner}<span></span></div>`;
  }).join("") + (left ? `<div class="line rest"><span class="dot rest"></span><span class="name">Not scored yet</span><span class="n">${num(left)}</span><span class="share">${Math.round(share(left))}%</span><span></span></div>` : "");
  // Moods, sound and mood groups: a bar each against the whole library, as Genres draws its bars.
  const bars = (group) => of(group).map((l) => {
    const inner = `<span class="name">${LINE_NAMES[l.key]}</span><span class="track"><span style="width:${share(l.songs)}%"></span></span><span class="n">${num(l.songs)}</span>`;
    return l.songs ? `<a class="hbar" href="#voice=${l.key}">${inner}<span class="go" aria-hidden="true">›</span></a>` : `<div class="hbar none">${inner}<span></span></div>`;
  }).join("");
  $("v-moods").innerHTML = bars("moods");
  $("v-sound").innerHTML = bars("sound");
  $("v-groups").innerHTML = bars("groups");
  $("v-moods-note").textContent = left ? `Of the ${num(scored)} songs scored so far.` : "A song can have several moods, or none.";
}
setInterval(refreshVoice, 10000);

// One line's songs: the first 50, then 50 more at a time (the owner, 16 Nov), in the order chosen.
const TRAIT_STEP = 50;
const trait = {line: null, order: "most", rows: [], songs: 0, asked: 0};
const TRAIT_NOTES = {
  most: () => "The surest first.",
  least: (g) => g === "groups" ? "The weakest fits first: the likeliest to be wrong." : "Just over the line first: the likeliest to be wrong.",
  unsure: (g, n) => `${num(n)} close ${n === 1 ? "call" : "calls"}, 40 to 60%, on both sides of the line.`,
};
async function openTrait(line, more) {
  if (!more) {
    trait.rows = []; trait.songs = 0;
    if (trait.line !== line || !trait.shown) trait.order = "most";
    trait.line = line; trait.shown = true;
    $("t-name").textContent = LINE_NAMES[line];
    $("t-sub").textContent = "Loading…"; $("t-note").textContent = "";
    $("t-rows").innerHTML = '<tr><td colspan="3" class="empty">Loading…</td></tr>';
    $("t-more").hidden = true;
    $("t-order").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.order === trait.order)));
  }
  const asked = ++trait.asked, order = trait.order;
  let got;
  try { got = await api(`api/voice/songs?line=${line}&order=${order}&limit=${TRAIT_STEP}&offset=${trait.rows.length}`); } catch (e) {
    if (asked === trait.asked) $("t-sub").textContent = "Siansa Beats isn't answering; try again shortly.";
    return;
  }
  if (asked !== trait.asked) return;  // another line or order was asked for meanwhile
  trait.rows = trait.rows.concat(got.rows); trait.songs = got.songs;
  const what = got.group === "voice" && line !== "instrumental" ? "Whose voice is" : got.group === "groups" ? "Mood groups are" : "This is";
  $("t-sub").textContent = `${order === "unsure" ? "" : `${num(got.songs)} ${got.songs === 1 ? "song" : "songs"}. `}${what} right about ${got.right} times in 100 in the makers' own tests. Tap a song to hear it.`;
  $("t-note").textContent = TRAIT_NOTES[order](got.group, got.songs);
  $("t-rows").innerHTML = trait.rows.map((r) => `<tr data-id="${esc(r.id)}">
      <td><div class="big">${esc(r.title)}</div><div class="sub">${esc(r.artist)}</div></td>
      <td>${genreChips(r.genres)}</td>
      <td class="num"><span class="big">${pct(r.sure)}</span>${r.holds ? "" : '<div class="sub">not counted</div>'}</td>
    </tr>`).join("") || `<tr><td colspan="3" class="empty">${order === "unsure" ? "No close calls." : "No songs."}</td></tr>`;
  const rest = trait.songs - trait.rows.length;
  $("t-more").hidden = rest <= 0;
  $("t-more").textContent = `Show ${num(Math.min(TRAIT_STEP, rest))} more of ${num(rest)}`;
}
$("t-order").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-order]");
  if (!b || b.dataset.order === trait.order) return;
  trait.order = b.dataset.order;
  $("t-order").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  trait.rows = []; $("t-more").hidden = true;
  void openTrait(trait.line, true);
});
$("t-more").addEventListener("click", () => openTrait(trait.line, true));
$("t-back").addEventListener("click", () => { location.hash = "#voice"; });
$("t-rows").addEventListener("click", (e) => { const tr = e.target.closest("tr[data-id]"); if (tr) location.hash = "#song=" + encodeURIComponent(tr.dataset.id); });

