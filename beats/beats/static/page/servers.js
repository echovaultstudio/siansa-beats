// ---- the music servers ----
const KIND = {navidrome: "Navidrome", emby: "Emby", jellyfin: "Jellyfin"};
let serversDrawn = "";
function serverName() { return (status && status.server_name) || "The server"; }
function drawServers(s) {
  const list = s.servers || [];
  document.querySelectorAll("[data-server-name]").forEach((el) => { el.textContent = s.server_name || "your music server"; });
  const key = JSON.stringify([list, s.server]);
  if (key === serversDrawn) return;
  serversDrawn = key;
  $("server-switch").hidden = list.length < 2;
  $("server").innerHTML = list.map((x) => `<option value="${esc(x.id)}"${x.id === s.server ? " selected" : ""}>${esc(x.name)}${x.default ? " (default)" : ""}</option>`).join("");
  $("servers").innerHTML = list.map((x) => `<li>
    <div class="who"><b>${esc(x.name)}</b>${x.default ? '<span class="tag">default</span>' : ""}${x.signed_in ? "" : `<span class="tag" title="Its saved sign-in can no longer be read or used">enter its ${x.auth === "key" ? "API key" : "password"} again</span>`}${x.offers_keys ? '<span class="tag" title="This server now signs in with API keys, which are safer than a password: press Edit to change to one">can change to an API key</span>' : ""}
      <div class="sub">${esc(KIND[x.kind] || x.kind)} · ${esc(x.url)} · user ${esc(x.user)}${x.auth === "key" ? " · API key" : ""}</div>
      <div class="sub">${num(x.songs)} songs here · ${x.libraries.length ? `${x.libraries.length} ${x.libraries.length === 1 ? "library" : "libraries"} chosen` : "no library chosen yet"}</div></div>
    <div class="acts">
      <button data-libraries="${esc(x.id)}">Libraries</button>
      ${x.default ? "" : `<button data-default="${esc(x.id)}" title="Read first, and the one the app is answered for when it names none">Make default</button>`}
      <button data-edit="${esc(x.id)}">Edit</button>
      <button data-remove-server="${esc(x.id)}" data-name="${esc(x.name)}" data-songs="${x.songs}">Remove</button>
    </div></li>`).join("") || '<li class="sub">None yet: add your music server below.</li>';
}
function chooseServer(id) {
  server = id || null;
  try { if (server) localStorage.setItem("beats-server", server); else localStorage.removeItem("beats-server"); } catch (e) { /* private window */ }
  // Everything on show is this server's now.
  songs = []; libraries = []; picked = null; readNote = ""; lastCounts = ""; songsAsked = 0; genresShownAt = 0; voiceAt = 0; serversDrawn = "";
  $("genre-top").innerHTML = ""; $("libs").innerHTML = '<span class="sub">Asking the server…</span>';
  drawRows(); exportLinks();
  void statusLoop(); void refreshLibraries(); void refreshSongs(); void refreshGenres(true);
  if (currentView === "loudness" || currentView === "keys") void refreshLoudness();
}
$("server").addEventListener("change", (e) => { chooseServer(e.target.value); menu(false); });
$("servers").addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  try {
    if (b.dataset.libraries) { chooseServer(b.dataset.libraries); location.hash = "#libraries"; return; }
    if (b.dataset.default) await api(`api/servers/${encodeURIComponent(b.dataset.default)}/default`, {method: "POST"});
    if (b.dataset.edit) { editServer(b.dataset.edit); return; }
    if (b.dataset.removeServer) {
      if (!confirm(`Remove ${b.dataset.name} from Siansa Beats? Songs only it has (of its ${b.dataset.songs}) go with their beats; songs another server has too stay. Nothing changes on the server.`)) return;
      await api(`api/servers/${encodeURIComponent(b.dataset.removeServer)}`, {method: "DELETE"});
      if (server === b.dataset.removeServer) { chooseServer(null); return; }
    }
    banner(null);
  } catch (err) { banner(err.message); }
  serversDrawn = ""; void statusLoop();
});
// A server that signs in with API keys (Navidrome 0.65 and newer) is given a key and nothing else: the user name and
// password boxes make way for the key's. Siansa Beats asks the server which it is, once its address is typed.
let byKey = false;
function keyMode(on) {
  byKey = !!on;
  $("sf-key-row").hidden = $("sf-key-hint").hidden = !byKey;
  $("sf-user-row").hidden = $("sf-password-row").hidden = byKey;
  $("sf-user").required = !byKey; $("sf-key").required = byKey && !editing;
}
let offersAsked = 0;
async function askOffers() {
  const kind = $("sf-kind").value, url = $("sf-url").value.trim(), asked = ++offersAsked;
  if (kind !== "navidrome" || !/^https?:\/\/\S+/.test(url)) { keyMode(false); return; }
  try {
    const r = await api("api/servers/offers", {method: "POST", body: JSON.stringify({kind, url})});
    if (asked === offersAsked) keyMode(r.api_key);
  } catch (err) { /* not reachable yet: said when it's tested or added */ }
}
$("sf-url").addEventListener("change", () => void askOffers());
$("sf-kind").addEventListener("change", () => void askOffers());
const serverFields = () => ({kind: $("sf-kind").value, name: $("sf-name").value.trim(), url: $("sf-url").value.trim(),
  ...(byKey ? {api_key: $("sf-key").value.trim()} : {user: $("sf-user").value.trim(), password: $("sf-password").value})});
