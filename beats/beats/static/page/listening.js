// ---- listening ----
// A listener's history: this month, how they listen over all of it (My profile), and any month or year (the Time
// machine). The days and hours are this browser's clock's.
const tm = {user: null, year: null, month: null, picked: false, data: null, now: null, profile: null, timer: null, graph: "when", lines: "plays", drawn: {}};
const TM_ZONE = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { return ""; } })();
const TM_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// A month, a year or all time (both null), named as Siansa Beats names it, before its answer comes.
const tmLabel = (year, month) => !year ? "All time" : !month ? String(year) : new Date(year, month - 1).toLocaleDateString("en", {month: "long", year: "numeric"});
function tmHours(seconds) { const h = seconds / 3600; return h >= 100 ? num(Math.round(h)) : h >= 10 ? h.toFixed(0) : h.toFixed(1); }
function tmBars(id, points, pick) {
  const most = Math.max(1, ...points.map((p) => p.listens));
  $(id).innerHTML = points.map((p, i) => {
    const tag = pick && p.listens ? "button" : "div";
    return `<${tag} class="col${p.listens ? "" : " none"}" ${tag === "button" ? `type="button" data-i="${i}"` : ""} title="${esc(p.title || p.label)}: ${num(p.listens)} listens">` +
      `<i style="height:${p.listens ? Math.max(3, Math.round(p.listens / most * 100)) : 0}%"></i><span>${esc(p.short ?? p.label)}</span></${tag}>`;
  }).join("");
  if (pick) $(id).querySelectorAll("button.col").forEach((b) => b.addEventListener("click", () => pick(points[+b.dataset.i])));
}
// A picture's place: the cover ("cover") or the artist's picture ("artist") of the song `song` here, over a tile in the
// name's own colour with its first letters, which stays when there's no picture (music that isn't on the server).
function artUrl(kind, song, size) { return `api/art/${kind}/${encodeURIComponent(song)}?size=${size}`; }
function art(kind, song, name, size, cls, by) {
  let h = 0;  // the tile's colour: the name's and its artist's, so two artists' "Greatest Hits" differ
  for (const c of String(name || "") + String(by || "")) h = (h * 31 + c.codePointAt(0)) % 360;
  const letters = String(name || "?").replace(/[^\p{L}\p{N} ]/gu, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => [...w][0]).join("").toUpperCase() || "♪";
  return `<span class="art ${cls || ""}" style="--h:${h}" aria-hidden="true"><span>${esc(letters)}</span>` +
    (song ? `<img loading="lazy" decoding="async" alt="" src="${esc(artUrl(kind, song, size))}" data-miss="remove">` : "") + "</span>";
}
const TM_KINDS = {
  artists: {one: "Top artist", title: (r) => r.artist, under: () => "", pic: (r, size, cls) => art("artist", r.face, r.artist, size, cls), round: true},
  albums: {one: "Top album", title: (r) => r.album, under: (r) => r.artist, pic: (r, size, cls) => art("cover", r.cover, r.album, size, cls, r.artist)},
  songs: {one: "Top song", title: (r) => r.title, under: (r) => r.artist, pic: (r, size, cls) => art("cover", r.cover, r.title, size, cls, r.artist)},
};
// ---- Listening's charts (0.59) ----
// Small SVG charts drawn at their card's width (and again when it changes), each with what's under the pointer in a
// tip. Colours: --c1…--c8, in that order, checked for colour blindness in light and dark; words stay in text colours.
const LX = {charts: new Map()};
const lxC = (i) => `var(--c${i % 8 + 1})`;
const lxObserver = typeof ResizeObserver === "function" ? new ResizeObserver((entries) => {
  for (const e of entries) {
    const draw = LX.charts.get(e.target), w = Math.round(e.contentRect.width);
    if (draw && w && w !== e.target.lxWidth) { e.target.lxWidth = w; draw(e.target, w); }
  }
}) : null;
function lxChart(id, draw) {
  const el = typeof id === "string" ? $(id) : id;
  if (!LX.charts.has(el) && lxObserver) lxObserver.observe(el);
  LX.charts.set(el, draw);
  const w = el.clientWidth;
  if (w) { el.lxWidth = w; draw(el, w); }
}
function lxEmpty(id, text) { const el = $(id); LX.charts.delete(el); el.innerHTML = `<div class="empty">${esc(text)}</div>`; }
// The tip: any element with data-tip shows it (HTML made here, its names escaped), by the pointer or a touch.
const lxTip = document.createElement("div");
lxTip.className = "lx-tip"; lxTip.hidden = true; lxTip.setAttribute("role", "tooltip");
document.body.append(lxTip);
function lxTipAt(e) {
  const t = e.target.closest && e.target.closest("[data-tip]");
  if (!t) { lxTip.hidden = true; return; }
  if (lxTip.lxFor !== t) { lxTip.innerHTML = t.dataset.tip; lxTip.lxFor = t; }
  lxTip.hidden = false;
  const r = lxTip.getBoundingClientRect(), x = e.clientX + 14, y = e.clientY - r.height - 12;
  lxTip.style.left = Math.max(8, x + r.width > innerWidth - 8 ? e.clientX - r.width - 14 : x) + "px";
  lxTip.style.top = Math.max(8, y) + "px";
}
document.addEventListener("pointermove", lxTipAt);
document.addEventListener("pointerdown", lxTipAt);
addEventListener("scroll", () => { lxTip.hidden = true; }, {passive: true});
const lxTipHtml = (title, lines) => `<b>${esc(title)}</b>` + lines.map((l) => `<span>${l.c ? `<i style="--c:${l.c}"></i>` : ""}${esc(l.text)}</span>`).join("");
const lxPlays = (n) => `${num(n)} ${n === 1 ? "play" : "plays"}`;
// A bar's shape: rounded at its top only (4 px), standing on the baseline.
function lxBar(x, base, w, top) {
  const r = Math.min(4, w / 2, Math.max(0, base - top));
  return `M${x},${base}V${top + r}Q${x},${top} ${x + r},${top}H${x + w - r}Q${x + w},${top} ${x + w},${top + r}V${base}Z`;
}
// A line through points, smooth (Catmull-Rom as Bézier curves).
function lxSmooth(pts) {
  if (pts.length < 3) return "M" + pts.map((p) => p.map((v) => v.toFixed(1)).join(",")).join("L");
  let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
    d += `C${(p1[0] + (p2[0] - p0[0]) / 6).toFixed(1)},${(p1[1] + (p2[1] - p0[1]) / 6).toFixed(1)} ${(p2[0] - (p3[0] - p1[0]) / 6).toFixed(1)},${(p2[1] - (p3[1] - p1[1]) / 6).toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
  }
  return d;
}
// A round number for the top grid line.
function lxNice(most) { const p = 10 ** Math.floor(Math.log10(Math.max(1, most))), f = most / p; return ([1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((x) => f <= x) || 10) * p; }
function lxGrid(w, h, padT, padB, top, left) {
  return [0, 0.5, 1].map((f) => { const y = Math.round(padT + (h - padT - padB) * (1 - f)) + 0.5;
    return `<line class="grid" x1="${left}" x2="${w}" y1="${y}" y2="${y}"/>` + (f && Number.isInteger(top * f) ? `<text x="0" y="${y + 4}">${num(top * f)}</text>` : ""); }).join("");
}

// Bars, one colour, with the same bars of the time before as a dashed line when there are some (o.compare).
// o: {points: [{label, short?, value, tip?}], colour, compare?, compareName?, pick?, height?}
function lxBars(id, o) {
  if (!o.points.length || !o.points.some((p) => p.value) && !(o.compare || []).some(Boolean)) { lxEmpty(id, o.empty || "Nothing here yet."); return; }
  lxChart(id, (el, w) => {
    const h = o.height || 190, padT = 8, padB = 22, n = o.points.length;
    const top = lxNice(Math.max(1, ...o.points.map((p) => p.value), ...(o.compare || [0])));
    const left = String(num(top)).length * 7 + 8, inner = w - left, step = inner / n, bw = Math.max(2, Math.min(24, step * 0.66));
    const y = (v) => padT + (h - padT - padB) * (1 - v / top), base = h - padB;
    const room = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(inner / 34))));
    let s = lxGrid(w, h, padT, padB, top, left);
    o.points.forEach((p, i) => {
      const cx = left + step * i + step / 2, before = o.compare ? o.compare[i] : null;
      const tip = lxTipHtml(p.title || p.label, [{c: o.colour, text: lxPlays(p.value)}, ...(before != null ? [{text: `${o.compareName}: ${num(before)}`}] : []), ...(p.tip ? [{text: p.tip}] : [])]);
      s += `<g class="col${o.pick && p.value ? " pick" : ""}" data-i="${i}" data-tip="${esc(tip)}"><rect class="hit" x="${left + step * i}" y="0" width="${step}" height="${h}"/>` +
        (p.value ? `<path class="mk" fill="${o.colour}" d="${lxBar(cx - bw / 2, base, bw, Math.min(base - 2, y(p.value)))}"/>` : "") + "</g>";
      const label = p.short ?? p.label;
      if (label !== "" && i % room === 0) s += `<text x="${cx}" y="${h - 6}" text-anchor="middle">${esc(label)}</text>`;
    });
    if (o.compare) {
      const pts = o.compare.map((v, i) => [left + step * i + step / 2, y(v || 0)]).slice(0, n);
      s += `<path d="M${pts.map((p) => p.map((v) => v.toFixed(1)).join(",")).join("L")}" fill="none" stroke="var(--faint)" stroke-width="2" stroke-dasharray="4 4" stroke-linejoin="round" pointer-events="none"/>`;
    }
    el.innerHTML = `<svg width="${w}" height="${h}" role="img" aria-label="${esc(o.label || "")}">${s}</svg>`;
    el.onclick = o.pick ? (e) => { const g = e.target.closest(".col.pick"); if (g) o.pick(o.points[+g.dataset.i]); } : null;
  });
}

// Lines, one per series (o.series: [{name, colour, values}]), against o.labels; the first few named at their end.
function lxLines(id, o) {
  const n = o.labels.length;
  if (!o.series.length || n < 2) { lxEmpty(id, "A second month of listening draws this."); return; }
  lxChart(id, (el, w) => {
    const narrow = w < 520, h = narrow ? 230 : 280, padT = 10, padB = 22, padR = narrow ? 8 : 132;
    const top = o.share ? 100 : lxNice(Math.max(1, ...o.series.flatMap((s) => s.values)));
    const left = (o.share ? 4 : String(num(top)).length) * 7 + 8, inner = w - left - padR;
    const x = (i) => left + inner * i / (n - 1), y = (v) => padT + (h - padT - padB) * (1 - v / top);
    let s = lxGrid(w - padR, h, padT, padB, top, left).replace(/<text x="0" y="([\d.]+)">([\d,.\s]+)<\/text>/g, (m, yy, v) => `<text x="0" y="${yy}">${v}${o.share ? "%" : ""}</text>`);
    const room = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(inner / 56))));
    o.labels.forEach((l, i) => { if (i % room === 0 || i === n - 1 && n % room === 1) s += `<text x="${x(i)}" y="${h - 6}" text-anchor="middle">${esc(l)}</text>`; });
    o.series.slice().reverse().forEach((sr) => {
      s += `<path d="${lxSmooth(sr.values.map((v, i) => [x(i), y(v)]))}" fill="none" stroke="${sr.colour}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
      s += `<circle cx="${x(n - 1)}" cy="${y(sr.values[n - 1])}" r="4" fill="${sr.colour}" stroke="var(--raised)" stroke-width="2"/>`;
    });
    if (!narrow) {  // the end labels: the first five, moved apart where they'd touch
      const ends = o.series.slice(0, 5).map((sr) => ({sr, y: y(sr.values[n - 1])})).sort((a, b) => a.y - b.y);
      for (let i = 1; i < ends.length; i++) ends[i].y = Math.max(ends[i].y, ends[i - 1].y + 15);
      ends.forEach((e) => { const name = e.sr.name.length > 17 ? e.sr.name.slice(0, 16) + "…" : e.sr.name;
        s += `<text class="mid" x="${x(n - 1) + 10}" y="${e.y + 4}">${esc(name)}</text>`; });
    }
    const step = inner / (n - 1);
    o.labels.forEach((l, i) => {
      const rows = o.series.map((sr) => ({c: sr.colour, v: sr.values[i], text: `${sr.name}: ${o.share ? sr.values[i].toFixed(1) + " %" : num(sr.values[i])}`})).sort((a, b) => b.v - a.v);
      s += `<g class="col" data-tip="${esc(lxTipHtml(o.tipTitle ? o.tipTitle(i) : l, rows))}"><line class="x" x1="${x(i)}" x2="${x(i)}" y1="${padT}" y2="${h - padB}"/>` +
        `<rect class="hit" x="${x(i) - step / 2}" y="0" width="${step}" height="${h - padB}" style="fill:transparent"/></g>`;
    });
    el.innerHTML = `<svg width="${w}" height="${h}" role="img" aria-label="${esc(o.label || "")}">${s}</svg>`;
  });
}

