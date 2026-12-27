
// ---- Search and flows (local add-on): boxes, tables, the code itself and traced flows, from data on the page. ----
// Nothing is sent anywhere. "Show on the map" opens the boxes that hold the matches and outlines them.
// A flow is one entry point traced to where it ends (FLOWS, written by reading the code and checked line by line).
const findIn = document.getElementById("findI"), findOut = document.getElementById("findR"), codeBox = document.getElementById("code");
const codeT = document.getElementById("codeT"), codeM = document.getElementById("codeM"), codeN = document.getElementById("codeN"), codeB = document.getElementById("codeB");
const TRACES = (typeof FLOWS !== "undefined" && FLOWS) || [];
const fileId = (path) => "f:" + path;
const KIND = { file: "File", table: "Table", group: "Group", container: "Group", system: "System", actor: "People", external: "Outside service", datastore: "Database", outside: "Group" };
const REVIEWED = { ok: "Checked against the code by a second reader", fixed: "Corrected by a second reader", flagged: "Flagged by a second reader" };
const LAYER = { screen: "Screen", client: "Web app", gate: "Login gate", route: "API route", service: "Rules", store: "Storage code", database: "Database", outside: "Outside service", command: "Command" };
let found = new Set(), results = [], cursor = -1, flow = null, flowAt = 0, flowHinted = false;
const settle = async () => { while (busy) await new Promise((done) => setTimeout(done, 60)); };
const shortPath = (path) => path.split("/").slice(-2).join("/");

// Where a flow's steps and ends sit on the map.
const outsideByName = new Map(D.nodes.filter((n) => n.kind === "external").map((n) => [n.name, n.id]));
// A planned step (a proposal, not built) names its box and has no code; a real step names a file:line.
const stepBox = (step) => (step.box ? (N.has(step.box) ? step.box : null) : N.has(fileId(step.file)) ? fileId(step.file) : step.layer === "database" && N.has("db") ? "db" : null);
const stepWhere = (s) => (s.planned ? `planned · ${s.assumed ? "assumed" : esc(s.source || "")}` : s.contract ? "the API's contract" : `${esc(shortPath(s.file))}:${s.line}`);
const endBoxes = (trace) => [...(trace.ends.tables || []).map((t) => "t:" + t.name), ...(trace.ends.outside || []).map((o) => outsideByName.get(o.name))].filter((id) => id && N.has(id));
const flowBoxes = (trace) => [...new Set([...trace.steps.map(stepBox).filter(Boolean), ...endBoxes(trace)])];
// Outlines for matches, and step numbers for the flow being played. Called after every repaint.
function markFound() {
  const numbers = new Map(), ends = new Set(flow ? endBoxes(flow) : []), now = flow ? stepBox(flow.steps[flowAt]) : null;
  if (flow) flow.steps.forEach((step, i) => { const box = stepBox(step); if (box) numbers.set(box, [...(numbers.get(box) || []), i + 1]); });
  for (const [id, el] of els) {
    el.classList.toggle("found", found.has(id)); el.classList.toggle("now", id === now); el.classList.toggle("end", ends.has(id) && !numbers.has(id));
    if (numbers.has(id)) { const list = numbers.get(id); el.dataset.flow = list.length > 4 ? `${list[0]} … ${list[list.length - 1]}  (${list.length} steps)` : list.join(" · "); } else if (ends.has(id)) el.dataset.flow = "ends here"; else delete el.dataset.flow;
  }
  document.body.classList.toggle("flowing", !!flow); // the boxes a flow doesn't touch fade (layout.css)
  for (const b of document.querySelectorAll("#sideL button[data-flow]")) b.classList.toggle("cur", !!flow && b.dataset.flow === flow.id);
  markPlanned(); // real boxes a proposal will call: a "used by" marker
  if (window.tlPaint) window.tlPaint(false); // the time-lapse keeps its boxes hidden or ghosted after any repaint
}

