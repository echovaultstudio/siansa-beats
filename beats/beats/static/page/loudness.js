// ---- loudness, fades and key ----
function soundCell(m) {
  if (!m) return '<span class="sub">–</span>';
  if (m.error) return `<span class="sub" title="${esc(m.error)}">couldn't</span>`;
  return `${m.ref_lufs != null ? fmt(m.ref_lufs) + " LUFS" : "–"}<div class="sub">${esc([m.key, m.scale].filter(Boolean).join(" ")) || "no key"}</div>`;
}
const crossing = (points, db) => (points || []).find(([level]) => level === db)?.[1];
function soundFacts(m) {
  if (!m) return [["Not measured yet", "while the queue is empty"]];
  if (m.error) return [["Couldn't be measured", m.error]];
  const into = crossing(m.start, -18), out = crossing(m.end, -18);
  return [
    ["Loudness", m.ref_lufs != null ? `${fmt(m.ref_lufs)} LUFS` : "silent"],
    ["Key", [m.key, m.scale].filter(Boolean).join(" ") || "–"],
    ["Up to the fade level", into != null ? `after ${fmt(into)} s` : "–"],
    ["Quiet before the end", out != null ? `${fmt(out)} s` : "–"],
    ["Measured", m.measured_at ? new Date(m.measured_at * 1000).toLocaleString() : "–"],
  ];
}
function bars(id, axisId, b, unit) {
  const max = Math.max(1, ...b.counts);
  $(id).innerHTML = b.counts.map((n, i) => `<span style="height:${100 * n / max}%" title="${b.from + i * b.step}–${b.from + (i + 1) * b.step} ${unit}: ${num(n)} songs"></span>`).join("");
  const end = b.from + b.counts.length * b.step;
  $(axisId).innerHTML = `<span>${b.from} ${unit}</span><span>${(b.from + end) / 2}</span><span>${end} ${unit}</span>`;
}
async function refreshLoudness() {
  let r;
  try { r = await api("api/loudness"); } catch (e) { return; }
  const measured = r.measured || 0;
  const all = (measured + (r.waiting || 0) + (r.failed || 0)) || null;
  $("l-tiles").innerHTML = [
    tile("#loudness", "Measured", num(measured), all, r.waiting ? `${num(r.waiting)} to go` : "all songs", [["done", measured], ["failed", r.failed || 0]]),
    r.failed ? tile("#loudness", "Couldn't be measured", num(r.failed), null, "listed below", null) : "",
  ].join("");
  $("k-tiles").innerHTML = [
    tile("#keys", "With a key", num(r.with_key), measured || null, measured ? `${Math.round(100 * r.with_key / measured)}% of the songs measured` : "nothing measured yet", [["done", r.with_key]]),
    tile("#keys", "Without", num(Math.max(0, measured - r.with_key)), null, "no clear key: spoken word, noise, drums alone", null),
  ].join("");
  $("l-now-card").hidden = !r.measuring;
  if (r.measuring) $("l-now").textContent = `${r.measuring.artist} – ${r.measuring.title}`;
  bars("l-lufs", "l-lufs-axis", r.lufs, "LUFS");
  $("l-lufs-note").textContent = r.lufs.median != null ? `Half the songs are louder than ${fmt(r.lufs.median)} LUFS; the quietest is ${fmt(r.lufs.quietest)}, the loudest ${fmt(r.lufs.loudest)}. The app brings them all to −14 or −18.` : "Nothing measured yet.";
  bars("l-intro", "l-intro-axis", r.intro_seconds, "s");
  $("l-intro-note").textContent = `Seconds until a song is up to ${r.fade_db} dB below its loudness: a hard start is at 0, a slow intro later. The app starts its fade-in from there.`;
  bars("l-outro", "l-outro-axis", r.outro_seconds, "s");
  $("l-outro-note").textContent = `Seconds a song is quieter than ${r.fade_db} dB before its end: a long fade-out or silence. The app starts the next song before it.`;
  const keys = Object.entries(r.keys || {}), most = Math.max(1, ...keys.map(([, n]) => n));
  $("l-keys").innerHTML = keys.map(([k, n]) => `<div class="hbar"><span class="name">${esc(k)}</span><span class="track"><span style="width:${100 * n / most}%"></span></span><span class="n">${num(n)}</span></div>`).join("") || '<p class="sub">No keys yet.</p>';
  $("l-failed").innerHTML = (r.failed_songs || []).map((f) => `<li><a href="#song=${encodeURIComponent(f.id)}">${esc(f.artist || "")} – ${esc(f.title || f.id)}</a><br><span class="sub">${esc(f.error)}</span></li>`).join("") || '<li class="sub">None.</li>';
}
setInterval(() => { if ((currentView === "loudness" || currentView === "keys") && !document.hidden) void refreshLoudness(); }, 10000);