// A listening clock: the day's 24 hours round a dial, each hour's bar as long as its listens.
function lxClock(id, hours, colour) {
  if (!hours.some(Boolean)) { lxEmpty(id, "Nothing here yet."); return; }
  lxChart(id, (el, w) => {
    const size = Math.min(w, 280), c = size / 2, r0 = size * 0.2, r1 = size / 2 - 20, most = Math.max(...hours);
    const at = (r, a) => [c + r * Math.cos(a), c + r * Math.sin(a)].map((v) => v.toFixed(1)).join(",");
    let s = `<circle cx="${c}" cy="${c}" r="${r1}" fill="none" class="grid"/><circle cx="${c}" cy="${c}" r="${(r0 + r1) / 2}" fill="none" class="grid" stroke-dasharray="2 4"/>`;
    hours.forEach((v, hr) => {
      const a0 = (hr / 24) * 2 * Math.PI - Math.PI / 2 + 0.025, a1 = ((hr + 1) / 24) * 2 * Math.PI - Math.PI / 2 - 0.025;
      const r = v ? r0 + Math.max(3, (r1 - r0) * v / most) : r0 + 1;
      const tip = lxTipHtml(`${String(hr).padStart(2, "0")}:00–${String((hr + 1) % 24).padStart(2, "0")}:00`, [{c: colour, text: lxPlays(v)}]);
      s += `<g data-tip="${esc(tip)}"><path class="hit" d="M${at(r0, a0)}L${at(r1, a0)}A${r1},${r1} 0 0 1 ${at(r1, a1)}L${at(r0, a1)}A${r0},${r0} 0 0 0 ${at(r0, a0)}Z"/>` +
        `<path class="mk" fill="${v ? colour : "var(--line)"}" d="M${at(r0, a0)}L${at(r, a0)}A${r},${r} 0 0 1 ${at(r, a1)}L${at(r0, a1)}A${r0},${r0} 0 0 0 ${at(r0, a0)}Z"/></g>`;
    });
    [0, 6, 12, 18].forEach((hr) => { const a = (hr / 24) * 2 * Math.PI - Math.PI / 2, p = at(r1 + 11, a).split(",");
      s += `<text x="${p[0]}" y="${+p[1] + 4}" text-anchor="middle">${String(hr).padStart(2, "0")}</text>`; });
    const peak = hours.indexOf(most);
    s += `<text class="strong" x="${c}" y="${c - 2}" text-anchor="middle">${String(peak).padStart(2, "0")}:00</text><text x="${c}" y="${c + 13}" text-anchor="middle">busiest</text>`;
    el.innerHTML = `<svg width="${w}" height="${size}" viewBox="${(size - w) / 2} 0 ${w} ${size}" role="img" aria-label="Listens by hour">${s}</svg>`;
  });
}

// When: the days of the week by the hours, darker for more (one colour, light to strong).
function lxHeat(id, grid, colour) {
  const most = Math.max(0, ...grid.flat());
  if (!most) { lxEmpty(id, "Nothing here yet."); return; }
  const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], long = ["Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays"];
  lxChart(id, (el, w) => {
    const left = 34, top = 16, cell = Math.max(8, Math.floor((w - left) / 24)), h = top + cell * 7;
    let s = "";
    for (let hr = 0; hr < 24; hr += w < 520 ? 6 : 3) s += `<text x="${left + hr * cell + cell / 2}" y="11" text-anchor="middle">${String(hr).padStart(2, "0")}</text>`;
    grid.forEach((row, d) => {
      s += `<text x="0" y="${top + d * cell + cell / 2 + 4}">${days[d]}</text>`;
      row.forEach((v, hr) => {
        const step = v ? Math.ceil(v / most * 5) : 0;  // five steps, so the eye can tell them apart
        const fill = step ? `color-mix(in srgb, ${colour} ${[0, 22, 40, 58, 78, 100][step]}%, var(--raised-2))` : "var(--raised-2)";
        const tip = lxTipHtml(`${long[d]}, ${String(hr).padStart(2, "0")}:00`, [{c: colour, text: lxPlays(v)}]);
        s += `<rect x="${left + hr * cell + 1}" y="${top + d * cell + 1}" width="${cell - 2}" height="${cell - 2}" rx="2" fill="${fill}" data-tip="${esc(tip)}"/>`;
      });
    });
    el.innerHTML = `<svg width="${w}" height="${h}" role="img" aria-label="Listens by weekday and hour">${s}</svg>`;
  });
}

// The fingerprint: five habits round a web, the last twelve months over the twelve before.
function lxRadar(id, f) {
  if (!f || !f.recent) { lxEmpty(id, "Listen for a while and this fills in."); return; }
  lxChart(id, (el, w) => {
    const size = Math.min(w, 300), c = size / 2, r = size / 2 - 44, n = f.axes.length;
    const at = (v, i) => { const a = -Math.PI / 2 + 2 * Math.PI * i / n; return [c + r * v / 100 * Math.cos(a), c + r * v / 100 * Math.sin(a)]; };
    let s = [25, 50, 75, 100].map((v) => `<polygon class="grid" fill="none" points="${f.axes.map((_, i) => at(v, i).join(",")).join(" ")}"/>`).join("");
    f.axes.forEach((name, i) => { const [x, y] = at(100, i), [lx, ly] = at(124, i);
      s += `<line class="grid" x1="${c}" y1="${c}" x2="${x}" y2="${y}"/><text class="mid" x="${lx}" y="${ly + 4}" text-anchor="${Math.abs(lx - c) < 8 ? "middle" : lx > c ? "start" : "end"}">${esc(name)}</text>`; });
    const shape = (vals, colour, dash) => `<polygon points="${vals.map((v, i) => at(v, i).join(",")).join(" ")}" fill="${dash ? "none" : `color-mix(in srgb, ${colour} 16%, transparent)`}" stroke="${colour}" stroke-width="2" stroke-linejoin="round"${dash ? ' stroke-dasharray="5 4"' : ""}/>`;
    if (f.before) s += shape(f.before, "var(--c2)", true);
    s += shape(f.recent, "var(--c1)", false);
    f.recent.forEach((v, i) => { const [x, y] = at(v, i);
      const tip = lxTipHtml(f.axes[i], [{c: "var(--c1)", text: `Last 12 months: ${Math.round(v)}`}, ...(f.before ? [{c: "var(--c2)", text: `The 12 before: ${Math.round(f.before[i])}`}] : [])]);
      s += `<circle cx="${x}" cy="${y}" r="4" fill="var(--c1)" stroke="var(--raised)" stroke-width="2"/><circle cx="${x}" cy="${y}" r="14" fill="transparent" data-tip="${esc(tip)}"/>`; });
    el.innerHTML = `<svg width="${w}" height="${size}" viewBox="${(size - w) / 2} 0 ${w} ${size}" role="img" aria-label="Listening fingerprint">${s}</svg>`;
  });
}