// Open every box on the way down to these ids, then move the camera so they are in view.
// The part of the screen the sidebar and the panel leave free: the flows sidebar on the left (layout.js), the panel
// on the right, or along the bottom for a plan's overview; the commit history, when shown, along the bottom.
const sideWidth = () => { const el = document.getElementById("side"); return el && getComputedStyle(el).display !== "none" && !document.body.classList.contains("side-over") ? el.offsetWidth : 0; };
function freeView() {
  const on = codeBox.classList.contains("on"), low = on && codeBox.classList.contains("low"), left = sideWidth();
  const top = low ? 90 : left ? 20 : 66, bottom = document.body.classList.contains("showhist") ? 130 : 64;
  return { left, top, vw: innerWidth - left - (on && !low ? codeBox.offsetWidth + 24 : 0), vh: innerHeight - top - bottom - (low ? codeBox.offsetHeight + 46 : 0) };
}
function boundsOf(ids) {
  const boxes = ids.map((id) => pos.get(id)).filter(Boolean); if (!boxes.length) return null;
  const x0 = Math.min(...boxes.map((r) => r.x)), y0 = Math.min(...boxes.map((r) => r.y));
  return { x: x0, y: y0, w: Math.max(...boxes.map((r) => r.x + r.w)) - x0, h: Math.max(...boxes.map((r) => r.y + r.h)) - y0 };
}
// While a flow plays, the camera goes to its current step (focusBox), close enough to read; "Whole flow" passes
// whole=true to see every box the flow touches, however small.
async function reveal(ids, select, whole = false) {
  ids = ids.filter((id) => N.has(id)); if (!ids.length) return;
  await settle();
  for (const id of ids) for (const above of chains.get(id).slice(0, -1)) open.add(above);
  sel = select && N.has(select) ? select : null;
  document.getElementById("hint").style.opacity = 0;
  await refresh(); markFound();
  if (flow && !flow.planned && !whole) { focusBox(stepBox(flow.steps[flowAt]) || ids[0]); return; }
  const b = boundsOf(ids); if (!b) return;
  const { vw, vh, top, left } = freeView(), pad = codeBox.classList.contains("low") && codeBox.classList.contains("on") ? 70 : 160;
  const k = Math.max(0.2, Math.min(1.05, (vw - pad) / b.w, (vh - pad) / b.h));
  cam = { k, x: left + vw / 2 - (b.x + b.w / 2) * k, y: top + vh / 2 - (b.y + b.h / 2) * k };
  applyCam(true);
}

