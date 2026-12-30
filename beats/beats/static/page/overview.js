// ---- overview ----
function tile(href, k, v, of, s, meter) {
  const bar = meter ? `<div class="meter">${meter.map(([cls, n]) => `<span class="${cls}" style="width:${of ? 100 * n / of : 0}%"></span>`).join("")}</div>` : "";
  return `<a class="tile" href="${href}"><div class="k">${esc(k)}</div><div class="v">${v}${of != null ? ` <small>of ${num(of)}</small>` : ""}</div><div class="s">${s}</div>${bar}</a>`;
}
// What each thing is for, and what works it out.
function kindsOf(s) {
  const c = s.counts || {}, total = (c.songs || 0) - (c.skipped || 0), done = c.done || 0, failed = c.failed || 0;
  const waiting = (c.queued || 0) + BUSY.reduce((n, k) => n + (c[k] || 0), 0);
  const l = s.loudness || {}, st = s.styles || {}, so = s.sound || {}, soFailed = (so.sources || {}).failed || 0, tr = s.traits || {}, vo = s.vocals || {}, fp = s.fingerprints || {};
  const where = s.device_name && s.device_name !== "CPU" ? ` on the GPU` : "";
  return [
    {id: "beats", href: "#songs", name: "Beats", what: "Tempo, every beat and the phrases: what DJ blends are laid on.",
      by: `<b>Beat This!</b> ${esc(s.model || "")}${where}`, done, total, failed, busy: waiting,
      now: s.current ? "analysing a song now" : "", left: waiting},
    {id: "loudness", href: "#loudness", name: "Loudness & key", what: "How loud each song is, how it starts and ends, and its key: for even volume, fades and mixing in key.",
      by: `<b>No AI model</b>: loudness by the broadcast standard (ITU-R BS.1770), the key by Krumhansl–Kessler profiles`,
      // Of every song a library wants the loudness for, beats or no beats (0.47.1): a library left out of Beats only
      // (DJ mixes) still counts here.
      // Known once measured at all (0.78.2): the ends' key and sound, measured again after, are the Song ends card's.
      done: l.whole ?? l.measured ?? 0, total: l.total ?? done, failed: l.failed || 0, busy: 0,
      now: l.measuring && (l.whole ?? l.measured ?? 0) < (l.total ?? done) ? "measuring a song now" : "",
      left: Math.max(0, (l.total ?? done) - (l.whole ?? l.measured ?? 0) - (l.failed || 0))},
    ...(l.whole != null && l.whole > (l.measured || 0) ? [{id: "ends", href: "#libraries", name: "Song ends",
      what: "The key and sound of each song's first and last 30 seconds: so DJ mixes join an end to a start that suits it.",
      by: "<b>No AI model</b>: the key by Krumhansl–Kessler profiles, the sound by its spectrum", done: l.measured || 0,
      total: l.total ?? done, failed: l.failed || 0, busy: 0, now: l.measuring ? "measuring a song's ends now" : "",
      left: Math.max(0, (l.whole || 0) - (l.measured || 0)),
      waits: !l.measuring && (waiting > 0 || !!s.current)}] : []),
    {id: "genres", href: "#genres", name: "Genres", what: "The 400 Discogs styles each song sounds like: the genre list and genre radios.",
      by: st.available ? `<b>${esc(st.model_name || "Discogs-EffNet")}</b> on the ${esc(st.device || "CPU")}` : "<b>None</b>: this image has no genre model",
      done: st.done || 0, total: st.available ? st.total || 0 : null, failed: st.failed || 0, busy: 0,
      now: st.current ? "hearing a song now" : "", left: Math.max(0, (st.total || 0) - (st.done || 0) - (st.failed || 0)), off: !st.available},
    {id: "sound", href: "#similar", name: "Sound", what: "What each song sounds and feels like: similar songs, albums and artists, moods, and the search by words.",
      by: so.hears === false ? "<b>None</b>: this image can't hear songs" : `<b>MusiCNN</b> (how it sounds) and <b>CLAP</b> (moods and words)`,
      // Of the songs a library wants the sound for (0.47.1): a library left out of Sound isn't counted.
      done: so.heard ?? so.sound ?? 0, total: so.wanted ?? so.songs ?? null, failed: soFailed, busy: 0, now: so.hearing ? "hearing a song now" : "",
      left: Math.max(0, (so.wanted ?? so.songs ?? 0) - (so.heard ?? so.sound ?? 0) - soFailed) + (so.again || 0), off: so.hears === false},
    // 0.52: of the songs with a sound, how many Essentia's models have scored. They're scored at start-up and as songs
    // are heard, from the sound kept: nothing to wait for but the next minute.
    {id: "voice", href: "#voice", name: "Voice and mood", what: "Who sings each song, a woman or a man, and its moods.",
      by: tr.available ? "<b>Essentia's trained models</b>" : "<b>None</b>: this image has no voice and mood models",
      done: tr.scored || 0, total: tr.available ? tr.total || 0 : null, failed: 0, busy: 0,
      now: (tr.total || 0) > (tr.scored || 0) ? "scoring songs now" : "", left: Math.max(0, (tr.total || 0) - (tr.scored || 0)), off: !tr.available},
    // 0.60.2 (not on the Overview): of the songs with their beats found, how many have their vocals
    // found (separated, or instrumental by the voice model). It runs when the rest is done, or alone with Only vocals.
    {id: "vocals", href: "#analysis", name: "Vocals", what: "Where someone sings, bar by bar, at each end of a song: so DJ blends never lay two voices over each other.",
      by: vo.available ? `<b>Hybrid Demucs</b>${where}` : "<b>None</b>: this image has no vocal separation model",
      done: (vo.separated || 0) + (vo.none || 0), total: vo.available ? (vo.separated || 0) + (vo.none || 0) + (vo.waiting || 0) + (vo.failed || 0) : null,
      // Songs a whole round couldn't do (0.61.1): not "to go", the rest being done.
      failed: vo.failed || 0, busy: 0, now: vo.working ? "separating a song now" : "", left: Math.max(0, (vo.waiting || 0) - (vo.stuck || 0)),
      stuck: vo.stuck || 0, off: !vo.available,
      // Optional (0.61.4): off until switched on under Setup, as it's slow.
      switchedOff: vo.available && vo.on === false && !vo.working,
      // Waiting for the rest: it only runs when nothing else is analysed, unless Only vocals.
      // Waiting for the rest, as the finder says (0.60.3), not guessed from the other counts.
      waits: !vo.working && (vo.waiting || 0) > 0 && vo.state === "waits for the rest of the analysis"},
    // 0.78.1 (under Libraries but not on the Overview): each song's map, a fingerprint every few
    // seconds with its loudness and percussion, for where DJ mixes meet. Made when nothing else is being worked out.
    {id: "fingerprints", href: "#libraries", name: "Fingerprints", what: "How each song sounds every few seconds, with its loudness and percussion: so DJ mixes join songs where they sound alike.",
      by: fp.available ? `<b>Neural music fingerprint</b> (Araz, Serra and Bogdanov, 2025) on the ${esc(fp.device === "cuda" ? "GPU" : "CPU")}` : `<b>None</b>: ${esc(fp.problem || "this image has no fingerprint model")}`,
      done: fp.done || 0, total: fp.available ? fp.total || 0 : null, failed: fp.failed || 0, busy: 0,
      now: fp.working ? "fingerprinting a song now" : "", left: fp.waiting || 0, off: !fp.available,
      waits: !fp.working && (fp.waiting || 0) > 0 && (waiting > 0 || !!s.current)},
  ];
}
// What's asked before each, for the songs chosen ("every song", "every song of Music", "the songs it failed for").
const AGAIN_ASK = {
  beats: (songs) => `Work out the beats of ${songs} again? For a big library that can take days. The beats known now stay in use until each song is done.`,
  loudness: (songs) => `Measure the loudness and key of ${songs} again? What's known now stays in use until each song is measured.`,
  genres: (songs) => `Hear the genres of ${songs} again? The genres known now stay in use until each song is heard.`,
  sound: (songs) => `Hear the sound of ${songs} again? For a big library that takes many hours. The sound known now stays in use until each song is heard.`,
  vocals: (songs) => `Find the vocals of ${songs} again? On a CPU that takes days for a big library. The vocals known now stay in use until each song is done.`,
  all: (songs, failed) => failed ? "Do again everything that failed, and nothing else?" :
    `Analyse ${songs} again, all of it but the vocals? For a big library that can take days. What's known now stays in use until each song is done.`,
};
// The libraries to choose from under Start over, beside every song and those that failed; the choice stays.
function drawAgainSongs() {
  const list = $("again-songs"), chosen = list.value, there = libraries.filter((l) => l.songs);
  list.innerHTML = `<option value="">Every song</option><option value="failed">Only songs that failed</option>` +
    there.map((l) => `<option value="library:${esc(l.id)}">Only ${esc(l.name)}</option>`).join("");
  list.value = chosen === "failed" || there.some((l) => "library:" + l.id === chosen) ? chosen : "";
}
// A new install's way in (setting up must be plain): shown until a music server is added and a
// library is switched on, each step with where to do it and a tick once it's done.
function drawStart(s) {
  const server = !!(s.servers && s.servers.length), libs = ((s.libraries || {}).chosen || []).length > 0;
  const songs = ((s.counts || {}).songs || 0) > 0;
  // The genre model, chosen at setup (0.58): asked before the first analysis; an install that heard songs has one.
  const picked = styleModels ? !!styleModels.picked : true;
  $("start-card").hidden = server && libs && songs && picked;
  const vx = s.vocals || vocals;  // the vocals finder: switched on or off yet (0.61)
  const step = (done, title, text) => `<li data-done="${done}"><div><b>${title}</b><p class="sub">${text}</p></div></li>`;
  $("start-steps").innerHTML = [
    step(server, "Add your music server", server ? "Done." : 'Under <a href="#setup">Settings › Servers</a>: its address, user name and password, as you sign in to Siansa. Navidrome, Emby and Jellyfin work.'),
    step(picked, "Choose the genre model", picked ? "Done." : 'Under <a href="#analysis">Settings › Analysis</a>: Discogs-EffNet is quick on any machine; MAEST is more accurate but slow without a GPU. Each says what it\'s good at and what to watch out for.'),
    // Optional (0.61): done once switched on or off; it doesn't keep this card up.
    step(!!(vx && (vx.chosen || !vx.available)), "Find vocals? (optional, slow)", vx && !vx.available ? "Not in this image." :
      vx && vx.chosen ? (vx.on ? "Switched on." : "Left off.") :
      'Under <a href="#analysis">Settings › Analysis</a>: so DJ blends never lay two voices over each other. <b style="display:inline">It takes much longer than the rest of the analysis</b>, most of all without a GPU. Leave it off if you don\'t use DJ blends.'),
    step(libs && songs, "Choose what to analyse", libs && songs ? "Done." : 'Under <a href="#libraries">Libraries</a>: switch on the libraries you want and press <b style="display:inline">Start analysis</b>. Try one small library first; a song takes a few seconds on a GPU and much longer on a CPU.'),
    step(false, "Connect the Siansa app", 'In the app: Settings › Connections › Siansa Beats, with the address and key shown under <a href="#connect">Settings › Connect apps</a>. A password for this page is set there too, under Access.'),
  ].join("");
}
function drawTiles(s) {
  $("tiles").innerHTML = kindsOf(s).map((k) => {
    const w = (n) => k.total ? `${Math.max(0, Math.min(100, 100 * n / k.total))}%` : "0";
    const alone = k.id === "vocals" && (s.vocals || {}).alone;
    const state = k.off ? "not in this image" : k.switchedOff ? `switched off · <a href="#analysis">switch on under Settings</a>` : s.paused && k.left && k.id !== "voice" && !alone ? `paused · ${num(k.left)} to go` : k.now ? `${k.now} · ${num(k.left)} to go` : k.waits ? `waits for the rest · ${num(k.left)} to go` : k.left ? `${num(k.left)} to go` : k.total ? `<span class="ok">✓ all done</span>` : "no songs yet";
    return `<div class="kind"><div class="top"><a href="${k.href}">${esc(k.name)}</a><span class="n">${k.total == null ? "–" : `${num(k.done)} <small>of ${num(k.total)}</small>`}</span></div>
      <div class="for">${esc(k.what)}</div>
      <div class="meter" aria-hidden="true"><span class="done" style="width:${w(k.done)}"></span><span class="failed" style="width:${w(k.failed)}"></span><span class="busy" style="width:${w(k.busy)}"></span></div>
      <div class="by">Measured by ${k.by}</div>
      <div class="foot"><span>${state}${k.stuck ? ` · ${num(k.stuck)} can't be done yet` : ""}${k.failed ? ` · ${num(k.failed)} failed` : ""}</span></div></div>`;
  }).join("");
}
// One kind of analysis again for the songs chosen, under Start over (0.46: not a tap away on the Overview), each
// asked about first.
$("again-buttons").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-again]");
  if (!b) return;
  const chosen = $("again-songs").value, failed = chosen === "failed", library = chosen.startsWith("library:") ? chosen.slice(8) : null;
  const name = library != null && (libraries.find((l) => String(l.id) === library) || {}).name;
  if (library != null && !name) { banner("That library isn't here any more: choose again."); return; }
  if (!confirm(AGAIN_ASK[b.dataset.again](failed ? "the songs it failed for" : name ? `every song of ${name}` : "every song", failed))) return;
  b.disabled = true;
  $("again-note").textContent = "";
  try {
    const got = await api("api/analyse-again", {method: "POST", body: JSON.stringify({what: b.dataset.again, only_failed: failed, ...(library != null ? {library} : {})})});
    $("again-note").textContent = got.songs ? `${b.textContent}: ${num(got.songs)} ${got.songs === 1 ? "song" : "songs"} to do.` : `${b.textContent}: no songs to do.`;
    banner(null);
  } catch (err) { banner(err.message); }
  b.disabled = false;
  void refreshStatus();
});

