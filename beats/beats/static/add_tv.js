"use strict";
// The device's claim code, public key and name are in the address: none of them is a secret, and the key it gets is
// encrypted to its public key, so only it can open it (0.97).
const query = new URLSearchParams(location.search);
const phone = query.get("kind") === "phone";
const device = phone ? "phone" : "TV";
// The public key is only ever letters, digits and base64's few signs: anything else isn't a key and is never sent on.
const code = query.get("code") || "", pk = /^[A-Za-z0-9_+\/=-]{40,200}$/.test(query.get("pk") || "") ? query.get("pk") : "", name = query.get("name") || (phone ? "Siansa" : "Siansa TV");
const note = document.getElementById("note"), go = document.getElementById("go");
document.getElementById("name").textContent = name;
document.getElementById("where").textContent = phone ? "Siansa on your phone" : "the TV";
go.textContent = `Add this ${device}`;
document.title = `Add a ${device} · Siansa Beats`;
if (!code || !pk) {
  go.disabled = true;
  note.textContent = phone ? "This isn't Siansa's link. In Siansa, open Settings › Services › Siansa Beats and tap Add this phone."
                           : "This isn't a Siansa TV's code. Open Settings › Siansa Beats on the TV and scan the code it shows.";
} else {
  // The six digits the device shows too: a request changed on the way wouldn't match.
  // Sent in the request's body, as it is to api/tv/add: nothing from this page's address goes into an address (0.99).
  fetch("api/tv/check", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({pk})}).then((r) => r.ok ? r.json() : null).then((r) => {
    if (!r) return;
    document.getElementById("check").textContent = r.check;
    document.getElementById("check-line").hidden = false;
  }).catch(() => {});
}
go.addEventListener("click", async () => {
  go.disabled = true; note.className = ""; note.textContent = "Adding…";
  try {
    const r = await fetch("api/tv/add", {method: "POST", headers: {"Content-Type": "application/json"},
                                         body: JSON.stringify({code, name, pk, kind: phone ? "phone" : "tv"})});
    const answer = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(answer.error || "Siansa Beats answered " + r.status);
    history.replaceState(null, "", location.pathname);
    note.className = "ok";
    note.textContent = phone ? "Added. Go back to Siansa: it picks up its key in a few seconds."
                             : "Added. The TV picks up its key in a few seconds and says so; it has a switch there for each thing Siansa Beats does.";
    go.textContent = "Added";
  } catch (e) {
    note.textContent = e.message;
    go.disabled = false;
  }
});