const flowText = (trace) => [trace.title, trace.sentence, trace.entries.join(" "), trace.steps.map((s) => s.does).join(" ")].join(" ").toLowerCase();
function runSearch(text) {
  const query = text.trim().toLowerCase(), words = query.split(/\s+/).filter(Boolean);
  if (query.length < 2) return { flows: [], boxes: [], files: [], lines: 0 };
  const flows = TRACES.filter((t) => words.every((w) => flowText(t).includes(w)))
    .map((t) => ({ t, rank: (words.every((w) => t.title.toLowerCase().includes(w)) ? 0 : words.every((w) => t.entries.join(" ").toLowerCase().includes(w)) ? 1 : 2) + (t.level === "full" ? 0 : 0.5) }))
    .sort((a, b) => a.rank - b.rank).map((x) => x.t);
  const boxes = [];
  for (const n of D.nodes) {
    if (n.id === D.root) continue;
    const name = n.name.toLowerCase(), path = (n.path || "").toLowerCase(), columns = (n.columns || []).map((c) => c.n.toLowerCase());
    const all = [name, path, (n.summary || "").toLowerCase(), columns.join(" ")].join(" ");
    if (!words.every((w) => all.includes(w))) continue;
    const column = columns.find((c) => words.every((w) => c.includes(w)));
    const rank = name === query ? 0 : name.startsWith(query) ? 1 : words.every((w) => name.includes(w)) ? 2 : words.every((w) => path.includes(w)) ? 3 : column ? 4 : 5;
    boxes.push({ n, rank, column: rank === 4 ? column : "" });
  }
  boxes.sort((a, b) => a.rank - b.rank || a.n.name.length - b.n.name.length);
  const files = []; let lines = 0;
  for (const [path, source] of Object.entries(srcData || {})) {
    if (!source.t || !N.has(fileId(path)) || !source.t.toLowerCase().includes(query)) continue;
    const hits = [];
    source.t.split("\n").forEach((line, i) => { if (line.toLowerCase().includes(query)) hits.push({ no: i + 1, line }); });
    lines += hits.length; files.push({ path, hits });
  }
  files.sort((a, b) => b.hits.length - a.hits.length || a.path.localeCompare(b.path));
  return { flows, boxes, files, lines };
}
const marked = (text, query) => {
  const at = query ? text.toLowerCase().indexOf(query) : -1;
  return at < 0 ? esc(text) : esc(text.slice(0, at)) + "<mark>" + esc(text.slice(at, at + query.length)) + "</mark>" + esc(text.slice(at + query.length));
};
const snippet = (line, query) => { const t = line.trim(), at = t.toLowerCase().indexOf(query), from = Math.max(0, at - 40); return (from ? "…" : "") + t.slice(from, from + 110); };
const row = (html, action) => { results.push(action); return `<button type="button" role="option" data-i="${results.length - 1}">${html}</button>`; };
// A real flow's why, under its title: an inferred one says so, so it never passes for one the repo states.
const whyRow = (t) => (!t.planned && t.why?.text ? `<small class="why${t.why.inferred ? " inf" : ""}">${esc(t.why.text)}${t.why.inferred ? ' <i class="inf">inferred</i>' : ""}</small>` : "");
const flowRow = (t, query) => row(`<b>${marked(t.title, query)}</b>${t.planned ? '<i class="plan">Planned</i>' : ""}${t.level === "full" && !t.planned ? '<i class="full">Full trace</i>' : ""}${t.review?.verdict === "flagged" ? ' <i class="flag">Flagged</i>' : ""}${whyRow(t)}<small class="mono">${esc(t.entries.join("  +  "))}</small><small>${esc(t.sentence)}</small>`, { flow: t.id });