// Bubbles: the artists as circles as big as their plays, packed round the middle; o.colour(artist) for each.
function lxBubbles(id, items, colour) {
  if (!items.length) { lxEmpty(id, "Nothing here yet."); return; }
  lxChart(id, (el, w) => {
    const h = w < 520 ? 360 : 400, most = items[0].listens, big = Math.min(w, h) * 0.17;
    const placed = [];
    items.forEach((it) => {  // round the middle, inside the card; one that doesn't fit is left out (the smallest)
      const r = Math.max(7, big * Math.sqrt(it.listens / most));
      for (let t = 0; t < 400; t += 0.1) {
        const x = w / 2 + 3 * t * Math.cos(t * 2.2) * (w / h), y = h / 2 + 3 * t * Math.sin(t * 2.2);
        if (x - r < 2 || x + r > w - 2 || y - r < 2 || y + r > h - 2) continue;
        if (!placed.some((p) => Math.hypot(p.x - x, p.y - y) < p.r + r + 3)) { placed.push({...it, x, y, r}); break; }
      }
    });
    const s = placed.map((p) => {
      const c = colour(p.artist), chars = Math.floor(p.r * 2 / 7.2), name = p.artist.length > chars ? p.artist.slice(0, Math.max(1, chars - 1)) + "…" : p.artist;
      return `<g data-artist="${esc(p.artist)}" data-tip="${esc(lxTipHtml(p.artist, [{c, text: lxPlays(p.listens)}]))}">` +
        `<circle class="mk" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${p.r.toFixed(1)}" fill="color-mix(in srgb, ${c} 26%, var(--raised))" stroke="${c}" stroke-width="2"/>` +
        (p.r >= 20 ? `<text class="${p.r >= 34 ? "strong" : "mid"}" x="${p.x.toFixed(1)}" y="${(p.y + (p.r >= 34 ? 0 : 4)).toFixed(1)}" text-anchor="middle" pointer-events="none">${esc(name)}</text>` : "") +
        (p.r >= 34 ? `<text x="${p.x.toFixed(1)}" y="${(p.y + 15).toFixed(1)}" text-anchor="middle" pointer-events="none">${num(p.listens)}</text>` : "") + "</g>";
    }).join("");
    el.innerHTML = `<svg width="${w}" height="${h}" role="img" aria-label="Top artists by plays">${s}</svg>`;
  });
}

// A stream: each genre's listens month by month, stacked round a middle line (the thicker, the more).
function lxStream(id, o) {
  const n = o.labels.length;
  if (n < 2 || !o.series.length) { lxEmpty(id, o.empty || "A second month of listening draws this."); return; }
  lxChart(id, (el, w) => {
    const h = w < 520 ? 220 : 260, padB = 22, padT = 6, totals = o.labels.map((_, i) => o.series.reduce((a, s) => a + s.values[i], 0));
    const most = Math.max(1, ...totals), x = (i) => w * i / (n - 1), scale = (h - padT - padB) / most, mid = padT + (h - padT - padB) / 2;
    let below = totals.map((t) => mid - t * scale / 2), s = "";
    o.series.forEach((sr) => {
      const topEdge = sr.values.map((v, i) => [x(i), below[i]]), bottom = sr.values.map((v, i) => [x(i), below[i] + v * scale]);
      s += `<path d="${lxSmooth(topEdge)}L${lxSmooth(bottom.slice().reverse()).slice(1)}Z" fill="${sr.colour}" stroke="var(--raised)" stroke-width="1"/>`;
      below = bottom.map((p) => p[1]);
    });
    const room = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(w / 64))));
    o.labels.forEach((l, i) => {
      if (i % room === 0) s += `<text x="${Math.min(w - 20, Math.max(20, x(i)))}" y="${h - 6}" text-anchor="middle">${esc(l)}</text>`;
      const rows = o.series.map((sr) => ({c: sr.colour, v: sr.values[i], text: `${sr.name}: ${num(sr.values[i])}`})).filter((r) => r.v).sort((a, b) => b.v - a.v);
      s += `<g class="col" data-tip="${esc(lxTipHtml(l, rows.length ? rows : [{text: "No genres known"}]))}"><line class="x" x1="${x(i)}" x2="${x(i)}" y1="${padT}" y2="${h - padB}"/>` +
        `<rect x="${x(i) - w / (n - 1) / 2}" y="0" width="${w / (n - 1)}" height="${h - padB}" fill="transparent"/></g>`;
    });
    el.innerHTML = `<svg width="${w}" height="${h}" role="img" aria-label="Genres over time">${s}</svg>`;
  });
}

// Names with a bar each (genres), in one colour.
function lxRows(id, rows, colour, unit) {
  LX.charts.delete($(id));
  const most = Math.max(1, ...rows.map((r) => r.value));
  $(id).innerHTML = rows.length ? `<div class="lx-rows">` + rows.map((r) => `<div class="lx-row" style="--c:${colour}" data-tip="${esc(lxTipHtml(r.name, [{c: colour, text: lxPlays(r.value)}, ...(r.share != null ? [{text: `${r.share} % of ${unit}`}] : [])]))}">` +
    `<span class="nm">${esc(r.name)}${r.sub ? `<small>${esc(r.sub)}</small>` : ""}</span><span class="mk"><i style="width:${Math.max(2, r.value / most * 100).toFixed(1)}%"></i></span><span class="v">${num(r.value)}</span></div>`).join("") + "</div>"
    : '<p class="note">No genres known for this music yet: they come with the analysis.</p>';
}
// A ring as full as a share (0 to 1).
function lxRing(share, colour, label) {
  const r = 38, c = 2 * Math.PI * r, f = Math.max(0, Math.min(1, share));
  return `<svg viewBox="0 0 96 96" role="img" aria-label="${esc(label)}"><circle cx="48" cy="48" r="${r}" fill="none" stroke="color-mix(in srgb, ${colour} 16%, transparent)" stroke-width="10"/>` +
    (f ? `<circle cx="48" cy="48" r="${r}" fill="none" stroke="${colour}" stroke-width="10" stroke-linecap="round" stroke-dasharray="${(c * f).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 48 48)"/>` : "") +
    `<text class="big" x="48" y="55" text-anchor="middle" font-size="20">${Math.round(f * 100)}%</text></svg>`;
}
// A small row of bars in a number's box.
function lxSpark(values, colour) {
  const most = Math.max(1, ...values), n = values.length, w = 100, h = 26, step = w / n, bw = Math.max(1, step * 0.66);
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">` + values.map((v, i) => v ?
    `<rect x="${(i * step + (step - bw) / 2).toFixed(2)}" y="${(h - Math.max(1.5, v / most * h)).toFixed(2)}" width="${bw.toFixed(2)}" height="${Math.max(1.5, v / most * h).toFixed(2)}" rx="${Math.min(1.5, bw / 2).toFixed(2)}" fill="${colour}"/>` :
    `<rect x="${(i * step + (step - bw) / 2).toFixed(2)}" y="${h - 1}" width="${bw.toFixed(2)}" height="1" fill="var(--line-strong)"/>`).join("") + "</svg>";
}

// A top list: its number one with a small picture, then the next ones (four on a phone, nine elsewhere) with a bar.
function lxTop(id, kind, rows, colour) {
  const k = TM_KINDS[kind], el = $(id);
  if (!rows.length) { el.innerHTML = '<p class="note">Nothing in this time.</p>'; return; }
  const first = rows[0], most = first.listens, under = k.under(first), cls = k.round ? "round" : "";
  el.innerHTML = `<div class="lx-lead" style="--c:${colour}" data-artist="${esc(first.artist)}" tabindex="0" title="${esc(first.artist)}'s page">${k.pic(first, 300, cls)}` +
    `<div class="t"><small>Number one</small><b>${esc(k.title(first))}</b><span>${under ? esc(under) + " · " : ""}${lxPlays(first.listens)}</span></div></div>` +
    `<ol class="lx-list" style="--c:${colour}">` + rows.slice(1, 10).map((r, i) => `<li data-artist="${esc(r.artist)}" tabindex="0" title="${esc(r.artist)}'s page">` +
      `<span class="rk">${i + 2}</span>${k.pic(r, 96, cls)}<div class="t"><b>${esc(k.title(r))}</b>${k.under(r) ? `<span>${esc(k.under(r))}</span>` : ""}` +
      `<u><i style="width:${(r.listens / most * 100).toFixed(1)}%"></i></u></div><span class="n">${num(r.listens)}</span></li>`).join("") + "</ol>" +
    (rows.length > 5 ? `<button type="button" class="lx-more">Show top ${Math.min(10, rows.length)}</button>` : "");
  const more = el.querySelector(".lx-more");
  if (more) more.addEventListener("click", () => {
    const open = el.querySelector(".lx-list").classList.toggle("open");
    more.textContent = open ? "Show top 5" : `Show top ${Math.min(10, rows.length)}`;
  });
}
// The boxes of numbers: {c: colour, k: what, v: the number, s: under it (HTML made here), spark?, name?}.
function lxStats(id, boxes) {
  $(id).innerHTML = boxes.map((b) => `<div class="lx-stat" style="--c:${b.c}"><div class="k"><i></i>${esc(b.k)}</div>` +
    `<div class="v${b.name ? " name" : ""}"${b.name ? ` title="${esc(b.v)}"` : ""}>${b.name ? esc(b.v) : b.v}</div><div class="s">${b.s || "&nbsp;"}</div>${b.spark || ""}</div>`).join("");
}
// "▲ 12% vs Oct": a number beside the same of the time before.
function lxVs(now, before, than) {
  if (before == null) return "";
  if (!before) return now ? `none ${esc(than.replace(/^vs /, "in "))}` : "";
  const p = Math.round((now - before) / before * 100);
  return p === 0 ? `the same as ${esc(than.replace(/^vs /, ""))}` : `<b>${p > 0 ? "▲" : "▼"} ${Math.abs(p)}%</b> ${esc(than)}`;
}
const lxShare = (n, of) => of ? Math.round(n / of * 100) : 0;
const TM_LONG_DAYS = {Mon: "Mondays", Tue: "Tuesdays", Wed: "Wednesdays", Thu: "Thursdays", Fri: "Fridays", Sat: "Saturdays", Sun: "Sundays"};

