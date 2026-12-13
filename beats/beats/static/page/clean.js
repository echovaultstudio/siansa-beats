// ---- clean the database (0.40; "Tidy up" until 0.82) ----
// Looking shows groups with every song named; removing sends the look's token back, so only what was shown goes.
let cleanOffer = null;
$("clean-look").addEventListener("click", async () => {
  $("clean-look").disabled = true; $("clean-note").textContent = "Asking the server for every ticked library…"; $("clean-checks").hidden = true;
  $("clean-groups").hidden = $("clean-do").hidden = true;
  try {
    cleanOffer = await api("api/clean/preview");
    const g = cleanOffer.groups, songs = g.filter((x) => !x.clears).reduce((a, x) => a + x.count, 0), clears = g.some((x) => x.clears && x.count);
    // A library left out of some analyses has only what's left over of them cleared: never said as songs going (0.89.1,
    // the owner: "always asks me to delete all djmixes even though loudness is activated under that library").
    $("clean-note").textContent = !g.length ? "No library is ticked." : !cleanOffer.total ? "Nothing to clean: every song here is on the server, in a ticked library, and analysed."
      : [songs ? `${num(songs)} songs could go.` : "No song has to go.", clears ? "Some songs have leftovers of analyses their library is left out of: those can be cleared, the songs stay." : "", "Tick what should, then go on."].filter(Boolean).join(" ");
    $("clean-groups").hidden = !cleanOffer.total;
    const group = (x) => `<div class="clean-group">
      <label><input type="checkbox" data-group="${esc(x.id)}" ${x.warning || x.id === "failed" || x.id === "unlinked" ? "" : "checked"}><b>${esc(x.title)}</b><span class="n">${x.clears ? `leftovers of ${num(x.count)} songs · the songs stay` : `${num(x.count)} songs`}</span></label>
      ${x.detail ? `<p class="sub">${esc(x.detail)}</p>` : ""}
      ${x.warning ? `<p class="warn-line">${esc(x.warning)}</p>` : ""}
      <details><summary>${x.count > x.names.length ? `The first ${num(x.names.length)} by name` : "By name"}</summary><ul>${x.names.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></details>
    </div>`;
    const going = g.filter((x) => x.count && !x.clears), clearing = g.filter((x) => x.count && x.clears);
    $("clean-groups").innerHTML = (going.length ? `<h4>Songs to remove</h4>` + going.map(group).join("") : "") +
      (clearing.length ? `<h4>Leftovers to clear (no song is removed)</h4>` + clearing.map(group).join("") : "");
    drawCleanButton();
  } catch (e) { $("clean-note").textContent = e.message; }
  finally { $("clean-look").disabled = false; }
});
function cleanChosen() { return [...document.querySelectorAll("#clean-groups input[data-group]:checked")].map((i) => i.dataset.group); }
// What the ticked groups come to: {songs to remove, whether leftovers are cleared}.
function cleanSum() {
  const chosen = new Set(cleanChosen()), groups = (cleanOffer?.groups || []).filter((x) => chosen.has(x.id) && x.count);
  return {songs: groups.filter((x) => !x.clears).reduce((a, x) => a + x.count, 0), clears: groups.some((x) => x.clears)};
}
function drawCleanButton() {
  const {songs, clears} = cleanSum();
  $("clean-do").hidden = !cleanOffer || !cleanOffer.total;
  $("clean-remove").disabled = !songs && !clears;
  $("clean-remove").textContent = songs ? `Remove ${num(songs)} songs` + (clears ? " and clear leftovers" : "") : clears ? "Clear leftovers" : "Remove";
}
$("clean-groups").addEventListener("change", drawCleanButton);
$("clean-remove").addEventListener("click", async () => {
  const groups = cleanChosen();
  const n = $("clean-remove").textContent, {songs, clears} = cleanSum();
  const asks = (songs ? `Remove ${num(songs)} songs from Siansa Beats, with their beats, loudness, sound, styles and marks?` : "") +
    (clears ? `${songs ? " And clear" : "Clear"} the leftovers of analyses some songs are left out of? No song is removed for that, and what their library still asks for stays.` : "");
  if (!groups.length || !confirm(`${asks} A copy of the database from before is kept beside it. Nothing changes on the server.`)) return;
  $("clean-remove").disabled = true; $("clean-note").textContent = "Checking the database, keeping a copy, then removing…";
  try {
    const send = (extra) => api("api/clean", {method: "POST", body: JSON.stringify({token: cleanOffer.token, groups, ...extra})});
    let r = await send({});
    // No copy could be kept (0.82): nothing was removed, and it's asked first.
    if (r.needs === "copy") {
      if (!confirm(`No copy of the database could be kept (${r.why}). ${n} without one? This can't be undone.`)) { $("clean-note").textContent = "Nothing removed: no copy could be kept."; drawCleanButton(); return; }
      r = await send({without_copy: true});
    }
    cleanOffer = null; $("clean-groups").hidden = $("clean-do").hidden = true;
    $("clean-note").textContent = [r.removed || !r.cleared ? `${num(r.removed)} songs removed.` : "", r.cleared ? `Leftovers of ${num(r.cleared)} songs cleared; the songs stay.` : ""].filter(Boolean).join(" ");
    $("clean-checks").hidden = !(r.checks && r.checks.length); $("clean-checks").innerHTML = checkLines(r.checks || []);
    banner(null); void refreshLibraries(); void statusLoop();
  } catch (e) { banner(e.message); $("clean-note").textContent = ""; drawCleanButton(); }
});