function showResults() {
  const text = findIn.value, query = text.trim().toLowerCase(), r = runSearch(text);
  results = []; cursor = -1;
  if (query.length < 2) { findOut.classList.remove("on"); findOut.innerHTML = ""; return; }
  let html = "";
  if (r.flows.length) {
    html += `<div class="h">Flows: from entry point to end<span>${r.flows.length}</span></div>` + r.flows.slice(0, 6).map((t) => flowRow(t, query)).join("");
    if (r.flows.length > 6) html += `<div class="f">…and ${r.flows.length - 6} more. Press Flows to see them all.</div>`;
  }
  if (r.boxes.length) {
    html += `<div class="h">On the map<span>${r.boxes.length}</span></div>`;
    html += r.boxes.slice(0, 10).map(({ n, column }) => row(`<b>${marked(n.name, query)}</b><i>${KIND[n.kind] || "Box"}${column ? " · column " + esc(column) : ""}</i><small>${esc(n.kind === "file" ? n.path : pathOf(n.parent) + (n.summary ? " — " + n.summary : ""))}</small>`, { id: n.id })).join("");
    if (r.boxes.length > 1) html += row(`<em>Show all ${Math.min(r.boxes.length, 40)} on the map</em>`, { ids: r.boxes.slice(0, 40).map((b) => b.n.id) });
  }
  if (r.files.length) {
    html += `<div class="h">In the code<span>${r.lines} line${r.lines === 1 ? "" : "s"} in ${r.files.length} file${r.files.length === 1 ? "" : "s"}</span></div>`;
    html += row(`<em>Show ${r.files.length === 1 ? "this file" : `all ${Math.min(r.files.length, 40)} files`} on the map</em>`, { ids: r.files.slice(0, 40).map((f) => fileId(f.path)) });
    for (const f of r.files.slice(0, 12)) {
      html += `<div class="f">${esc(f.path)}<span>${f.hits.length}</span></div>`;
      html += f.hits.slice(0, 3).map((h) => row(`<code><u>${h.no}</u>${marked(snippet(h.line, query), query)}</code>`, { id: fileId(f.path), line: h.no, query })).join("");
      if (f.hits.length > 3) html += row(`<small>${f.hits.length - 3} more in this file</small>`, { id: fileId(f.path), line: f.hits[3].no, query });
    }
    if (r.files.length > 12) html += `<div class="f">…and ${r.files.length - 12} more files. Use "Show all" above to see them on the map.</div>`;
  }
  if (!html) html = `<div class="none">Nothing matches "${esc(text.trim())}"${srcData ? "" : " (the code is still loading)"}.</div>`;
  findOut.innerHTML = html; findOut.classList.add("on"); findOut.scrollTop = 0;
}
async function pick(action) {
  findOut.classList.remove("on"); findIn.blur();
  if (action.flow) { playFlow(TRACES.find((t) => t.id === action.flow)); return; }
  flow = null;
  if (action.ids) { found = new Set(action.ids); codeBox.classList.remove("on"); await reveal(action.ids, null); flash(`${action.ids.length} boxes outlined. Press Esc to clear.`); return; }
  found = new Set([action.id]);
  showInfo(action.id, action.line, action.query);
  await reveal([action.id], action.id);
}
const setCursor = (i) => {
  const rows = [...findOut.querySelectorAll("button")]; if (!rows.length) return;
  cursor = (i + rows.length) % rows.length;
  rows.forEach((el, n) => el.classList.toggle("cur", n === cursor)); rows[cursor].scrollIntoView({ block: "nearest" });
};
findIn.addEventListener("focus", () => { loadSource().then(() => { if (findIn.value.trim().length >= 2 && document.activeElement === findIn) showResults(); }); if (findIn.value.trim().length >= 2) showResults(); });
findIn.addEventListener("input", showResults);
findIn.addEventListener("keydown", (ev) => {
  if (ev.key === "ArrowDown") { ev.preventDefault(); setCursor(cursor + 1); }
  else if (ev.key === "ArrowUp") { ev.preventDefault(); setCursor(cursor - 1); }
  else if (ev.key === "Enter") { ev.preventDefault(); const action = results[Math.max(cursor, 0)]; if (action) pick(action); }
  else if (ev.key === "Escape") { ev.stopPropagation(); if (findOut.classList.contains("on")) findOut.classList.remove("on"); else { findIn.value = ""; findIn.blur(); } }
});
findOut.addEventListener("click", (ev) => { const el = ev.target.closest("button"); if (el) pick(results[+el.dataset.i]); });
stage.addEventListener("pointerdown", () => findOut.classList.remove("on"));

