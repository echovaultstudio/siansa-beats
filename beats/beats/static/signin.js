"use strict";
const form = document.getElementById("form"), note = document.getElementById("note"), go = document.getElementById("go");
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  go.disabled = true; note.textContent = "";
  try {
    const r = await fetch("api/signin", {method: "POST", headers: {"Content-Type": "application/json"},
                                         body: JSON.stringify({password: document.getElementById("password").value})});
    if (r.ok) { location.reload(); return; }
    const body = await r.json().catch(() => ({}));
    note.textContent = body.error || "That didn't work.";
  } catch (err) { note.textContent = "The service doesn't answer."; }
  go.disabled = false; document.getElementById("password").select();
});
