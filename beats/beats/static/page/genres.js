// ---- genres ----
function styleOf(label) { return (label || "").split("---").pop(); }
function byGenreSource(list, source) { return (list || []).filter((g) => g.source === source); }
// How songs get their genres (0.103, beats/genres.py): kept from the last answer, the defaults until one comes.
var RULE_DEFAULTS = {top: 0.3, other: 0.5, tag: 0.3, tags: true};
var genreRules = Object.assign({}, RULE_DEFAULTS);
// What a song's sound alone gives it: its best style at "top" or more, its next two at "other" or more.
function heardGenres(list) {
  const sound = byGenreSource(list, "sound").slice().sort((a, b) => b.weight - a.weight);
  return sound.slice(0, 3).filter((g, i) => g.weight >= (i === 0 ? genreRules.top : genreRules.other));
}
function genreChips(list) {
  const heard = heardGenres(list), tags = byGenreSource(list, "tag");
  const tip = (g) => `${g.label} · its sound ${g.weight.toFixed(2)}`;
  // A tagged song keeps its tags (the sound only picks among them): those are what it's browsed under.
  if (heard.length && !(genreRules.tags && tags.length)) return heard.slice(0, 2).map((g) => `<span class="chip" title="${esc(tip(g))}">${esc(styleOf(g.label))}</span>`).join("");
  return tags.map((g) => `<span class="chip" title="from its tags">${esc(g.label)}</span>`).join("") || '<span class="sub">–</span>';
}
let genresShownAt = 0;
// The last answer, kept in this browser: the card shows it at once and is updated when the new one comes, so it's
// never blank while Siansa Beats is busy (the owner's phone waited ~10 s, 10 Nov).
const genresKey = () => "beats-genres" + (server ? "-" + server : "");
function keptGenres() { try { return JSON.parse(localStorage.getItem(genresKey()) || "null"); } catch (e) { return null; } }
async function refreshGenres(force) {
  // Asked when the Genres page (or the overview's tile) is on show, and at most every 30 s.
  if (!force && (document.hidden || !["genres", "overview"].includes(currentView) || Date.now() - genresShownAt < 30000)) return;
  genresShownAt = Date.now();
  const kept = keptGenres();
  if (kept && !$("genre-top").innerHTML) drawGenres(kept, true);
  let answer;
  try { answer = await api("api/genres"); } catch (e) {
    if (!kept) $("genre-progress").textContent = "Siansa Beats isn't answering yet; trying again shortly.";
    return;
  }
  try { localStorage.setItem(genresKey(), JSON.stringify(answer)); } catch (e) { /* private window: not kept */ }
  drawGenres(answer, false);
}
function drawGenres(answer, old) {
  const st = answer.styles || {};
  if (!st.available) {
    $("genre-progress").textContent = "No style model in this image: genres are the songs' tags.";
    $("genre-agree").innerHTML = ""; $("genre-top").innerHTML = "";
    return;
  }
  const left = (st.total || 0) - (st.done || 0) - (st.failed || 0);
  $("genre-progress").textContent = `${st.done || 0} of ${st.total || 0} songs heard` +
    (st.failed ? ` · ${st.failed} couldn't be` : "") +
    (st.current ? ` · now ${st.current.artist} – ${st.current.title}` : left > 0 ? " · the rest while the queue is empty" : "") +
    (st.device ? ` · on the ${st.device}${st.precision === "fp16" ? ", half precision" : ""}` : "") + (old ? " · updating…" : "");
  const a = st.agreement;
  $("genre-agree").innerHTML = a && a.songs ? `<p>Over ${a.songs} songs with tags: the sound's genre matches the tags' on
    <strong>${Math.round((a.family || 0) * 100)} %</strong>; the tagged style is in the sound's top 3 on
    <strong>${a.style == null ? "–" : Math.round(a.style * 100) + " %"}</strong>.</p>` : "";
  const ab = answer.about;
  if (ab) {
    $("about-counts").innerHTML = `<span><b>${num(ab.found)}</b> of ${num(ab.genres)} genres have one</span>` +
      (ab.missing ? `<span><b>${num(ab.missing)}</b> Wikipedia has nothing on</span>` : "") +
      (ab.failed ? `<span><b>${num(ab.failed)}</b> to try again (Wikipedia didn't answer)</span>` : "") +
      (ab.round ? `<span>fetching now: ${num(ab.round.done)} of ${num(ab.round.total)}${ab.round.current ? ` · ${esc(ab.round.current)}` : ""}</span>` :
        ab.waiting ? `<span><b>${num(ab.waiting)}</b> to fetch</span>` : "") +
      (ab.last_round ? `<span>last round ${new Date(ab.last_round.at * 1000).toLocaleString()}</span>` : "");
    $("about-fetch").disabled = !!ab.round;
  }
  if (answer.rules) drawRules(answer.rules);
  const list = answer.genres || [];
  // A style name under two genres (Electro: Electronic and Hip Hop) says which, for both.
  const genresOf = {};
  list.forEach((g) => { (genresOf[g.style] = genresOf[g.style] || new Set()).add(g.genre); });
  const name = (g) => g.genre && genresOf[g.style].size > 1 ? `${g.style} (${g.genre})` : g.style;
  genreList = list.map((g) => ({name: name(g), label: g.label, songs: g.songs}));
  drawGenreBars();
}
// The rules card: each change is sent at once; the lists follow on Siansa Beats' side.
function drawRules(rules) {
  genreRules = Object.assign({}, RULE_DEFAULTS, rules);
  if (document.activeElement !== $("rule-tags")) $("rule-tags").checked = !!genreRules.tags;
  ["tag", "top", "other"].forEach((k) => {
    const el = $("rule-" + k);
    if (document.activeElement !== el) el.value = (+genreRules[k]).toFixed(2);
    el.closest(".mx-step").querySelectorAll("button").forEach((b) => {
      b.disabled = +b.dataset.ruleStep < 0 ? genreRules[k] <= 0 : genreRules[k] >= 1;
    });
  });
  $("rule-tag").closest(".mx-row").hidden = !genreRules.tags;
}
async function sendRules(change) {
  $("rules-note").textContent = "Saving…";
  try {
    const r = await api("api/genres/rules", {method: "POST", body: JSON.stringify(change)});
    drawRules(r.rules);
    $("rules-note").textContent = "Saved. The genre list updates in a moment.";
    genresShownAt = 0;
    void refreshGenres(true);
  } catch (e) { $("rules-note").textContent = ""; banner(e.message); }
}
const ruleOf = (v) => Math.round(Math.max(0, Math.min(1, +v || 0)) * 100) / 100;
$("rule-tags").addEventListener("change", () => sendRules({tags: $("rule-tags").checked}));
document.querySelectorAll("input[data-rule]").forEach((el) => el.addEventListener("change", () => {
  void sendRules({[el.dataset.rule]: ruleOf(el.value)});
}));
document.querySelectorAll("button[data-rule-step]").forEach((b) => b.addEventListener("click", () => {
  const k = b.dataset.for;
  void sendRules({[k]: ruleOf(genreRules[k] + 0.05 * +b.dataset.ruleStep)});
}));
$("rules-default").addEventListener("click", () => sendRules(RULE_DEFAULTS));
drawRules(genreRules);
void refreshGenres(true);
setInterval(refreshGenres, 10000);