// What a box uses and what uses it, rolled up to files (or to the box itself for tables and services).
function neighbours(id) {
  const inside = (x) => chains.get(x).includes(id), uses = new Map(), usedBy = new Map();
  for (const e of D.edges) {
    const a = inside(e.s), b = inside(e.t); if (a === b) continue;
    const side = a ? uses : usedBy, other = a ? e.t : e.s;
    side.set(other, (side.get(other) || 0) + e.w);
  }
  const top = (m) => [...m].sort((x, y) => y[1] - x[1]).map(([x]) => x);
  return { uses: top(uses), usedBy: top(usedBy) };
}
// The code pane: a whole file, or the few lines saved with a flow when the file isn't on the map.
function showCode(lines, first, at, query) {
  codeBox.classList.toggle("nocode", !lines);
  if (!lines) { codeB.innerHTML = ""; codeB.style.display = "none"; return; }
  codeB.innerHTML = lines.map((text, i) => `<div${first + i === at ? ' class="at"' : ""}><u>${first + i}</u>${query && text.toLowerCase().includes(query) ? marked(text, query) : esc(text)}</div>`).join("");
  codeB.style.display = "";
  const target = codeB.querySelector(".at") || (query ? codeB.querySelector("mark") : null);
  codeB.scrollTop = 0; if (target) target.scrollIntoView({ block: "center" });
}
function codeAt(spot, query) {
  if (spot.planned) { showPlan(spot); return; }
  if (spot.contract) { showCode(null); return; } // known from the API's contract only: there is no code of ours to show
  const source = srcData?.[spot.file]?.t;
  if (source) showCode(source.split("\n"), 1, spot.line, query); else if (spot.near) showCode(spot.near.lines, spot.near.from, spot.line); else showCode(null);
}
const flowsThrough = (id) => TRACES.filter((t) => flowBoxes(t).some((box) => chains.get(box).includes(id)));
function showInfo(id, line, query) {
  const n = N.get(id), near = neighbours(id), through = flowsThrough(id);
  codeBox.classList.remove("ov", "low"); codeBox.dataset.id = id; codeBox.classList.remove("flow"); codeN.innerHTML = "";
  codeT.textContent = n.kind === "file" ? n.path : n.name;
  const chips = (ids) => ids.slice(0, 14).map((x) => `<button type="button" data-go="${esc(x)}" title="${esc(N.get(x).path || pathOf(x))}">${esc(N.get(x).name)}</button>`).join("") + (ids.length > 14 ? `<span>+${ids.length - 14} more</span>` : "");
  const refs = [].concat(n.ref || []).map((ref) => { const [path, no] = ref.split(":"); return N.has(fileId(path)) ? `<button type="button" class="ref" data-go="${esc(fileId(path))}" data-line="${+no}">Open ${esc(shortPath(path))}, line ${+no}</button>` : ""; }).join("");
  let html = `<p class="w">${esc(n.proposal ? (n.kind === "system" ? "Proposal" : "Planned part") : KIND[n.kind] || "Box")} · ${esc(pathOf(n.parent))}${n.kind === "file" ? ` · ${kilo(n.lines)} lines` : ""}</p>`;
  if (n.summary) html += `<p>${esc(n.summary)}</p>`;
  html += proposalInfo(id);
  if (refs) html += `<div class="c">${refs}</div>`;
  if (through.length) html += `<div class="c"><span class="l">Flows</span>${through.slice(0, 10).map((t) => `<button type="button" class="play" data-play="${esc(t.id)}" title="${esc(t.sentence)}">${esc(t.title)}</button>`).join("")}${through.length > 10 ? `<span>+${through.length - 10} more</span>` : ""}</div>`;
  if (near.uses.length) html += `<div class="c"><span class="l">Uses</span>${chips(near.uses)}</div>`;
  if (near.usedBy.length) html += `<div class="c"><span class="l">Used by</span>${chips(near.usedBy)}</div>`;
  if (near.uses.length + near.usedBy.length) html += `<div class="c"><button type="button" class="ref" data-all="1">Show these connections on the map</button></div>`;
  if (n.columns) html += `<table>${n.columns.map((c) => `<tr><td>${esc(c.n)}</td><td>${esc(c.t)}</td><td>${c.k ? esc(c.k) : ""}</td></tr>`).join("")}</table>`;
  codeM.innerHTML = html;
  if (n.kind === "file") codeAt({ file: n.path, line }, query); else showCode(null);
  codeBox.classList.add("on");
}