// One period's boxes and charts: This month (prefix "lm", still going) and the Time machine's ("lt").
function drawPeriod(p, d) {
  const t = d.totals, before = d.previous, now = new Date();
  const going = d.period.year === now.getFullYear() && d.period.month === now.getMonth() + 1;
  const name = before ? (before.month ? TM_MONTHS[before.month - 1] : String(before.year)) : "";
  const pt = before && before.totals;
  // Still going: the plays so far against the time before's by the same day; the rest beside its whole.
  const soFar = going && before ? before.points.slice(0, now.getDate()).reduce((a, b) => a + b, 0) : null;
  const whole = (k, show) => pt ? (going ? `${esc(name)}: ${show(pt[k])}` : lxVs(t[k], pt[k], `vs ${name}`)) : "";
  lxStats(p + "-stats", [
    {c: "var(--c1)", k: "Plays", v: num(t.listens), s: going && before ? lxVs(t.listens, soFar, `vs ${name} by today`) : whole("listens", num),
      spark: d.chart.points.length > 1 ? lxSpark(d.chart.points.map((x) => x.listens), "var(--c1)") : ""},
    {c: "var(--c2)", k: "Hours", v: tmHours(t.seconds), s: whole("seconds", tmHours) || (t.guessed ? `${num(t.guessed)} lengths guessed` : "of music")},
    {c: "var(--c3)", k: "Artists", v: num(t.artists), s: whole("artists", num)},
    {c: "var(--c4)", k: "Albums", v: num(t.albums), s: whole("albums", num)},
    {c: "var(--c5)", k: "Songs", v: num(t.songs), s: whole("songs", num) || "different ones"},
    {c: "var(--c7)", k: "New artists", v: num(t.new_artists), s: d.period.year ? `${Math.round((d.discovery || 0) * 100)}% of plays` : "all of them, once"},
  ]);
  ["artists", "albums", "songs"].forEach((k, i) => lxTop(`${p}-${k}`, k, d.top[k], `var(--c${3 + i})`));
  // New to you: how much of the time went to artists heard for the first time, and who they were.
  const fresh = d.new_artists || [];
  $(p + "-new").innerHTML = !d.period.year ? '<p class="note">Choose a year or a month to see who was new then.</p>' :
    `<div class="lx-ring">${lxRing(d.discovery || 0, "var(--c7)", "Share of plays of new artists")}<p class="note"><b>${num(t.new_artists)}</b> ${t.new_artists === 1 ? "artist" : "artists"} heard for the first time, ` +
    `${Math.round((d.discovery || 0) * 100)}% of the plays.</p></div>` +
    (fresh.length ? `<div class="lx-faces">${fresh.map((a) => `<span class="chip" data-artist="${esc(a.artist)}" tabindex="0" title="${lxPlays(a.listens)} since">${art("artist", a.face, a.artist, 96, "xs round")}${esc(a.artist)}</span>`).join("")}</div>` : "");
  const r = d.records, day = (iso) => new Date(iso + "T12:00:00").toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "short", year: "numeric"});
  $(p + "-records").innerHTML = [
    ["Busiest day", r.busiest_day ? `${day(r.busiest_day.date)} · ${num(r.busiest_day.listens)}` : "–"],
    ["Longest run of days", r.streak ? `${num(r.streak)} in a row` : "–"],
    ["Days with music", num(t.days)],
    ["Plays a day", r.per_day ? `${r.per_day} on days you listened` : "–"],
    ["First listen", r.first ? `${r.first.artist} – ${r.first.title}` : "–"],
  ].map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
}
function lxWhen(id, d, legend, pick) {
  const unit = d.chart.unit, before = d.previous;
  const points = d.chart.points.map((x) => ({label: x.label, value: x.listens, year: x.year, month: x.month,
    title: unit === "day" ? `${x.label} ${TM_MONTHS[d.period.month - 1]} ${d.period.year}` : unit === "month" ? `${x.label} ${d.period.year}` : x.label,
    short: unit === "day" && +x.label % 5 && +x.label !== 1 ? "" : x.label}));
  const compareName = before ? (before.month ? TM_MONTHS[before.month - 1] : String(before.year)) : "";
  lxBars(id, {points, colour: "var(--c1)", compare: before && before.totals.listens ? before.points : null, compareName, pick, label: "Plays", empty: "Nothing was played."});
  if (legend) $(legend).innerHTML = `<li style="--c:var(--c1)"><i></i>${esc(d.period.label)}</li>` + (before && before.totals.listens ? `<li class="dash"><i></i>${esc(before.label)}</li>` : "");
}
function lxWeek(id, d, note) {
  lxBars(id, {points: d.weekdays.map((w) => ({label: w.day, title: TM_LONG_DAYS[w.day], value: w.listens})), colour: "var(--c2)", height: 150, label: "Plays by weekday"});
  const top = d.weekdays.slice().sort((a, b) => b.listens - a.listens)[0];
  if (note) $(note).textContent = top && top.listens ? `Most on ${TM_LONG_DAYS[top.day]}.` : "";
}
function lxGenres(id, d, most) {
  const g = d.genres || {known: 0, styles: []};
  lxRows(id, g.styles.slice(0, most).map((s) => ({name: s.name, sub: s.family !== s.name ? s.family : "", value: s.listens, share: lxShare(s.listens, g.known)})),
    "var(--c6)", "plays with a known genre");
  if (g.known && d.totals.listens) $(id).insertAdjacentHTML("beforeend", `<p class="note">Of the ${lxShare(g.known, d.totals.listens)}% of plays whose genre Siansa Beats knows.</p>`);
}
function lxDecades(id, decades, note, total) {
  lxBars(id, {points: decades.map((x) => ({label: `${String(x.decade).slice(2)}s`, title: `The ${x.decade}s`, value: x.listens})), colour: "var(--c8)", height: 160,
    label: "Plays by decade", empty: "No years known for this music yet."});
  const known = decades.reduce((a, x) => a + x.listens, 0);
  if (note) $(note).textContent = known ? `By the year on each song: ${lxShare(known, total)}% of plays have one.` : "";
}

// ---- This month ----
function drawMonth(d) {
  drawPeriod("lm", d);
  lxWhen("lm-days", d, "lm-days-legend", null);
  $("lm-days-note").textContent = d.records.per_day ? `${d.records.per_day} plays a day you listened` : "";
  lxClock("lm-clock", d.hours, "var(--c2)");
  const peak = d.hours.indexOf(Math.max(...d.hours));
  $("lm-clock-note").textContent = d.totals.listens ? `Most around ${String(peak).padStart(2, "0")}:00.` : "";
  lxWeek("lm-week", d, "lm-week-note");
  lxGenres("lm-genres", d, 8);
  lxDecades("lm-decades", d.decades || [], "lm-decades-note", d.totals.listens);
}

// ---- My profile: all of the history ----
function drawProfile(p) {
  const t = p.totals;
  if (!t.listens) return;
  const months = p.months, busiest = months.reduce((a, m) => m.listens > a.listens ? m : a, months[0]);
  const lately = months.slice(-36), since = new Date(t.first * 1000).toLocaleDateString(undefined, {month: "long", year: "numeric"});
  const top = p.artists[0];
  lxStats("lp-stats", [
    {c: "var(--c1)", k: "Plays", v: num(t.listens), s: `since ${esc(since)}`, spark: lxSpark(months.slice(-24).map((m) => m.listens), "var(--c1)")},
    {c: "var(--c3)", k: "Artists", v: num(t.artists), s: `${(t.artists / Math.max(1, months.length)).toFixed(1)} new a month`},
    {c: "var(--c2)", k: "Months", v: num(t.months), s: `with music, of ${num(months.length)}`},
    {c: "var(--c4)", k: "A month", v: num(Math.round(t.listens / Math.max(1, t.months))), s: "plays, on average"},
    {c: "var(--c5)", k: "Busiest month", v: busiest.label, s: lxPlays(busiest.listens), name: true},
    {c: "var(--c7)", k: "Top artist", v: top ? top.artist : "–", s: top ? lxPlays(top.listens) : "", name: true},
  ]);
  // Top artists over time: each one's plays added up month by month, or their share of what the eight have.
  const colourOf = new Map(p.artists.map((a, i) => [a.artist, lxC(i)]));
  const cumulative = p.artists.map((a) => { let sum = 0; return a.months.map((v) => (sum += v)); });
  const share = tm.lines === "share";
  const values = share ? cumulative.map((c) => c.map((v, i) => { const all = cumulative.reduce((x, s) => x + s[i], 0); return all ? v / all * 100 : 0; })) : cumulative;
  lxLines("lp-lines", {labels: months.map((m) => m.label), share, label: "Top artists over time",
    series: p.artists.map((a, i) => ({name: a.artist, colour: lxC(i), values: values[i]}))});
  $("lp-lines-note").textContent = share ? "Each one's share of the plays of these eight, so far" : "Plays added up, month by month";
  $("lp-lines-legend").innerHTML = p.artists.map((a, i) => `<li style="--c:${lxC(i)}" data-artist="${esc(a.artist)}" tabindex="0"><i></i>${esc(a.artist)}</li>`).join("");
  document.querySelectorAll("[data-lines]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lines === tm.lines)));
  // The 40 most played, as bubbles: the eight above in their colours.
  lxBubbles("lp-bubbles", p.bubbles, (name) => colourOf.get(name) || "var(--faint)");
  lxRadar("lp-radar", p.fingerprint);
  const f = p.fingerprint;
  $("lp-radar-legend").innerHTML = f && f.recent ? `<li style="--c:var(--c1)"><i></i>Last 12 months</li>` + (f.before ? `<li class="dash" style="--c:var(--c2)"><i style="border-color:var(--c2)"></i>The 12 before</li>` : "") : "";
  $("lp-radar-note").textContent = f && f.recent ? "Consistency: days with music. Discovery: plays of artists new to you. Variety: how evenly plays spread over artists. " +
    "Concentration: plays of your ten most played. Replay: plays of a song heard again." : "";
  lxHeat("lp-heat", p.clock, "var(--c1)");
  let bestD = 0, bestH = 0;
  p.clock.forEach((row, dd) => row.forEach((v, h) => { if (v > p.clock[bestD][bestH]) { bestD = dd; bestH = h; } }));
  $("lp-heat-note").textContent = `Most often on ${Object.values(TM_LONG_DAYS)[bestD]} around ${String(bestH).padStart(2, "0")}:00.`;
  lxClock("lp-clock", Array.from({length: 24}, (_, h) => p.clock.reduce((a, row) => a + row[h], 0)), "var(--c2)");
  // Genres over time (the last three years at most), the six most played and the rest.
  const g = p.genres, gm = g.months.slice(-36), withOther = gm.some((m) => m.other);
  const known = gm.reduce((a, m) => a + m.counts.reduce((x, y) => x + y, 0) + m.other, 0);
  if (!known) lxEmpty("lp-stream", "Genres show here once your music has been analysed.");
  else lxStream("lp-stream", {labels: gm.map((m) => m.label), series: [...g.names.map((n, i) => ({name: n, colour: lxC(i), values: gm.map((m) => m.counts[i])})),
    ...(withOther ? [{name: "Other", colour: "var(--line-strong)", values: gm.map((m) => m.other)}] : [])]});
  $("lp-stream-note").textContent = known ? (g.months.length > 36 ? "The last three years" : "Since your first listen") : "";
  $("lp-stream-legend").innerHTML = known ? g.names.map((n, i) => `<li style="--c:${lxC(i)}" title="${esc(g.families[i])}"><i></i>${esc(n)}</li>`).join("") +
    (withOther ? `<li style="--c:var(--line-strong)"><i></i>Other</li>` : "") : "";
  lxBars("lp-discovery", {points: lately.map((m) => ({label: m.label.slice(0, 3), title: m.label, value: m.new_artists, year: m.year, month: m.month,
    short: m.month === 1 ? String(m.year) : m.label.slice(0, 3)})), colour: "var(--c7)", height: 170, label: "New artists by month", pick: (x) => tmGo(x.year, x.month)});
  const newAvg = lately.reduce((a, m) => a + m.new_artists, 0) / Math.max(1, lately.length);
  $("lp-discovery-note").textContent = `${newAvg.toFixed(1)} new artists a month${months.length > 36 ? " over the last three years" : ""}. Press a bar to open that month.`;
  lxDecades("lp-decades", p.decades, null, t.listens);
}
document.querySelectorAll("[data-lines]").forEach((b) => b.addEventListener("click", () => { tm.lines = b.dataset.lines; if (tm.profile) drawProfile(tm.profile); }));

// ---- Time machine: any year or month, its boxes, and a graph of your choice ----
const LT_GRAPHS = {when: "When", clock: "Listening clock", week: "Through the week", genres: "Genres", decades: "Music by decade"};
function drawMachine(d) {
  const all = d.all || {}, t = d.totals;
  $("lt-empty").hidden = !!t.listens || !all.listens;
  $("lt-empty").textContent = `Nothing was played in ${d.period.label}.`;
  $("lt-stats").hidden = $("lt-body").hidden = !t.listens;
  if (!t.listens) return;
  drawPeriod("lt", d);
  $("lt-picker").innerHTML = Object.entries(LT_GRAPHS).map(([k, label]) => `<button type="button" data-graph="${k}" aria-pressed="${k === tm.graph}">${label}</button>`).join("");
  $("lt-picker").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { tm.graph = b.dataset.graph; drawMachine(d); }));
  const unit = d.chart.unit;
  $("lt-graph-title").textContent = tm.graph === "when" ? (unit === "year" ? "Year by year" : unit === "month" ? "Month by month" : "Day by day") : LT_GRAPHS[tm.graph];
  $("lt-graph-legend").innerHTML = "";
  $("lt-graph-note").textContent = "";
  const graph = $("lt-graph");
  graph.innerHTML = "";
  if (tm.graph === "when") {
    lxWhen("lt-graph", d, "lt-graph-legend", unit === "year" ? (x) => tmGo(x.year, null) : unit === "month" ? (x) => tmGo(d.period.year, x.month) : null);
    if (unit !== "day") $("lt-graph-note").textContent = `Press a bar to go to that ${unit}.`;
  } else if (tm.graph === "clock") {
    lxClock("lt-graph", d.hours, "var(--c2)");
    const peak = d.hours.indexOf(Math.max(...d.hours));
    $("lt-graph-note").textContent = `Most around ${String(peak).padStart(2, "0")}:00.`;
  } else if (tm.graph === "week") lxWeek("lt-graph", d, "lt-graph-note");
  else if (tm.graph === "genres") lxGenres("lt-graph", d, 10);
  else lxDecades("lt-graph", d.decades || [], "lt-graph-note", t.listens);
}

