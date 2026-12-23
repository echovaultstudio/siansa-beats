// ---- similar music ----
function drawSimilarStatus() {
  const sound = (status && status.sound) || {};
  const heard = sound.sound || 0, of = sound.songs || 0;
  $("s-status").innerHTML = !of ? '<span class="pill">No songs yet</span> <span class="sub">Choose libraries to analyse under <a href="#libraries">Libraries</a>.</span>'
    : heard >= of ? `<span class="pill ok">Ready</span> <span class="sub">${num(heard)} songs heard. Worked out here, from how each song sounds.</span>`
    : heard ? `<span class="pill wait">Getting there</span> <span class="sub">${num(heard)} of ${num(of)} songs heard so far. Similar music is found among those.</span>`
    : `<span class="pill wait">Not ready yet</span> <span class="sub">None of the ${num(of)} songs has been heard yet. They're heard as they're analysed.</span>`;
}
let similarTimer = null;
$("s-find").addEventListener("input", () => {
  clearTimeout(similarTimer);
  similarTimer = setTimeout(async () => {
    const q = $("s-find").value.trim();
    if (!q) { $("s-picks").innerHTML = ""; return; }
    let found = [];
    try { found = await api("api/songs?" + new URLSearchParams({find: q, limit: 8})); } catch (e) { return; }
    $("s-picks").innerHTML = found.map((s) => `<li><button data-similar="${esc(s.id)}" data-album="${esc(s.album)}" data-artist="${esc(s.artist)}"><b>${esc(s.title)}</b>&nbsp;<span class="sub">${esc(s.artist)} · ${esc(s.album)}</span></button></li>`).join("") || '<li class="sub">No song matches.</li>';
  }, 250);
});
$("s-picks").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-similar]");
  if (!b) return;
  $("s-results").hidden = false;
  $("s-album").textContent = b.dataset.album; $("s-artist").textContent = b.dataset.artist;
  $("s-albums").innerHTML = $("s-artists").innerHTML = '<li class="sub">Looking…</li>';
  const list = async (kind, el, text) => {
    try {
      const r = await api(`api/v1/similar/${kind}?track_id=${encodeURIComponent(b.dataset.similar)}`);
      $(el).innerHTML = r.similar.map((x) => `<li>${text(x)} <span class="sub">${fmt(x.score, 2)}</span></li>`).join("") || '<li class="sub">None found.</li>';
    } catch (err) { $(el).innerHTML = `<li class="sub">${esc(err.message)}</li>`; }
  };
  void list("albums", "s-albums", (x) => `${esc(x.album)} <span class="sub">${esc(x.artist)}</span>`);
  void list("artists", "s-artists", (x) => esc(x.artist));
});

route();
// The status first: most pages go by it, and it asks for the libraries and the songs.
void askAfterwards([statusLoop, drawStyleModels, showLastChecks, () => refreshGenres(currentView !== "genres")]);
