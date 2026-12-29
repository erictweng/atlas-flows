// ---- Time-lapse (local add-on): the repo growing, one step per first-parent commit, on today's map. ----
// TIMELINE comes from scripts/timeline.py. The layout never moves: each step only shows, hides and ghosts boxes,
// lights up where work happened lately, and swaps which arrows are drawn. Every step's state is worked out from
// scratch, so seeking is exact. The camera follows the work and pulls back for an overview now and then.
const TL_DATA = (typeof TIMELINE !== "undefined" && TIMELINE) || null;
const TL = { on: false, at: 0, playing: false, timer: null, speed: 1, cameos: true, follow: true, vis: new Set(), ever: new Set(), saved: null, cameo: null };
const tlReduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
if (TL_DATA) {
  const F = TL_DATA.frames, ALL_EDGES = D.edges, RECENT = 8, LABEL = 4;
  // Per step, the files and file-to-file arrows that exist (cumulative), worked out once.
  const files = [], arrows = [], flowsSoFar = [];
  { let f = new Set(), a = new Set(), k = 0;
    for (const fr of F) {
      fr.files_gone.forEach((x) => f.delete(x)); fr.files_born.forEach((x) => f.add(x));
      fr.arrows_del.forEach(([s, t]) => a.delete(s + "|" + t)); fr.arrows_add.forEach(([s, t]) => a.add(s + "|" + t));
      k += fr.flows_born.length; files.push(new Set(f)); arrows.push(new Set(a)); flowsSoFar.push(k);
    } }
  const touches = new Map(); // a table or outside service -> the files whose arrows reach it
  for (const e of ALL_EDGES) for (const [x, y] of [[e.s, e.t], [e.t, e.s]])
    if (x.startsWith("f:") && !y.startsWith("f:")) (touches.get(y) || touches.set(y, new Set()).get(y)).add(x);
  // Which boxes exist at step i: groups with files, then everything above them; tables and services once code reaches them.
  function visibleAt(i) {
    const fr = F[i], on = new Set(), live = files[i];
    for (const [leaf, n] of Object.entries(fr.alive)) if (n > 0) for (const id of chains.get(leaf) || []) on.add(id);
    for (const f of live) for (const id of chains.get(f) || []) on.add(id);
    for (const n of D.nodes) {
      if (n.kind === "actor") on.add(n.id);
      if (n.kind === "table" || n.kind === "external") {
        const by = touches.get(n.id);
        if (by ? [...by].some((f) => live.has(f)) : live.size > 0) for (const id of chains.get(n.id)) on.add(id);
      }
      // A hand-made box that points at code (Atlas `ref`, "path:line"): shown once those files exist.
      if (n.ref && !(kids.get(n.id) || []).length) {
        const refs = [].concat(n.ref).map((r) => fileId(String(r).replace(/:\d+$/, "")));
        const known = refs.filter((f) => N.has(f));
        if (known.length ? known.every((f) => live.has(f)) : live.size > 0) for (const id of chains.get(n.id)) on.add(id);
      }
    }
    return on;
  }
  let VIS = null, EVER = null, FIRST = null; // per step: boxes shown, shown at any step so far; per box: first step shown
  const ready = () => {
    if (VIS) return;
    VIS = F.map((_, i) => visibleAt(i)); EVER = []; FIRST = new Map();
    let e = new Set(); VIS.forEach((v, i) => { for (const id of v) if (!FIRST.has(id)) FIRST.set(id, i); e = new Set([...e, ...v]); EVER.push(e); });
  };
  // When each box last changed, at every step (for the fading "recent work" glow and the +lines label).
  const LAST = []; { let m = new Map(); for (const fr of F) { m = new Map(m); for (const [id, c] of Object.entries(fr.changed)) m.set(id, { at: fr.i, ...c }); LAST.push(m); } }
  const edgesAt = (i, on) => ALL_EDGES.filter((e) => (e.s.startsWith("f:") && e.t.startsWith("f:") ? arrows[i].has(e.s + "|" + e.t) : on.has(e.s) && on.has(e.t)));
  // Cameos: each traced flow plays once, at the step where all its files exist. Many flows: only the full ones.
  const allBorn = F.flatMap((fr) => fr.flows_born), byId = new Map(TRACES.map((t) => [t.id, t]));
  const cameoIds = new Set(allBorn.filter((id) => byId.has(id) && (allBorn.length <= 12 || byId.get(id).level === "full")));
  const repoName = N.get(D.root)?.name || D.name || "This repo";
  const day = (d) => new Date(d).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  const dayYear = (d) => new Date(d).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const fmt = (n) => n.toLocaleString();
  const signed = (n) => (n > 0 ? "+" + fmt(n) : n < 0 ? "−" + fmt(-n) : "");

  // ---- The bar: what happened (headline + chips), where we are (scrubber over a lines-of-code sparkline), controls.
  const bar = document.createElement("div");
  bar.id = "tlx"; bar.setAttribute("role", "region"); bar.setAttribute("aria-label", "Time-lapse");
  bar.innerHTML = `<div class="tlx-top">
      <button id="tlxP" type="button" aria-label="Play" title="Play / pause (Space)">▶</button>
      <div id="tlxC"><b id="tlxT"></b><span id="tlxM"></span></div>
      <div id="tlxN" aria-live="off"></div>
    </div>
    <div class="tlx-track"><svg id="tlxG" preserveAspectRatio="none" aria-hidden="true"></svg><div id="tlxK" aria-hidden="true"></div>
      <input id="tlxR" type="range" min="0" max="${F.length - 1}" value="0" aria-label="Step"><div id="tlxTip" role="tooltip"></div></div>
    <div class="tlx-bot">
      <span class="tlx-keys">Space play · ← → one PR · Esc close</span>
      <span class="tlx-ctl">
        <select id="tlxS" aria-label="Speed" title="Speed"><option value="0.5">0.5×</option><option value="1" selected>1×</option><option value="2">2×</option><option value="4">4×</option></select>
        <label title="Play each traced flow once, when all its files exist"><input id="tlxF" type="checkbox" checked> Flows</label>
        <label title="Move the camera to where the work is"><input id="tlxW" type="checkbox" checked> Follow</label>
        <button id="tlxO" type="button" title="What this PR changed (C)" aria-expanded="false">Changes</button>
        <button id="tlxX" type="button" aria-label="Close the time-lapse" title="Close (Esc)">×</button>
      </span>
    </div>`;
  document.body.appendChild(bar);
  const card = document.createElement("div"); card.id = "tlxCard"; card.setAttribute("aria-live", "polite"); document.body.appendChild(card);
  const side = document.createElement("aside"); side.id = "tlxD"; side.setAttribute("aria-label", "What this PR changed"); document.body.appendChild(side);
  const $ = (id) => document.getElementById(id);
  const tlBtn = document.createElement("button");
  tlBtn.id = "tlB"; tlBtn.type = "button"; tlBtn.textContent = "Time-lapse"; tlBtn.title = `Watch the repo grow over ${F.length} commits`;
  document.querySelector("#find .bar").appendChild(tlBtn);

  // Sparkline of lines over time, day ticks, and a dot where each played flow becomes possible.
  { const W = 1000, H = 40, top = Math.max(1, ...F.map((f) => f.lines)), x = (i) => (F.length > 1 ? (i / (F.length - 1)) * W : 0);
    const pts = F.map((f, i) => `${x(i).toFixed(1)},${(H - (f.lines / top) * (H - 4)).toFixed(1)}`).join(" ");
    $("tlxG").setAttribute("viewBox", `0 0 ${W} ${H}`);
    $("tlxG").innerHTML = `<polygon class="area" points="0,${H} ${pts} ${W},${H}"/><polyline class="line" points="${pts}"/>`;
    let ticks = "", lastDay = "", lastLabel = -1e9;
    F.forEach((f, i) => {
      const d = f.date.slice(0, 10), pc = F.length > 1 ? (i / (F.length - 1)) * 100 : 0;
      if (d !== lastDay) { lastDay = d; const label = pc - lastLabel > 7; if (label) lastLabel = pc;
        ticks += `<i class="tick${label ? " lab" : ""}" style="left:${pc}%">${label ? `<em>${esc(day(f.date))}</em>` : ""}</i>`; }
      if (f.flows_born.some((id) => cameoIds.has(id))) ticks += `<i class="dot" style="left:${pc}%" title="A flow becomes possible"></i>`;
    });
    $("tlxK").innerHTML = ticks; }

  // ---- Painting a step onto the boxes already on the page (also after every repaint, through markFound).
  window.tlPaint = function tlPaint(animate) {
    if (!TL.on) return;
    const i = TL.at, on = TL.vis, last = LAST[i];
    for (const [id, el] of els) {
      const shown = on.has(id), ghost = !shown && TL.ever.has(id);
      el.classList.toggle("tl-off", !shown && !ghost);
      el.classList.toggle("tl-ghost", ghost);
      el.classList.remove("tl-born");
      if (animate && !tlReduced && shown && FIRST.get(id) === i) { void el.offsetWidth; el.classList.add("tl-born"); }
      // Recent work glows, fading over the next RECENT steps; for LABEL steps the box says what changed.
      const c = shown ? last.get(id) : null, age = c ? i - c.at : Infinity;
      const glow = age < RECENT ? 1 - age / RECENT : 0;
      el.style.setProperty("--tl-recent", glow.toFixed(2)); el.classList.toggle("tl-recent", glow > 0);
      const isNew = shown && i - (FIRST.get(id) ?? -1e9) < LABEL && N.get(id).kind !== "actor";
      const delta = c && age < LABEL ? [signed(c.add), c.del ? "−" + fmt(c.del) : ""].filter(Boolean).join(" ") : "";
      const label = [isNew ? "NEW" : "", delta].filter(Boolean).join(" · ");
      if (label) el.dataset.tlDelta = label; else delete el.dataset.tlDelta;
    }
  };
  // Open boxes wrap only their children shown so far (deepest first), so their outlines grow with the code.
  // The children never move; Esc (a repaint) gives every box its real size back.
  const fitted = new Map();
  let wasShown = new Set(); // boxes shown before this seek: only they animate to a new size
  function wrapOpenBoxes() {
    fitted.clear();
    const order = [...els.keys()].filter((id) => id !== D.root && isOpen(id) && TL.vis.has(id)).sort((a, b) => chains.get(b).length - chains.get(a).length);
    for (const id of order) {
      const rs = (kids.get(id) || []).filter((c) => TL.vis.has(c)).map((c) => fitted.get(c) || pos.get(c)).filter(Boolean);
      const el = els.get(id); if (!rs.length || !el) continue;
      const x = Math.min(...rs.map((r) => r.x)) - 20, y = Math.min(...rs.map((r) => r.y)) - headTop(id); // the header room fit.js gave it
      const r = { x, y, w: Math.max(...rs.map((r) => r.x + r.w)) + 20 - x, h: Math.max(...rs.map((r) => r.y + r.h)) + 20 - y };
      fitted.set(id, r);
      // A box that was hidden takes its size at once: no sliding in from an older size.
      const first = !wasShown.has(id);
      if (first) el.style.transition = "none";
      Object.assign(el.style, { left: r.x + "px", top: r.y + "px", width: r.w + "px", height: r.h + "px" });
      if (first) { void el.offsetWidth; el.style.transition = ""; }
    }
  }
  // Arrows: new ones draw in along their path, removed ones fade out (kept on the page until the next step).
  let drawn = new Map();
  function animateArrows(animate) {
    svg.querySelectorAll("path.tl-gone").forEach((p) => p.remove());
    const now = new Map([...svg.querySelectorAll("path.e")].map((p) => [p.getAttribute("d"), p]));
    if (animate && !tlReduced) {
      for (const [d, p] of now) if (!drawn.has(d)) { p.setAttribute("pathLength", "1"); p.classList.add("tl-draw"); }
      for (const [d, old] of drawn) if (!now.has(d)) { const g = old.cloneNode(); g.classList.remove("tl-draw"); g.classList.add("tl-gone"); svg.appendChild(g); }
    }
    drawn = new Map([...now].map(([d, p]) => [d, p.cloneNode()]));
  }

  // ---- The camera: around the boxes that changed in the last few steps, never tighter than a third of the
  // overview; the whole picture at the start, at the end, and for a few steps every 25.
  const boxOf = (ids) => {
    const rs = ids.map((id) => fitted.get(id) || pos.get(id)).filter(Boolean); if (!rs.length) return null;
    const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y));
    return { x, y, w: Math.max(...rs.map((r) => r.x + r.w)) - x, h: Math.max(...rs.map((r) => r.y + r.h)) - y };
  };
  const shownTop = () => [...els.keys()].filter((id) => TL.vis.has(id) && id !== D.root && visible(id) && (!isOpen(id) || fitted.has(id)));
  const overview = () => boxOf(shownTop()) || pos.get(D.root);
  const isOverview = (i) => i < 3 || i > F.length - 4 || i % 25 < 4;
  function focus(i) {
    const all = overview();
    if (isOverview(i)) return all;
    const ids = new Set(); for (let k = Math.max(0, i - 4); k <= i; k++) for (const id of Object.keys(F[k].changed)) if (TL.vis.has(id) && els.has(id)) ids.add(id);
    const b = boxOf([...ids]); if (!b) return all;
    const w = Math.max(b.w, all.w / 3), h = Math.max(b.h, all.h / 3), cx = b.x + b.w / 2, cy = b.y + b.h / 2;
    const x = Math.max(all.x, Math.min(all.x + all.w - w, cx - w / 2)), y = Math.max(all.y, Math.min(all.y + all.h - h, cy - h / 2));
    return { x, y, w: Math.min(w, all.w), h: Math.min(h, all.h) };
  }
  // Text stays readable when the camera is far out: names grow (up to 3×) and summaries hide.
  function camera(target, ease = 1, smooth = false) {
    const want = fitTo(target, 70, 1.4);
    cam = { k: cam.k + (want.k - cam.k) * ease, x: cam.x + (want.x - cam.x) * ease, y: cam.y + (want.y - cam.y) * ease };
    applyCam(smooth);
    const inv = Math.max(1, Math.min(3, 0.6 / cam.k));
    world.style.setProperty("--tl-inv", inv.toFixed(2)); document.body.classList.toggle("tlx-far", inv > 1.3);
    world.style.setProperty("--tl-pill", Math.max(1.4, Math.min(4, 1 / cam.k)).toFixed(2)); // flow step numbers: readable at any zoom
  }

  // ---- Headline, chips and the PR panel for the current step.
  function caption() {
    const fr = F[TL.at], prev = TL.at > 0 ? F[TL.at - 1] : { files: 0, lines: 0, boxes: 0 };
    $("tlxT").textContent = `${dayYear(fr.date)} · ${fr.pr ? "#" + fr.pr + " " : ""}${fr.title}`;
    $("tlxM").textContent = `${fr.author} · PR ${TL.at + 1} of ${F.length}${Object.keys(fr.changed).length ? "" : " · docs or tests only"}`;
    const chip = (n, what, d) => `<span class="chip"><b>${fmt(n)}</b> ${what}${d ? ` <em class="${d > 0 ? "up" : "down"}">${signed(d)}</em>` : ""}</span>`;
    $("tlxN").innerHTML = chip(fr.files, "files", fr.files - prev.files) + chip(fr.lines, "lines", fr.lines - prev.lines)
      + chip(fr.boxes, "boxes", fr.boxes - prev.boxes) + `<span class="chip"><b>${flowsSoFar[TL.at]}</b>/${allBorn.length} flows</span>`;
    $("tlxR").value = TL.at; $("tlxR").style.setProperty("--p", F.length > 1 ? (TL.at / (F.length - 1)) * 100 + "%" : "0%");
    if (side.classList.contains("on")) fillSide();
  }
  const commitOf = (i) => (D.history?.commits || []).find((c) => c.sh === F[i].sha);
  function fillSide() {
    const fr = F[TL.at], c = commitOf(TL.at), ST = { A: "added", M: "changed", D: "deleted", R: "moved" };
    const rows = (c?.files || []).slice().sort((a, b) => b.add + b.del - (a.add + a.del)).slice(0, 60).map((f) =>
      `<li><button type="button" data-file="${esc(f.p)}" ${N.has(fileId(f.p)) ? "" : "disabled"} title="${esc(ST[f.st] || f.st)}${f.from ? " from " + esc(f.from) : ""}">`
      + `<i class="st st-${esc(f.st)}">${esc(f.st)}</i><span class="p">${esc(f.p)}</span><span class="num">${f.add ? "+" + fmt(f.add) : ""} ${f.del ? "−" + fmt(f.del) : ""}</span></button></li>`).join("");
    const more = (c?.files?.length || 0) > 60 ? `<p class="more">and ${c.files.length - 60} more files</p>` : "";
    side.innerHTML = `<header><b>${fr.pr ? "#" + fr.pr + " " : ""}${esc(fr.title)}</b><button type="button" class="x" aria-label="Close">×</button></header>
      <p class="meta">${esc(dayYear(fr.date))} · ${esc(fr.author)} · <code>${esc(fr.sha)}</code></p>
      ${rows ? `<ul>${rows}</ul>${more}` : `<p class="none">No code on the map changed: docs, tests or content only.</p>`}
      <button type="button" class="tl" ${c ? "" : "disabled"}>Show in the commit timeline</button>`;
  }
  side.addEventListener("click", async (ev) => {
    const b = ev.target.closest("button"); if (!b) return;
    if (b.classList.contains("x")) return toggleSide(false);
    if (b.dataset.file) { pause(); const id = fileId(b.dataset.file); if (typeof viewCode === "function") viewCode(id); return; }
    if (b.classList.contains("tl")) {
      const at = (D.history?.commits || []).findIndex((c) => c.sh === F[TL.at].sha);
      await exit(); if (at > -1 && typeof setSpan === "function") setSpan(at, at); else flash("This commit isn't in the page's commit timeline.");
    }
  });
  function toggleSide(on = !side.classList.contains("on")) {
    side.classList.toggle("on", on); document.body.classList.toggle("tlx-side", on); $("tlxO").setAttribute("aria-expanded", String(on));
    if (on) { pause(); fillSide(); }
  }

  // ---- Opening and closing cards.
  const days = new Set(F.map((f) => f.date.slice(0, 10))).size, end = F[F.length - 1] || { files: 0, lines: 0, boxes: 0 };
  function showCard(kind) {
    if (!kind) { card.classList.remove("on"); return; }
    card.innerHTML = kind === "intro"
      ? `<small>Time-lapse</small><h2>${esc(repoName)}</h2><p>${F.length} merged PRs · ${esc(dayYear(F[0].date))} to ${esc(dayYear(end.date))} · ${days} days with commits</p><p class="hint">Press Space to play</p>`
      : `<small>${esc(dayYear(end.date))}</small><h2>${esc(repoName)} today</h2><p class="big"><b>${fmt(end.files)}</b> files · <b>${fmt(end.lines)}</b> lines · <b>${fmt(end.boxes)}</b> boxes · <b>${allBorn.length}</b> flows</p><p class="hint">Built in ${F.length} PRs over ${days} days</p>`;
    card.dataset.kind = kind; void card.offsetWidth; card.classList.add("on");
  }

  function seek(i, animate = false) {
    TL.at = Math.max(0, Math.min(F.length - 1, i));
    ready(); TL.vis = VIS[TL.at]; TL.ever = EVER[TL.at];
    D.edges = edgesAt(TL.at, TL.vis);
    renderEdges(); animateArrows(animate); tlPaint(animate); wrapOpenBoxes(); wasShown = new Set(TL.vis);
    // A jump (the slider, Play from the end, a seek by code) lands at once: no box keeps resizing or fading from
    // the step it left, or it would still be shrinking when the next step plays.
    if (!animate) for (const el of els.values()) for (const a of el.getAnimations()) a.finish();
    caption();
  }
  const stepMs = () => 30000 / F.length / TL.speed;
  const wait = (ms) => new Promise((done) => { TL.timer = setTimeout(done, ms); });

  // ---- Flow cameos: zoom onto the flow, light its boxes in order with big step numbers, zoom back out.
  const cameoBoxes = (trace) => [...new Set(trace.steps.map((s) => stepBox(s)).filter((b) => b && N.has(b)).map((b) => rep(b)))];
  function cameoStep(id, k) {
    const trace = byId.get(id), lit = new Map();
    TL.cameo = id; document.body.classList.add("tlx-cameo");
    for (const el of els.values()) { el.classList.remove("now"); delete el.dataset.flow; }
    trace.steps.slice(0, k + 1).forEach((s, j) => { const b = stepBox(s); const at = b && N.has(b) ? rep(b) : null; if (at) lit.set(at, [...(lit.get(at) || []), j + 1]); });
    for (const [at, list] of lit) { const el = els.get(at); if (el) el.dataset.flow = list.length > 3 ? `${list[0]}–${list[list.length - 1]}` : list.join(" · "); }
    const b = stepBox(trace.steps[k]); const now = b && N.has(b) ? els.get(rep(b)) : null; if (now) now.classList.add("now");
    $("tlxT").textContent = `${trace.title}: works end to end`;
    $("tlxM").textContent = `Every file this flow needs exists now · step ${k + 1} of ${trace.steps.length}: ${trace.steps[k].does || ""} · shown as it works today`;
  }
  function cameoClear() { TL.cameo = null; document.body.classList.remove("tlx-cameo"); for (const el of els.values()) { el.classList.remove("now"); delete el.dataset.flow; } seek(TL.at); }
  async function cameo(trace) {
    const box = boxOf(cameoBoxes(trace));
    if (TL.follow && box) camera(box, 1, true);
    for (let k = 0; k < trace.steps.length && TL.playing; k++) { cameoStep(trace.id, k); await wait((tlReduced ? 300 : 160) / TL.speed); }
    if (TL.playing) await wait(800 / TL.speed);
    cameoClear();
  }
  async function play() {
    if (TL.playing) return;
    TL.playing = true; $("tlxP").textContent = "❚❚"; $("tlxP").setAttribute("aria-label", "Pause"); showCard(null); toggleSide(false);
    if (TL.at >= F.length - 1) seek(0);
    while (TL.playing && TL.at < F.length - 1) {
      seek(TL.at + 1, true);
      if (TL.follow) camera(focus(TL.at), 1, true);
      const fr = F[TL.at];
      await wait(Object.keys(fr.changed).length ? stepMs() : stepMs() / 3);
      if (TL.cameos) for (const id of fr.flows_born) if (TL.playing && cameoIds.has(id)) await cameo(byId.get(id));
    }
    if (TL.playing && TL.at >= F.length - 1) { if (TL.follow) camera(overview(), 1, true); showCard("outro"); }
    pause();
  }
  function pause() { TL.playing = false; clearTimeout(TL.timer); $("tlxP").textContent = "▶"; $("tlxP").setAttribute("aria-label", "Play"); }
  async function enter() {
    if (TL.on) return;
    if (typeof endFlow === "function" && flow) endFlow();
    TL.saved = new Set(open);
    // Show the groups (the boxes that hold files) and everything above them; keep the groups themselves closed.
    open = new Set([D.root, ...D.nodes.filter((n) => (kids.get(n.id) || []).some((c) => N.get(c).kind !== "file")).map((n) => n.id)]);
    TL.on = true; document.body.classList.add("tlx"); wasShown = new Set(); drawn = new Map();
    await refresh(); seek(0); camera(overview(), 1); showCard("intro");
  }
  async function exit() {
    if (!TL.on) return;
    pause(); if (TL.cameo) cameoClear(); TL.on = false; showCard(null); toggleSide(false);
    document.body.classList.remove("tlx", "tlx-far", "tlx-cameo"); D.edges = ALL_EDGES; world.style.removeProperty("--tl-inv"); world.style.removeProperty("--tl-pill");
    for (const el of els.values()) { el.classList.remove("tl-off", "tl-ghost", "tl-born", "tl-recent"); delete el.dataset.tlDelta; el.style.removeProperty("--tl-recent"); }
    svg.querySelectorAll("path.tl-gone").forEach((p) => p.remove());
    open = TL.saved || new Set([D.root, ...D.open]); await refresh();
  }
  const scrub = (i) => { pause(); showCard(null); seek(i); if (TL.follow) camera(isOverview(i) ? overview() : focus(i), 1, true); };
  tlBtn.onclick = () => (TL.on ? exit() : enter());
  $("tlxP").onclick = () => (TL.playing ? pause() : play());
  $("tlxR").oninput = (ev) => scrub(+ev.target.value);
  $("tlxS").onchange = (ev) => { TL.speed = +ev.target.value; };
  $("tlxF").onchange = (ev) => { TL.cameos = ev.target.checked; };
  $("tlxW").onchange = (ev) => { TL.follow = ev.target.checked; if (!TL.follow) camera(overview(), 1, true); };
  $("tlxX").onclick = exit;
  $("tlxO").onclick = () => toggleSide();
  // Hovering the scrubber names the PR under the pointer.
  $("tlxR").addEventListener("pointermove", (ev) => {
    const r = ev.currentTarget.getBoundingClientRect(), p = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)), i = Math.round(p * (F.length - 1)), fr = F[i];
    const tip = $("tlxTip"); tip.textContent = `${day(fr.date)} · ${fr.pr ? "#" + fr.pr + " " : ""}${fr.title}`;
    tip.style.left = Math.max(80, Math.min(r.width - 80, p * r.width)) + "px"; tip.classList.add("on");
  });
  $("tlxR").addEventListener("pointerleave", () => $("tlxTip").classList.remove("on"));
  addEventListener("keydown", (ev) => {
    if (!TL.on || ev.target.closest?.("input[type=search],textarea,select")) return;
    if (ev.key === "Escape") { ev.stopImmediatePropagation(); if (side.classList.contains("on")) toggleSide(false); else exit(); }
    else if (ev.key === " ") { ev.preventDefault(); TL.playing ? pause() : play(); }
    else if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") { ev.preventDefault(); ev.stopImmediatePropagation(); scrub(TL.at + (ev.key === "ArrowRight" ? 1 : -1)); }
    else if (ev.key === "c" || ev.key === "C") { ev.preventDefault(); toggleSide(); }
  }, true);

  // ---- For checks and the video recorder.
  window.__timelapse = {
    steps: F.length, enter, exit, play, pause, cameos: [...cameoIds],
    seek: (i) => seek(i, false), seekAnimated: (i) => seek(i, true),
    frame: overview, focus: (i) => focus(i), cameoFrame: (id) => boxOf(cameoBoxes(byId.get(id))) || overview(),
    camera: (target, ease = 1) => camera(target, ease),
    card: showCard, side: toggleSide,
    cameoSteps: (id) => byId.get(id).steps.length, cameoStep, cameoClear,
    born: (i) => F[i].flows_born.filter((id) => cameoIds.has(id)), changed: (i) => Object.keys(F[i].changed).length,
    state: () => ({ at: TL.at, shown: [...els.keys()].filter((id) => TL.vis.has(id)).sort(), ghosts: [...els.keys()].filter((id) => !TL.vis.has(id) && TL.ever.has(id)).sort(),
                    edges: D.edges.length, caption: $("tlxT").textContent, counters: $("tlxN").textContent }),
  };
}