$("tm-years").addEventListener("change", () => tmGo(+$("tm-years").value || null, null));
$("tm-months").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) tmGo(tm.year, +b.dataset.month || null); });

// ---- an artist's page ----
const ar = {name: null};
function artistHref(name) { return "#artist=" + encodeURIComponent(name); }
function goArtist(name) { if (name) location.hash = artistHref(name); }
// Any element with data-artist opens that artist's page (rows, cards, names), by a click or Enter.
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-artist]");
  if (!el || e.target.closest("a[href]:not([data-artist]), button:not([data-artist])")) return;
  e.preventDefault();
  goArtist(el.dataset.artist);
});
document.addEventListener("keydown", (e) => {
  const el = e.target.closest && e.target.closest("[data-artist]");
  if (el && (e.key === "Enter" || e.key === " ") && el.tagName !== "BUTTON" && el.tagName !== "A") { e.preventDefault(); goArtist(el.dataset.artist); }
});
$("ar-back").addEventListener("click", () => { if (history.length > 1 && document.referrer !== "") history.back(); else location.hash = "#listening"; });
async function openArtist(name) {
  if (name !== ar.name) $("ar-face").innerHTML = "";  // the picture is the last one's
  ar.name = name;
  $("ar-name").textContent = name;
  $("ar-kicker").textContent = "Artist";
  $("ar-sub").textContent = NBSP;
  loading("ar-loads", `Working out your plays of ${name}…`);
  $("page-name").textContent = "Listening · " + name;
  document.title = `${name} · Siansa Beats`;
  const q = new URLSearchParams({name});
  if (tm.user != null) q.set("user", tm.user);
  if (TM_ZONE) q.set("tz", TM_ZONE);
  let d;
  try { d = await api("api/listens/artist?" + q); }
  catch (e) {
    if (ar.name !== name) return;
    $("ar-face").innerHTML = "";
    $("ar-sub").textContent = e.message;
    loading("ar-loads", null);
    return;
  }
  if (ar.name !== name) return;  // another artist was opened meanwhile
  loading("ar-loads", "");
  ar.name = d.artist;
  $("ar-name").textContent = d.artist;
  $("page-name").textContent = "Listening · " + d.artist;
  $("ar-face").innerHTML = art("artist", d.face, d.artist, 640, "");
  const t = d.totals, when = (at) => new Date(at * 1000).toLocaleDateString(undefined, {day: "numeric", month: "long", year: "numeric"});
  $("ar-kicker").textContent = `Your number ${t.rank} artist`;
  $("ar-sub").textContent = `${num(t.listens)} plays · ${tmHours(t.seconds)} hours · since ${new Date(d.first.at * 1000).toLocaleDateString(undefined, {month: "long", year: "numeric"})}`;
  const tile = (k, v, s) => `<div class="tile"><div class="k">${esc(k)}</div><div class="v">${v}</div><div class="s sub">${esc(s || "")}</div></div>`;
  $("ar-tiles").innerHTML = tile("Plays", num(t.listens), `${t.share} % of all you played`) + tile("Hours", tmHours(t.seconds), "") +
    tile("Songs", num(t.songs), "different ones") + tile("Albums", num(t.albums), "") +
    tile("Busiest year", String(d.busiest_year.year), `${num(d.busiest_year.listens)} plays`) + tile("Days", num(t.days), "with them");
  tmBars("ar-years", d.years.map((y) => ({label: String(y.year), short: d.years.length > 10 && y.year % 2 ? "" : String(y.year), listens: y.listens, year: y.year})),
    (p) => tmGo(p.year, null));
  tmBars("ar-hours", d.hours.map((n, h) => ({label: `${String(h).padStart(2, "0")}:00`, short: h % 6 ? "" : String(h), listens: n})));
  const peak = d.hours.indexOf(Math.max(...d.hours));
  $("ar-hours-note").textContent = `Mostly around ${String(peak).padStart(2, "0")}:00. First heard ${when(d.first.at)} (${d.first.title}); last ${tmAgo(d.last.at)} (${d.last.title}).`;
  const most = Math.max(1, ...d.songs.map((r) => r.listens));
  $("ar-songs").setAttribute("start", "1");
  $("ar-songs").style.counterReset = "rank 0";
  $("ar-songs").innerHTML = d.songs.map((r) => `<li style="--w:${Math.round(r.listens / most * 100)}%">${art("cover", r.cover, r.title, 96, "s", r.artist)}` +
    `<div class="t"><b>${esc(r.title)}</b>${r.album ? `<span>${esc(r.album)}</span>` : ""}</div><span class="n">${num(r.listens)}</span></li>`).join("");
  $("ar-albums").innerHTML = d.albums.map((r) => `<div class="ar-album">${art("cover", r.cover, r.album, 300, "", r.artist)}` +
    `<b>${esc(r.album)}</b><span>${num(r.listens)} plays · ${num(r.songs)} song${r.songs === 1 ? "" : "s"}</span></div>`).join("") || '<p class="sub">No albums named in these listens.</p>';
  $("ar-recent").innerHTML = d.recent.map((l) => `<li>${art("cover", l.cover, l.title, 96, "s", l.artist)}<div class="t"><b>${esc(l.title)}</b><span>${esc(l.album || "")}</span></div>` +
    `<time>${esc(tmAgo(l.at))}</time></li>`).join("");
}