// The same form changes a server: its name, or with its password its address, user or sign-in.
let editing = null;
function editServer(id) {
  const x = ((status || {}).servers || []).find((v) => v.id === id);
  editing = x ? id : null;
  $("server-form").reset();
  keyMode(!!x && (x.auth === "key" || x.offers_keys));
  $("sf-key").placeholder = x ? "Only to change the address, or to sign in again" : "nds_…";
  $("sf-title").textContent = x ? `Edit ${x.name}` : "Add a server or a user";
  $("sf-add").textContent = x ? "Save" : "Add";
  $("sf-kind").disabled = !!x; $("sf-test").hidden = !!x; $("sf-cancel").hidden = !x;
  $("sf-password").placeholder = x ? "Only to change the address or user, or to sign in again" : "Empty if the user has none (Emby, Jellyfin)";
  $("sf-note").textContent = "";
  if (x) { $("sf-kind").value = x.kind; $("sf-name").value = x.name; $("sf-url").value = x.url; $("sf-user").value = x.user; $("server-add").open = true; $("sf-name").focus(); }
}
$("sf-cancel").addEventListener("click", () => { editServer(null); $("server-add").open = false; });
$("sf-test").addEventListener("click", async () => {
  $("sf-note").textContent = "Asking…";
  try {
    const r = await api("api/servers/test", {method: "POST", body: JSON.stringify(serverFields())});
    $("sf-note").textContent = `${r.type || "It"} ${r.version || ""} answers at ${r.url} and takes the ${r.user ? `key, as ${r.user}` : "login"}: ${r.libraries.length ? r.libraries.map((l) => l.name).join(", ") : "no music libraries"}.`;
  } catch (err) { $("sf-note").textContent = err.message; if (/^This server signs in with an API key/.test(err.message)) keyMode(true); }
});
$("server-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("sf-add").disabled = true; $("sf-note").textContent = "Asking the server…";
  try {
    if (editing) {
      await api(`api/servers/${encodeURIComponent(editing)}`, {method: "POST", body: JSON.stringify(serverFields())});
      editServer(null); $("server-add").open = false; banner(null); serversDrawn = ""; void statusLoop();
      return;
    }
    const added = await api("api/servers", {method: "POST", body: JSON.stringify(serverFields())});
    $("server-form").reset(); keyMode(false); $("sf-note").textContent = ""; $("server-add").open = false; banner(null);
    // Next: which of its libraries to analyse.
    chooseServer(added.id); location.hash = "#libraries";
  } catch (err) { $("sf-note").textContent = err.message; if (/^This server signs in with an API key/.test(err.message)) keyMode(true); }
  finally { $("sf-add").disabled = false; }
});