// Play one flow: number its boxes on the map, list its steps, show the code of the current step.
async function playFlow(trace, at = 0) {
  flow = trace; flowAt = at; found = new Set(flowBoxes(trace)); dataOpen = false; detailsOpen = false; whyShown = false;
  await loadSource(); showFlow();
  await reveal([...found], null);
  if (!flowHinted) { flowHinted = true; flash("The numbers on the map are the steps. → or Next walks through, Esc closes."); }
}
// A real flow's why: the purpose in one line. Quoted from the repo: a "from file:line" control shows the words and
// opens that line. Worked out by the tracer: a dashed "inferred" tag, never a source, so it can't pass for a quote.
const VERDICT = { ok: "Checked", fixed: "Fixed", flagged: "Flagged" };
let detailsOpen = false, whyShown = false;
const whySpot = (why) => { const s = String(why?.source || ""), at = s.lastIndexOf(":"); return at > 0 ? { file: s.slice(0, at), line: +s.slice(at + 1) } : null; };
function whyLine(t) {
  const w = t.why; if (t.planned || !w?.text) return "";
  const spot = !w.inferred && whySpot(w);
  if (!spot) return `<p class="why inf">${esc(w.text)}<span class="who as" title="${esc(w.inferred || "")}">inferred</span></p>`;
  return `<p class="why q">${esc(w.text)}<button type="button" class="src" data-why="1" title="${esc(w.quote || "")}">from ${esc(spot.file)}:${spot.line}</button></p>`
    + (whyShown ? `<q class="wq">${esc(w.quote || "")}</q>` : "");
}
// Pressing the source: its quoted words under the why line, and its line in the code pane. A file the map doesn't
// carry (a doc such as SKILL.md) shows the lines saved with the why (`near`) if any, else the quote alone.
function showWhy() {
  const spot = whySpot(flow?.why); if (!spot) return;
  whyShown = true;
  if (!codeM.querySelector("q.wq")) codeM.querySelector("p.why")?.insertAdjacentHTML("afterend", `<q class="wq">${esc(flow.why.quote || "")}</q>`);
  codeAt({ ...spot, near: flow.why.near });
  const shown = !!codeB.querySelector("div.at");
  codeN.querySelector("span").innerHTML = `Why: <code>${esc(shortPath(spot.file))}:${spot.line}</code>${shown ? "" : " · not on the map, so its code isn't here"}`;
}
function showFlow() {
  const t = flow, step = t.steps[flowAt], n = t.steps.length, real = !t.planned;
  codeBox.classList.remove("ov", "low"); codeBox.dataset.id = ""; codeBox.classList.add("flow", "on");
  codeBox.classList.toggle("one", real);
  codeT.textContent = t.title;
  const rich = isRich(t), why = t.why, sample = rich && planOf(t.proposal)?.sample;
  const review = t.review ? `<p class="rv ${esc(t.review.verdict)}"><b>${REVIEWED[t.review.verdict] || "Reviewed"}</b>${t.review.note ? `: ${esc(t.review.note)}` : ""}</p>` : "";
  let ends = "";
  const tables = (t.ends.tables || []).map((x) => (N.has("t:" + x.name) ? `<button type="button" data-go="t:${esc(x.name)}">${esc(x.name)} · ${esc(x.how)}</button>` : `<span>${esc(x.name)} · ${esc(x.how)}</span>`)).join("");
  if (tables) ends += `<div class="c"><span class="l">Tables</span>${tables}</div>`;
  for (const o of t.ends.outside || []) ends += `<div class="c"><span class="l">Outside</span><span class="t"><b>${esc(o.name)}</b>: ${esc(o.how || "")}</span></div>`;
  if (!rich || dataOpen) ends += `<div class="c"><span class="l">Returns</span><span class="t">${esc(t.ends.returns)}</span></div>`;
  if (t.level === "full" && t.failure) {
    ends += `<div class="more"><p><span class="l">Follows</span>${esc(t.data || "")}</p>`;
    ends += `<p><span class="l">The test says</span>${esc(t.contract?.says || "")}${t.contract?.file ? ` <code>${esc(shortPath(t.contract.file))}:${t.contract.line}</code>` : ""}</p>`;
    ends += `<p><span class="l">If it goes wrong</span><b>${esc(t.failure.question)}</b> ${esc(t.failure.answer)} <button type="button" class="ref" data-spot="failure">${esc(shortPath(t.failure.file))}, line ${t.failure.line}</button></p>`;
    if (t.skipped?.length) ends += `<p><span class="l">Walked past</span>${t.skipped.map(esc).join("; ")}</p>`;
    ends += `</div>`;
  }
  let html;
  if (real) {
    // A real flow, one step at a time: the why on top, everything else about the flow folded behind Details,
    // the steps a row of numbers, then the current step alone, large, with its file:line. The code fills the rest.
    const badge = t.review ? `<span class="vb ${esc(t.review.verdict)}" title="${esc(REVIEWED[t.review.verdict] || "Reviewed")}">${VERDICT[t.review.verdict] || "Reviewed"}</span>` : "";
    html = whyLine(t)
      + `<div class="meta">${badge}<button type="button" class="fold dets" data-details="1" aria-expanded="${detailsOpen}">${detailsOpen ? "Hide details" : "Details"}</button></div>`
      + (detailsOpen ? `<div class="det"><p><span class="l">Runs</span><code>${esc(t.entries.join("  +  "))}</code></p><p><span class="l">Summary</span>${esc(t.sentence)}</p>${review}${ends}</div>` : "")
      + `<ol class="rail" aria-label="Steps">${t.steps.map((s, i) => `<li data-step="${i}" class="${i === flowAt ? "cur" : i < flowAt ? "done" : ""}"><button type="button" title="${i + 1}. ${esc(s.does)}" aria-label="Step ${i + 1}: ${esc(s.does)}"${i === flowAt ? ' aria-current="step"' : ""}>${i + 1}</button></li>`).join("")}</ol>`
      + `<div class="now"><p class="k">Step ${flowAt + 1} of ${n} · ${LAYER[step.layer] || esc(step.layer)}</p><p class="does">${esc(step.does)}</p><small>${stepWhere(step)}${stepBox(step) ? "" : " · not a box on the map"}</small>${stepData(step, true)}</div>`;
  } else {
    html = rich
      ? `<p class="w">Planned flow · not built</p>` + (why?.text ? `<p class="why">${why.user ? `<span class="who">${esc(why.user)}</span>` : ""}${esc(why.text)}${why.assumed ? `<span class="who as" title="${esc(why.assumed)}">assumed</span>` : ""}</p>` : `<p>${esc(t.sentence)}</p>`)
        + (sample?.name ? `<p class="smp">Sample: ${esc(sample.name)}.${sample.note ? ` ${esc(sample.note)}` : ""}</p>` : "")
      : `<p class="w">Planned flow · proposal ${esc(t.proposal)} · not built${t.entries.some((e) => !e.startsWith("planned:")) ? ` · uses <span class="mono">${esc(t.entries.join("  +  "))}</span>` : ""}</p><p>${esc(t.sentence)}</p>`;
    html += review;
    html += `<ol class="steps${rich ? " rich" : ""}">${t.steps.map((s, i) => `<li data-step="${i}"${i === flowAt ? ' class="cur"' : ""}><b>${i + 1}</b><span><i>${LAYER[s.layer] || esc(s.layer)}</i>${esc(s.does)}${rich ? "" : `<small>${stepWhere(s)}${stepBox(s) ? "" : " · not a box on the map"}</small>`}${stepData(s, i === flowAt)}</span></li>`).join("")}</ol>`;
    html += ends;
  }
  codeM.innerHTML = html;
  const where = step.planned ? "planned: no code yet" : step.contract ? "from the API's contract" : `<code>${esc(shortPath(step.file))}:${step.line}</code>`;
  codeN.innerHTML = `<button type="button" data-nav="-1"${flowAt ? "" : " disabled"} aria-label="Back">←</button><span>${real ? `${flowAt + 1} / ${n}` : `Step ${flowAt + 1} of ${n} · ${where}`}</span><button type="button" data-whole="1">Whole flow</button><button type="button" data-nav="1"${flowAt < n - 1 ? "" : " disabled"}>Next →</button>`;
  codeAt(step);
  if (real) return;
  const current = codeM.querySelector("li.cur");
  if (current) { const top = current.offsetTop - codeM.offsetTop; codeM.scrollTop = top + current.offsetHeight + 8 <= codeM.clientHeight ? 0 : Math.max(0, top - 60); }
}
// Bring the current step's box to the middle of the free part of the screen, close enough to read.
// The whole flow stays in view when it is still readable at that size; else this step with the one before it,
// which may shrink further so the reader sees where the data came from.
const READABLE = 0.7, PAIR = 0.4;
function focusBox(id) {
  const r = id && pos.get(id); if (!r) return;
  const { vw, vh, top, left } = freeView(), last = flow && flowAt ? stepBox(flow.steps[flowAt - 1]) : null;
  for (const [ids, least] of [[[...found], READABLE], [last && last !== id ? [last, id] : null, PAIR]]) {
    const b = ids && ids.includes(id) && boundsOf(ids); if (!b) continue;
    const fit = Math.min(1.05, (vw - 120) / b.w, (vh - 120) / b.h); if (fit < least) continue;
    cam = { k: fit, x: left + vw / 2 - (b.x + b.w / 2) * fit, y: top + vh / 2 - (b.y + b.h / 2) * fit }; applyCam(true); return;
  }
  const k = Math.min(1.05, Math.max(cam.k, 0.8, Math.min(1.05, (vw - 200) / r.w > 1.05 ? 0.8 : 0)));
  const fits = r.w * k < vw - 80 && r.h * k < vh - 80, zoom = fits ? k : Math.max(0.2, Math.min((vw - 80) / r.w, (vh - 80) / r.h));
  cam = { k: zoom, x: left + vw / 2 - (r.x + r.w / 2) * zoom, y: top + vh / 2 - (r.y + r.h / 2) * zoom }; applyCam(true);
}
function goStep(i) { if (!flow) return; flowAt = Math.max(0, Math.min(flow.steps.length - 1, i)); showFlow(); markFound(); focusBox(stepBox(flow.steps[flowAt])); }
function endFlow() { flow = null; found = new Set(); codeBox.classList.remove("on", "flow", "one"); markFound(); }
codeN.addEventListener("click", (ev) => {
  const el = ev.target.closest("button"); if (!el || !flow) return;
  if (el.dataset.whole) reveal([...found], null, true); else goStep(flowAt + +el.dataset.nav);
});
codeM.addEventListener("click", async (ev) => {
  if (ev.target.closest("button[data-fold]")) { dataOpen = !dataOpen; showFlow(); return; } // "Show data": stays as set while the reader steps
  if (ev.target.closest("button[data-details]")) { detailsOpen = !detailsOpen; const top = codeM.scrollTop; showFlow(); codeM.scrollTop = flow && !flow.planned ? 0 : detailsOpen ? codeM.scrollHeight : top; return; } // "Show details": the same
  if (ev.target.closest("button[data-why]")) { showWhy(); return; }
  const stepEl = ev.target.closest("li[data-step]"); if (stepEl) { if (ev.target.closest(".dat") && +stepEl.dataset.step === flowAt) return; goStep(+stepEl.dataset.step); return; }
  const el = ev.target.closest("button"); if (!el) return;
  if (el.dataset.play) { playFlow(TRACES.find((t) => t.id === el.dataset.play)); return; }
  if (el.dataset.spot) { const spot = flow[el.dataset.spot]; codeAt(spot); codeN.querySelector("span").innerHTML = `<code>${esc(shortPath(spot.file))}:${spot.line}</code>`; return; }
  const id = codeBox.dataset.id;
  if (el.dataset.all) { const near = neighbours(id), ids = [...near.uses, ...near.usedBy].slice(0, 40); found = new Set(ids); codeBox.classList.remove("on"); await reveal([id, ...ids], id); flash(`${ids.length} connected boxes outlined. Scroll to zoom in. Press Esc to clear.`); return; }
  const next = el.dataset.go; flow = null; found = new Set([next]);
  await loadSource(); showInfo(next, +el.dataset.line || undefined); await reveal([next], next);
});
document.getElementById("codeX").onclick = () => { if (flow) endFlow(); else codeBox.classList.remove("on"); };
async function viewCode(id) { await loadSource(); flow = null; found = new Set([id]); showInfo(id); markFound(); }
addEventListener("keydown", (ev) => {
  if (ev.key === "Escape") { if (flow) endFlow(); else if (codeBox.classList.contains("on")) codeBox.classList.remove("on"); else if (found.size) { found = new Set(); markFound(); } return; }
  if (ev.target.closest?.("input,textarea,select")) return;
  if (flow && (ev.key === "ArrowRight" || ev.key === "ArrowLeft")) { ev.preventDefault(); goStep(flowAt + (ev.key === "ArrowRight" ? 1 : -1)); return; }
  if (ev.key === "/" || ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "k")) { ev.preventDefault(); findIn.focus(); findIn.select(); }
});
document.getElementById("reset").addEventListener("click", () => { flow = null; found = new Set(); codeBox.classList.remove("on", "flow", "one"); markFound(); });