// What's playing, for every listener. A song comes and goes by itself (1.4.5): watchPlaying asks every few seconds, and
// one whose time is over goes also when no answer comes.
function drawPlaying(playing) {
  clearTimeout(tm.over);
  const now = Date.now();
  tm.playing = playing.map((p) => ({until: now + 1000 * p.left, ...p})).filter((p) => p.until > now);
  if (tm.playing.length) tm.over = setTimeout(() => drawPlaying(tm.playing), Math.min(...tm.playing.map((p) => p.until)) - now);
  const rows = tm.playing.map((p) => `<div class="row" data-artist="${esc(p.artist)}" tabindex="0" title="${esc(p.artist)}'s page">${art("cover", p.cover, p.title, 96, "m")}<div class="t">` +
    `<div class="kicker"><span class="dot" aria-hidden="true"></span>Playing now${tm.playing.length > 1 || p.user !== tm.user ? ` · ${esc(p.user || "no name")}` : ""}</div>` +
    `<b>${esc(p.title)}</b><span>${esc(p.artist)}</span></div></div>`).join("");
  if (rows === tm.playingRows) return;  // the same songs: they stay as they are, their covers and the focus too
  tm.playingRows = rows;
  $("tm-now").hidden = !rows;
  $("tm-now-what").innerHTML = rows;
}
// While Listening is looked at, what's playing is asked for every 3 s (the service has it in memory), and the numbers
// below it as soon as a listen came in (1.4.5). Before, all of it was asked for every 15 s.
async function watchPlaying() {
  clearTimeout(tm.watch);
  const turn = tm.turn = (tm.turn || 0) + 1;
  if (currentView !== "listening" || document.hidden) return;  // it goes on when Listening is looked at again
  try {
    const d = await api("api/listens/now", {patience: 10000});
    if (turn !== tm.turn) return;
    drawPlaying(d.playing);
    if (tm.now && tm.now.changes !== d.changes && !tm.asking) void refreshListening();
  } catch (e) { /* no answer: asked again below */ }
  if (turn === tm.turn) tm.watch = setTimeout(watchPlaying, 3000);
}
// What every part shows: who's listening, the listeners, and Settings.
function drawCommon(d) {
  tm.user = d.user;
  const playing = d.playing || [];
  drawPlaying(tm.playing || playing);
  // Listens without a listener's name (a file brought in with none) beside a named listener (the app's): join them.
  const users = d.users || [], blank = users.find((u) => !u.user && u.listens), named = users.filter((u) => u.user);
  $("tm-join").hidden = !(blank && named.length);
  if (blank && named.length) {
    const to = (playing.find((p) => p.user) || named[0]).user;
    $("tm-join-text").textContent = `${num(blank.listens)} listens have no listener's name (a file brought in without one). The app sends yours as ${to}.`;
    $("tm-join-go").textContent = `Make them ${to}'s`;
    $("tm-join-go").onclick = async () => {
      try { await api("api/listens/rename", {method: "POST", body: JSON.stringify({from: "", to})}); tm.user = to; tm.year = tm.month = null; tm.picked = false; void refreshListening(); }
      catch (e) { banner(e.message); }
    };
  }
  $("tm-who").hidden = $("lt-who").hidden = users.length < 2;
  $("tm-user").innerHTML = $("lt-user").innerHTML = users.map((u) => `<option value="${esc(u.user)}"${u.user === d.user ? " selected" : ""}>${esc(u.user || "(no name)")}${listenerFrom(u)} · ${num(u.listens)}</option>`).join("");
  $("tm-user-names").innerHTML = users.map((u) => `<option value="${esc(u.user)}"></option>`).join("");
  if (!$("tm-import-user").value) $("tm-import-user").value = d.user || (users.find((u) => u.user) || {}).user || (playing.find((p) => p.user) || {}).user || "";
  $("tm-recent-card").hidden = !(d.recent || []).length;
  $("tm-recent").innerHTML = (d.recent || []).map((l) => `<li data-artist="${esc(l.artist)}" tabindex="0">${art("cover", l.cover, l.title, 96, "s")}<div class="t"><b>${esc(l.title)}</b><span>${esc(l.artist)}</span></div>` +
    `<time>${esc(tmAgo(l.at))}</time></li>`).join("");
  drawPeople(users);
  if (!$("lb-user").value) $("lb-user").value = d.user || "";
  if (tm.tab === "settings") void drawTokens();
  const memory = d.memory || {};
  if (document.activeElement !== $("tm-memory")) $("tm-memory").value = String(memory.minutes);
  $("tm-memory-state").textContent = memory.listens ? `${num(memory.listens)} listens are in memory now, about ${Math.max(1, Math.round(memory.listens / 2000))} MB.` : "None are in memory now.";
  drawImport(d.importing);
  $("tm-remove-box").hidden = !users.some((u) => u.user === d.user && u.listens);
  const mine = users.find((u) => u.user === d.user) || {};
  drawOnward("lastfm", "lf", mine.lastfm || {}, "Last.fm", d.user);
  drawOnward("listenbrainz", "lb", mine.to_listenbrainz || {}, "ListenBrainz", d.user);
}
// Where this listener's listens are sent on to (Last.fm, ListenBrainz): the form to connect it, or how it goes.
function drawOnward(id, short, on, where, user) {
  const place = on.place || where, account = on.name || "your account", who = user ? `${user}'s` : "This listener's";
  $(`tm-${id}`).hidden = !!on.connected;
  $(`tm-${short}-off-box`).hidden = !on.connected;
  $(`tm-${short}-send`).checked = !!on.connected && !on.paused;
  $(`tm-${id}-state`).textContent = on.connected && on.paused
    ? `${who} listens aren't sent to ${place} (${account}): switched off. Still connected; switch it on to send new ones again.`
    : on.connected
    ? `${who} new listens are sent on to ${account} on ${place}: ${num(on.sent)} sent` + (on.waiting ? `, ${num(on.waiting)} waiting` : "") +
      (on.turned_away ? `, ${num(on.turned_away)} not taken (too old, or turned away)` : "") + (on.error ? `. ${on.error}` : ".")
    : `Send ${user ? who : "this listener's"} new listens on to a ${where} account, as they come in. Listens from a file aren't sent.`;
}
// An answer had before counts while it's the chosen listener's.
const tmMine = (d) => d && (tm.user == null || d.user === tm.user) ? d : null;
// The big heading: what the part shown is about, with its most played artist faint behind.
function drawHero() {
  const d = tmMine(tm.now), all = (d && d.all) || {}, tab = tm.tab;
  const shown = tab === "profile" ? null : d;
  let kicker = "Listening", label = "Listening", sub = NBSP, face = null;
  if (d && !all.listens) sub = "No listens yet.";
  else if (tab === "month") {
    const now = new Date();
    kicker = "This month"; label = d ? d.period.label : tmLabel(now.getFullYear(), now.getMonth() + 1);
    if (d) sub = `${lxPlays(d.totals.listens)} · ${tmHours(d.totals.seconds)} hours so far`;
  } else if (tab === "profile") {
    kicker = "My listening profile"; label = "How you listen";
    const p = tmMine(tm.profile);
    sub = p && p.totals.listens ? `${lxPlays(p.totals.listens)} since ${new Date(p.totals.first * 1000).toLocaleDateString(undefined, {month: "long", year: "numeric"})}` : NBSP;
    face = p && (p.artists.find((a) => a.face) || {}).face;
  } else if (tab === "settings") { kicker = "Listening"; label = "Settings"; sub = "Listeners, memory, histories, Last.fm and ListenBrainz"; }
  else if (tab === "discover") { kicker = "Discover"; label = "Music you don't have yet"; sub = "From the artists you play, most of all this month. New each night."; }
  if (shown && shown.top) face = (shown.top.artists.find((a) => a.face) || {}).face;
  $("tm-kicker").textContent = kicker;
  $("tm-label").textContent = label;
  $("tm-sub").textContent = sub;
  if (currentView === "listening") $("page-name").textContent = `Listening · ${label}`;
  // The picture's whole address: one written short would be looked for beside the styles file that uses --face (0.99).
  document.querySelector('[data-view="listening"] .tm-hero').style.setProperty("--face", face ? `url("${new URL(artUrl("artist", face, 640), document.baseURI).href}")` : "none");
}
// The Time Machine's own heading (the Portal's second part): the period travelled to, at once, and how much was played
// in it once that's there.
function drawMachineHead() {
  const d = tmMine(tm.now), all = (d && d.all) || {}, nothing = d && !all.listens, got = tmMine(TM_PARTS.machine.had());
  const label = nothing ? "Time Machine" : tmLabel(tm.year, tm.month);
  $("lt-label").textContent = label;
  $("lt-sub").textContent = nothing ? "No listens yet." : got ? (got.totals.listens ? `${lxPlays(got.totals.listens)} · ${tmHours(got.totals.seconds)} hours` : "Nothing played") +
    (got.period.year || !all.first ? "" : ` · since ${new Date(all.first * 1000).toLocaleDateString(undefined, {year: "numeric", month: "long"})}`) : NBSP;
  $("tm-travel").hidden = !!nothing;
  if (currentView === "machine") $("page-name").textContent = `Portal · ${label}`;
}
function drawShown() {
  const d = tmMine(tm.now), nothing = d && !(d.all && d.all.listens);
  drawMachineHead();
  $("tm-empty").hidden = !nothing || tm.tab === "settings";
  $("tm-empty").textContent = "Nothing here yet. Turn on Scrobble to Siansa Beats in the Siansa app (Settings › Scrobbling), or bring in a history under the cog at the top.";
  document.querySelectorAll(".tm-panel").forEach((p) => { p.hidden = p.dataset.tab !== tm.tab || (nothing && tm.tab !== "settings"); });
  document.querySelectorAll(".tm-tabs [data-tab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === tm.tab)));
  $("tm-cog").setAttribute("aria-pressed", String(tm.tab === "settings"));
  $("tm-cog").title = tm.tab === "settings" ? "Close Listening settings" : "Listening settings";
  drawHero();
}

// When a listen was: "5 min ago", "3 h ago", "yesterday", else the date.
function tmAgo(at) {
  const s = Date.now() / 1000 - at;
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 172800) return "yesterday";
  return new Date(at * 1000).toLocaleDateString(undefined, {day: "numeric", month: "short", year: s > 300 * 86400 ? "numeric" : undefined});
}
// The years (a list to open: a long history has more than fit side by side, 1.5.1) and months to travel to: written
// once, then only marked, so the one pressed keeps the focus and an open list stays open. The one
// travelled to is marked at once, its numbers follow (1.4.5). Which years a listener has, and which months of a year
// have nothing, is known once they're there: until then another listener's years only keep their room.
function markPeriod() {
  const got = tmMine(tm.data), years = ((got && got.years) || []).slice();
  // The year travelled to is in the list also when nothing was played in it, or the list would show no year at all.
  if (got && tm.year && !years.some((y) => y.year === tm.year)) years.push({year: tm.year, listens: 0});
  years.sort((a, b) => b.year - a.year);
  const named = String(years.map((y) => y.year));
  const months = got && got.period.year === tm.year ? got.months : null;
  if (got && named !== tm.years) {
    tm.years = named;
    $("tm-years").innerHTML = ["", ...years.map((y) => y.year)].map((year) => `<option value="${year}">${year || "All time"}</option>`).join("");
  }
  if (got && !$("tm-months").children.length) $("tm-months").innerHTML = ["Whole year", ...TM_MONTHS].map((m, i) => `<button type="button" data-month="${i || ""}">${m}</button>`).join("");
  $("tm-years-pick").classList.toggle("unsaid", !got);
  for (const o of $("tm-years").querySelectorAll("option")) {
    const year = years.find((y) => y.year === +o.value), said = year ? `${year.year} · ${lxPlays(year.listens)}` : "";
    if (said && o.textContent !== said) o.textContent = said;
  }
  $("tm-years").value = String(tm.year || "");
  for (const b of $("tm-months").querySelectorAll("button")) {
    const plays = months && b.dataset.month ? months[b.dataset.month - 1] || 0 : null;
    b.setAttribute("aria-pressed", String(+b.dataset.month === (tm.month || 0)));
    b.classList.toggle("empty", plays === 0);
    b.title = plays === null ? "" : lxPlays(plays);
  }
  $("tm-months").hidden = !tm.year || !$("tm-months").children.length;
}
// Travelling: a year (month null) or a month of it, or all time (both null), in the Time machine.
// It's a part of the Portal (#machine): gone to from anywhere else.
function tmGo(year, month) { tm.year = year; tm.month = month; tm.picked = true; if (currentView !== "machine") location.hash = "#machine"; else void refreshListening(); window.scrollTo({top: 0}); }
// The part shown, kept in this browser (an old one's name, from before 0.59, opens This month).
tm.tab = (() => { try { const kept = localStorage.getItem("beats-tm-tab"); return ["month", "profile", "discover", "settings"].includes(kept) ? kept : "month"; } catch (e) { return "month"; } })();
function tmTab(tab) {
  if (tab === "settings" && tm.tab !== "settings") tm.before = tm.tab;  // where the cog goes back to
  tm.tab = tab;
  try { localStorage.setItem("beats-tm-tab", tab); } catch (e) { /* private window */ }
  document.querySelectorAll(".tm-tabs [data-tab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === tab)));
  drawShown();
  if (currentView === "listening") void refreshListening();
}
document.querySelectorAll(".tm-tabs [data-tab]").forEach((b) => b.addEventListener("click", () => { tmTab(b.dataset.tab); window.scrollTo({top: 0}); }));
// The cog opens Listening's settings, and pressed again goes back to the part it was opened from.
$("tm-cog").addEventListener("click", () => { tmTab(tm.tab === "settings" ? (tm.before || "month") : "settings"); window.scrollTo({top: 0}); });
// Settings › Listeners: who has a history here, and joining two that are one person's (such as "max" from a file
// and "Max" from the app, both one person).
function drawPeople(users) {
  const name = (u) => u.user || "(no name)";
  $("tm-people").innerHTML = users.map((u, i) => `<li><div class="t"><b>${esc(name(u))}</b><span>${num(u.listens)} ${u.listens === 1 ? "listen" : "listens"}${esc(listenerFrom(u))}` +
    `${u.lastfm && u.lastfm.connected ? ` · sent on to ${esc(u.lastfm.name)} on Last.fm` : ""}` +
    `${u.to_listenbrainz && u.to_listenbrainz.connected ? ` · sent on to ${esc(u.to_listenbrainz.name || "an account")} on ${esc(u.to_listenbrainz.place)}` : ""}</span></div>` +
    (users.length > 1 ? `<span class="controls"><select data-from="${i}" aria-label="Join ${esc(name(u))}'s listens into"><option value="">Join into…</option>` +
      users.map((o, j) => j === i ? "" : `<option value="${j}">${esc(name(o))}</option>`).join("") + `</select><button type="button" data-join="${i}" disabled>Join</button></span>` : "") + "</li>").join("") ||
    '<li class="sub">No one yet.</li>';
  $("tm-people").querySelectorAll("select").forEach((pick) => pick.addEventListener("change", () => {
    $("tm-people").querySelector(`[data-join="${pick.dataset.from}"]`).disabled = pick.value === "";
  }));
  $("tm-people").querySelectorAll("[data-join]").forEach((b) => b.addEventListener("click", async () => {
    const from = users[+b.dataset.join], to = users[+$("tm-people").querySelector(`select[data-from="${b.dataset.join}"]`).value];
    if (!to || !confirm(`Make ${name(from)}'s ${num(from.listens)} listens ${name(to)}'s? A listen both have is kept once. This can't be undone.`)) return;
    b.disabled = true;
    try { await api("api/listens/rename", {method: "POST", body: JSON.stringify({from: from.user, to: to.user})}); tm.user = to.user; tm.year = tm.month = null; void refreshListening(); }
    catch (e) { banner(e.message); b.disabled = false; }
  }));
}
function drawImport(state) {
  state = state || {};
  $("tm-import-go").disabled = !!state.running;
  const when = state.first ? ` (${new Date(state.first * 1000).getFullYear()} to ${new Date(state.last * 1000).getFullYear()})` : "";
  $("tm-import-state").textContent = state.running ? `Bringing in ${state.file || "the file"}… ${num(state.read || 0)} listens read` :
    state.error ? `${state.file || "The file"} wasn't brought in: ${state.error}` :
    state.finished ? `${state.file || "The file"}: ${num(state.kept)} listens brought in${when}` + (state.known ? `, ${num(state.known)} were here already` : "") +
      (state.skipped ? `, ${num(state.skipped)} without a date, artist or title left out` : "") + "." : "";
  clearTimeout(tm.timer);
  if (state.running) tm.timer = setTimeout(async () => {
    try { const now = await api("api/listens/import"); if (now.running) drawImport(now); else void refreshListening(); } catch (e) { drawImport({...state, running: false, error: e.message}); }
  }, 1000);
}
// The parts of a listener's history. Each: the box it's in, the line above it (that says it when no answer came), what's
// said while it's worked out, what it had last, what it asks for of its own beside this month's numbers, and what it
// does with the answer.
const TM_PARTS = {
  month: {box: "lm-loads", line: "tm-sub", said: () => "Working out this month…", had: () => tm.now},
  profile: {box: "lp-loads", line: "tm-sub", said: () => "Working out how you listen…", had: () => tm.profile, asks: () => ["api/listens/profile"],
    got: (p) => { tm.profile = p; tmDraw("profile", [p.user, p.totals, p.months.length && p.months[p.months.length - 1]], () => drawProfile(p)); }},
  discover: {box: "dv-loads", line: "dv-state", said: () => "Working out what you don't have yet…", had: () => tm.discover, asks: () => ["api/discover"],
    got: (p) => { tm.discover = p; drawDiscover(); }, always: true},
  settings: {box: "ls-loads", line: "tm-sub", said: () => "Reading the settings…", had: () => tm.now, always: true},
  machine: {box: "lt-loads", line: "lt-sub", said: () => `Working out ${tm.year ? tmLabel(tm.year, tm.month) : "all your listening"}…`,
    had: () => tm.data && tm.data.period.year === tm.year && tm.data.period.month === tm.month && tm.data,
    asks: () => ["api/listens", {...(tm.year && {year: tm.year}), ...(tm.month && {month: tm.month})}],
    got: (p) => { tm.data = p; tmDraw("machine", [p.user, p.period, p.totals, p.top, p.genres], () => drawMachine(p)); markPeriod(); }},
};
// Drawn again only when something of it changed: the same answer leaves every picture where it is.
function tmDraw(part, of, draw) {
  const key = JSON.stringify(of);
  if (key !== tm.drawn[part]) { tm.drawn[part] = key; draw(); }
}
function askListens(path, more) {
  const q = new URLSearchParams(more);
  if (tm.user != null) q.set("user", tm.user);
  if (TM_ZONE) q.set("tz", TM_ZONE);
  return api(`${path}?${q}`);
}
async function refreshListening() {
  clearTimeout(tm.refresh);
  const seq = tm.seq = (tm.seq || 0) + 1, now = new Date(), travels = currentView === "machine", part = TM_PARTS[travels ? "machine" : tm.tab];
  if (travels && !tm.picked) { const back = new Date(now.getFullYear(), now.getMonth() - 1, 1); tm.year = back.getFullYear(); tm.month = back.getMonth() + 1; }
  // Waited for when this part has nothing of this listener's yet, except where it's known that they have no listens.
  const known = tmMine(tm.now), waits = !tmMine(part.had()) && (part.always || !known || !!(known.all && known.all.listens));
  let failed = false;
  if (waits) {  // the heading is the new part's, period's or listener's at once
    drawShown();
    if (part.line === "dv-state") $("dv-state").textContent = NBSP;
  }
  loading(part.box, waits ? part.said() : "");
  if (travels) { markPeriod(); drawMachineHead(); }
  tm.asking = true;
  try {
    // This month always: it says who's listening, what's playing and the last listens, for every part. The part's own
    // numbers are asked for beside it, not after it (1.4.5).
    const own = part.asks ? askListens(...part.asks()) : null;
    own?.catch(() => {});  // what went wrong with it is said where it's waited for, below
    const d = await askListens("api/listens", {year: now.getFullYear(), month: now.getMonth() + 1});
    if (seq !== tm.seq) return;  // a newer refresh (another listener, another part) is on its way
    tm.now = d;
    drawCommon(d);
    const has = d.all && d.all.listens;
    if (has) tmDraw("month", [d.user, d.totals, d.chart, d.top, d.genres], () => drawMonth(d));
    const got = await own;
    if (seq !== tm.seq) return;
    if (part.asks && (has || part.always)) part.got(got);
    drawShown();
  } catch (e) {
    if (seq !== tm.seq) return;
    const still = travels && tmMine(tm.data);
    if (still) { [tm.year, tm.month] = [still.period.year, still.period.month]; markPeriod(); drawMachineHead(); }  // the period that's still shown
    $(part.line).textContent = e.message;
    failed = true;
  }
  tm.asking = false;
  loading(part.box, failed && !tmMine(part.had()) ? null : "");
  const mine = tmMine(tm.now);
  if (travels && mine && !(mine.all && mine.all.listens)) {  // nothing to travel through yet
    $("lt-empty").hidden = false; $("lt-stats").hidden = $("lt-body").hidden = true;
    tm.drawn.machine = "";  // hidden, not gone: whoever's numbers come next are drawn, also the ones drawn last
    $("lt-empty").textContent = "Nothing here yet. Turn on Scrobble to Siansa Beats in the Siansa app (Settings › Scrobbling), or bring in a history under Listening's cog.";
  }
  // Kept up to date while it's on screen: Listening asks again as soon as a listen came in (watchPlaying), and both
  // every minute; Discover sooner while it's being looked up. The numbers are kept ready, so this is cheap.
  const soon = part === TM_PARTS.discover && tm.discover && tm.discover.working;
  if ((currentView === "listening" || currentView === "machine") && !document.hidden) tm.refresh = setTimeout(refreshListening, soon ? 15000 : 60000);
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { clearTimeout(tm.refresh); return; }
  if (currentView === "listening" || currentView === "machine") void refreshListening();
  void watchPlaying();
});
// ---- Listening › Discover (0.91) ----
tm.dvPart = "artists";
const DV_KIND = {album: "Album", ep: "EP", single: "Single", compile: "Compilation"};
function dvRow(pic, round, title, line, link) {
  const img = pic ? `<img loading="lazy" decoding="async" alt="" src="${esc(pic)}" data-miss="blank">` : '<span class="dv-blank"></span>';
  return `<li${round ? ' class="round"' : ""}>${img}<span class="t"><b>${esc(title)}</b><span>${esc(line)}</span></span>` +
    (link && /^https:\/\//.test(link) ? `<a href="${esc(link)}" target="_blank" rel="noopener">Deezer</a>` : "<span></span>") + "</li>";
}
function drawDiscover() {
  const d = tm.discover;
  if (!d) return;
  const when = d.made ? `Worked out ${tmAgo(d.made)}` : "Not worked out yet";
  const seeds = (d.seeds || []).slice(0, 3).map((s) => s.name);
  $("dv-state").textContent = d.working ? "Looking now: this takes a minute or two…" :
    `${when}${seeds.length ? `, most of all from ${seeds.join(", ")}` : ""}. Looked for again each night.`;
  $("dv-again").disabled = !!d.working;
  document.querySelectorAll("#dv-parts [data-dv]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.dv === tm.dvPart)));
  let rows = "";
  if (tm.dvPart === "artists") {
    rows = (d.artists || []).map((a) => dvRow(a.photo, true, a.name, `Like ${a.because.slice(0, 2).join(" and ")}` + (a.fans ? ` · ${num(a.fans)} fans` : ""), a.link)).join("");
  } else if (tm.dvPart === "releases") {
    rows = (d.releases || []).map((r) => dvRow(r.cover, false, r.title, [r.artist, DV_KIND[r.kind] || "Album", r.released].filter(Boolean).join(" · "), r.link)).join("");
  } else {
    rows = (d.missing || []).filter((m) => m.albums.length).map((m) => `<li class="dv-head">${esc(m.artist)}: you have ${m.have} of ${m.total} albums</li>` +
      m.albums.map((a) => dvRow(a.cover, false, a.title, [DV_KIND[a.kind] || "Album", (a.released || "").slice(0, 4)].filter(Boolean).join(" · "), a.link)).join("")).join("");
  }
  $("dv-list").innerHTML = rows || `<li class="dv-head">${d.working || !d.made ? "Nothing yet." : "Nothing here today."}</li>`;
}
document.querySelectorAll("#dv-parts [data-dv]").forEach((b) => b.addEventListener("click", () => { tm.dvPart = b.dataset.dv; drawDiscover(); }));
$("dv-again").addEventListener("click", async () => {
  try { await api("api/discover/again", {method: "POST", body: JSON.stringify({user: tm.user || ""})}); void refreshListening(); }
  catch (e) { $("dv-state").textContent = e.message; }
});
$("tm-memory").addEventListener("change", async () => {
  try { await api("api/listens/memory", {method: "POST", body: JSON.stringify({minutes: +$("tm-memory").value})}); void refreshListening(); }
  catch (e) { banner(e.message); }
});
// One listener for Listening, both parts of the Portal and the mixes: picked on any of them, it's theirs on all.
function pickListener(user) {
  tm.user = pt.user = mx.user = user;
  pt.asked += 1; mx.asked += 1;  // an answer still on its way is the former listener's: let go when it comes
  tm.year = tm.month = null; tm.picked = false; pt.data = mx.data = null; mx.shows = "";
  for (const id of ["tm-user", "lt-user", "pt-user"]) $(id).value = user;
  dropMixSettings();
  $("tm-import-user").value = user;
}
for (const id of ["tm-user", "lt-user"]) $(id).addEventListener("change", () => { pickListener($(id).value); void refreshListening(); });
$("tm-import").addEventListener("submit", async (e) => {
  e.preventDefault();
  const file = $("tm-file").files[0];
  if (!file) return;
  const user = $("tm-import-user").value.trim();
  $("tm-import-go").disabled = true;
  $("tm-import-state").textContent = `Sending ${file.name}…`;
  try {
    const r = await fetch(`api/listens/import?user=${encodeURIComponent(user)}&name=${encodeURIComponent(file.name)}`, {method: "POST", body: file});
    const answer = await r.json();
    if (!r.ok) throw new Error(answer.error || r.statusText);
    tm.user = user;
    drawImport(answer.importing);
  } catch (err) { $("tm-import-go").disabled = false; $("tm-import-state").textContent = err.message; }
});
$("tm-remove").addEventListener("click", async () => {
  const names = {all: "all of them", siansa: "those from the Siansa app", opensubsonic: "those from other apps (OpenSubsonic)", scrobbler: "those from other apps (the ListenBrainz address)", koito: "those from Koito's export", lastfm: "those from Last.fm's export", listenbrainz: "those from ListenBrainz's export"};
  const source = (prompt(`Remove which listens of ${tm.user || "this listener"}? Type one of: all, siansa, opensubsonic, scrobbler, koito, lastfm, listenbrainz`) || "").trim().toLowerCase();
  if (!names[source] || !confirm(`Remove ${names[source]} for ${tm.user || "this listener"}? This can't be undone.`)) return;
  try { await api("api/listens/remove", {method: "POST", body: JSON.stringify({user: tm.user || "", source})}); tm.year = tm.month = null; tm.picked = false; void refreshListening(); }
  catch (e) { banner(e.message); }
});
// Where listens are sent on to: connecting it, each listener's own switch (0.92: off sends nothing of theirs, still
// connected) and disconnecting. `fields`: what the form asks for, by the name the service knows it as.
function setUpOnward(id, short, call, where, busy, fields) {
  const send = (what) => api(call, {method: "POST", body: JSON.stringify({user: tm.user || "", ...what})});
  $(`tm-${id}`).addEventListener("submit", async (e) => {
    e.preventDefault();
    $(`tm-${id}-state`).textContent = busy;
    try {
      // a password goes as it was typed: a space can be part of it
      await send(Object.fromEntries(Object.entries(fields).map(([name, field]) => [name, name === "password" ? $(field).value : $(field).value.trim()])));
      Object.values(fields).forEach((field) => { $(field).value = ""; });
      void refreshListening();
    } catch (err) { $(`tm-${id}-state`).textContent = err.message; }
  });
  $(`tm-${short}-send`).addEventListener("change", async (e) => {
    try { await send({paused: !e.target.checked}); void refreshListening(); }
    catch (err) { e.target.checked = !e.target.checked; banner(err.message); }
  });
  $(`tm-${short}-off`).addEventListener("click", async () => {
    if (!confirm(`Stop sending listens on to ${where}?`)) return;
    try { await send({disconnect: true}); void refreshListening(); }
    catch (e) { banner(e.message); }
  });
}
setUpOnward("lastfm", "lf", "api/listens/lastfm", "Last.fm", "Signing in to Last.fm…",
  {api_key: "tm-lf-key", secret: "tm-lf-secret", name: "tm-lf-name", password: "tm-lf-password"});
setUpOnward("listenbrainz", "lb", "api/listens/to-listenbrainz", "ListenBrainz", "Checking the token…",
  {token: "tm-lb-token", address: "tm-lb-address"});


// Settings › Other apps (1.1): the ListenBrainz address, and a token per listener for the tools that send to it.
$("lb-address").textContent = new URL("apis/listenbrainz/1/", location.href).href;
$("lb-address-bare").textContent = new URL("apis/listenbrainz/", location.href).href;  // for tools that add 1/ themselves
async function copyText(code, button) {
  try { await navigator.clipboard.writeText($(code).textContent); $(button).textContent = "Copied"; }
  catch (e) { const r = document.createRange(); r.selectNodeContents($(code)); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); }
}
$("lb-address-copy").addEventListener("click", () => copyText("lb-address", "lb-address-copy"));
$("lb-address-bare-copy").addEventListener("click", () => copyText("lb-address-bare", "lb-address-bare-copy"));
$("lb-token-copy").addEventListener("click", () => copyText("lb-token", "lb-token-copy"));
async function drawTokens() {
  let got;
  try { got = await api("api/listens/tokens"); } catch (e) { $("lb-state").textContent = e.message; return; }
  const tokens = got.tokens || [];
  $("lb-tokens").innerHTML = tokens.map((t) => `<li><div class="t"><b>${esc(t.user || "(no name)")}</b><span>` +
    `made ${esc(tmAgo(t.made))}` + (t.used ? ` · last used ${esc(tmAgo(t.used))}${t.client ? ` by ${esc(t.client)}` : ""}` : " · not used yet") +
    `</span></div><span class="controls"><button type="button" class="danger" data-lb-remove="${esc(t.id)}">Remove</button></span></li>`).join("");
  $("lb-tokens").querySelectorAll("[data-lb-remove]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Remove this token? The app using it can't send listens any more.")) return;
    b.disabled = true;
    try { await api(`api/listens/tokens/${b.dataset.lbRemove}`, {method: "DELETE"}); $("lb-shown").hidden = true; void drawTokens(); }
    catch (e) { banner(e.message); b.disabled = false; }
  }));
}
$("lb-make").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("lb-make-go").disabled = true;
  try {
    const made = await api("api/listens/tokens", {method: "POST", body: JSON.stringify({user: $("lb-user").value.trim()})});
    $("lb-token").textContent = made.token;
    $("lb-token-copy").textContent = "Copy";
    $("lb-shown-for").textContent = `${made.user || "The listener"}'s token, shown this once (only its hash is kept). Paste it into the app now:`;
    $("lb-shown").hidden = false;
    $("lb-state").textContent = "";
    void drawTokens();
  } catch (err) { $("lb-state").textContent = err.message; }
  $("lb-make-go").disabled = false;
});