// ---- the connections, in one button and its menu ----
// [state, name, detail]: "ok", "off" (not in use, nothing to do), "wait" (works, but worth a look)
// or "bad" (doesn't work).
function statusRows(s) {
  const cn = s.connections || {};
  const where = s.model_loaded ? (s.device_name && s.device_name !== "CPU" ? "GPU " + s.device_name : "CPU") + (s.float16 && s.device !== "cpu" ? ", half precision" : "") : (s.device === "cpu" ? "CPU" : "the GPU if there is one");
  const servers = (s.servers || []).map((x) => ["ok", x.name, `${x.url} · ${num(x.songs)} songs${x.default && s.servers.length > 1 ? " · default" : ""}`]);
  return [
    ...(servers.length ? servers : [["bad", "Music server", "None yet: add one under Settings"]]),
    [s.model_loaded ? (s.device_note ? "wait" : "ok") : "off", `Beat This! ${s.model}`, s.model_loaded ? `On the ${where}` + (s.model_load_seconds ? `, loaded in ${fmt(s.model_load_seconds)} s` : "") + (s.device_note ? `. ${s.device_note}` : "") : `Not loaded: loads with the first song, on ${where}`],
    [(s.styles || {}).available ? "ok" : "wait", "Style model", (s.styles || {}).available ? "Gives each song its genres from its sound" : "Not in this image: genres are the songs' tags"],
    ["ok", "The Siansa app", cn.api_key ? "Connects with BEATS_API_KEY" : cn.password ? "Connects with this page's password" : "Connects without a key"],
    s.log_level === "debug" ? ["off", "Debug details on", "The log says every step: turn it off under Settings › Maintenance when you're done"] : null,
  ].filter(Boolean);
}
function drawStatus(s) {
  drawLogLevel(s.log_level);
  drawHelpImprove(s.help_improve);
  const rows = statusRows(s), rank = {off: 0, ok: 0, wait: 1, bad: 2};
  const worst = rows.reduce((w, r) => rank[r[0]] > rank[w] ? r[0] : w, "ok");
  const off = rows.filter((r) => r[0] === "wait" || r[0] === "bad");
  $("status-dot").className = "dot " + worst;
  $("status-label").textContent = worst === "bad" ? `${off.filter((r) => r[0] === "bad")[0][1]} isn't working` : off.length ? `${off.length} to look at` : "All working";
  $("status-button").title = rows.map((r) => `${r[1]}: ${r[2]}`).join("\n");
  $("status-rows").innerHTML = rows.map(([st, name, detail]) => `<div class="status-row"><span class="dot ${st}"></span><span class="name">${esc(name)}</span><span class="detail">${esc(detail)}</span></div>`).join("");
  $("status-version").textContent = `Siansa Beats ${s.version}`;
  $("sign-out").hidden = !(s.connections || {}).password;
  $("header-version").textContent = s.version || "";
}
$("sign-out").addEventListener("click", async () => {
  signingOut = true;
  try { await fetch("api/signout", {method: "POST"}); } catch (e) { /* signed out all the same once the page reloads */ }
  location.reload();
});
function statusMenu(open) {
  $("status-panel").hidden = !open;
  $("status-button").setAttribute("aria-expanded", String(open));
}
$("status-button").addEventListener("click", (e) => { e.stopPropagation(); statusMenu($("status-panel").hidden); });
$("status-panel").addEventListener("click", (e) => { if (e.target.closest("a")) statusMenu(false); else e.stopPropagation(); });
document.addEventListener("click", () => statusMenu(false));
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("status-panel").hidden) { statusMenu(false); $("status-button").focus(); } });

