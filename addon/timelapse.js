// ---- Time-lapse (local add-on): the repo growing, one step per first-parent commit, on today's map. ----
// TIMELINE comes from scripts/timeline.py. The layout never moves: each step only shows, hides, pulses and ghosts
// boxes, and swaps which arrows are drawn. Every step's state is worked out from scratch, so seeking is exact.
const TL_DATA = (typeof TIMELINE !== "undefined" && TIMELINE) || null;
const TL = { on: false, at: 0, playing: false, timer: null, speed: 1, cameos: true, vis: new Set(), ever: new Set(), saved: null };
const tlReduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
if (TL_DATA) {
  const F = TL_DATA.frames, ALL_EDGES = D.edges;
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
  let VIS = null, EVER = null; // per step: boxes shown, and boxes shown at any step up to it
  const ready = () => { if (VIS) return; VIS = F.map((_, i) => visibleAt(i)); EVER = []; let e = new Set(); for (const v of VIS) { e = new Set([...e, ...v]); EVER.push(e); } };
  const edgesAt = (i, on) => ALL_EDGES.filter((e) => (e.s.startsWith("f:") && e.t.startsWith("f:") ? arrows[i].has(e.s + "|" + e.t) : on.has(e.s) && on.has(e.t)));
  // Cameos: each traced flow plays once, at the step where all its files exist. Many flows: only the full ones.
  const allBorn = F.flatMap((fr) => fr.flows_born), byId = new Map(TRACES.map((t) => [t.id, t]));
  const cameoIds = new Set(allBorn.filter((id) => byId.has(id) && (allBorn.length <= 12 || byId.get(id).level === "full")));

  const bar = document.createElement("div");
  bar.id = "tlx"; bar.setAttribute("role", "region"); bar.setAttribute("aria-label", "Time-lapse");
  bar.innerHTML = `<button id="tlxP" type="button" aria-label="Play">▶</button>
    <input id="tlxR" type="range" min="0" max="${F.length - 1}" value="0" aria-label="Step">
    <div id="tlxC"><b id="tlxT"></b><span id="tlxM"></span><span id="tlxN"></span></div>
    <select id="tlxS" aria-label="Speed"><option value="0.5">0.5×</option><option value="1" selected>1×</option><option value="2">2×</option><option value="4">4×</option></select>
    <label title="Play each traced flow once, when all its files exist"><input id="tlxF" type="checkbox" checked> Flows</label>
    <button id="tlxO" type="button" title="Open this commit in the commit timeline">Open commit</button>
    <button id="tlxX" type="button" aria-label="Close the time-lapse">×</button>`;
  document.body.appendChild(bar);
  const $ = (id) => document.getElementById(id);
  const tlBtn = document.createElement("button");
  tlBtn.id = "tlB"; tlBtn.type = "button"; tlBtn.textContent = "Time-lapse"; tlBtn.title = `Watch the repo grow over ${F.length} commits`;
  document.querySelector("#find .bar").appendChild(tlBtn);
  const day = (d) => new Date(d).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });

  // Paint step i onto the boxes already on the page (called after every repaint too, through markFound).
  window.tlPaint = function tlPaint(animate) {
    if (!TL.on) return;
    const i = TL.at, fr = F[i], on = TL.vis, before = i > 0 ? EVER[i - 1] : new Set();
    for (const [id, el] of els) {
      const shown = on.has(id), ghost = !shown && TL.ever.has(id);
      el.classList.toggle("tl-off", !shown && !ghost);
      el.classList.toggle("tl-ghost", ghost);
      el.classList.remove("tl-born", "tl-pulse");
      if (animate && !tlReduced && shown && !before.has(id)) { void el.offsetWidth; el.classList.add("tl-born"); }
      const c = fr.changed[id];
      if (animate && !tlReduced && c && shown) {
        el.style.setProperty("--tl-heat", Math.min(1, Math.log10(1 + c.add + c.del) / 3.5).toFixed(2)); void el.offsetWidth; el.classList.add("tl-pulse");
      }
    }
  };
  function seek(i, animate = false) {
    TL.at = Math.max(0, Math.min(F.length - 1, i));
    ready(); TL.vis = VIS[TL.at]; TL.ever = EVER[TL.at];
    D.edges = edgesAt(TL.at, TL.vis);
    renderEdges(); tlPaint(animate);
    const fr = F[TL.at];
    $("tlxR").value = TL.at;
    $("tlxT").textContent = `${day(fr.date)} · ${fr.pr ? "#" + fr.pr + " " : ""}${fr.title}`;
    $("tlxM").textContent = `${fr.author} · step ${TL.at + 1} of ${F.length}`;
    $("tlxN").textContent = `${fr.files} files · ${fr.lines.toLocaleString()} lines · ${fr.boxes} boxes · ${flowsSoFar[TL.at]} of ${allBorn.length} flows possible`;
  }
  const stepMs = () => 30000 / F.length / TL.speed;
  const wait = (ms) => new Promise((done) => { TL.timer = setTimeout(done, ms); });
  async function cameo(trace) {
    $("tlxT").textContent = `Now possible: ${trace.title}`;
    $("tlxM").textContent = "shown as it works today";
    const lit = new Map();
    for (let k = 0; k < trace.steps.length && TL.playing; k++) {
      const box = stepBox(trace.steps[k]), at = box && N.has(box) ? rep(box) : null;
      for (const el of els.values()) el.classList.remove("now");
      if (at && els.get(at)) { lit.set(at, [...(lit.get(at) || []), k + 1]); const el = els.get(at); el.dataset.flow = lit.get(at).join(" · "); el.classList.add("now"); }
      await wait((tlReduced ? 300 : 150) / TL.speed);
    }
    await wait(700 / TL.speed);
    for (const [id] of lit) { const el = els.get(id); if (el) { delete el.dataset.flow; el.classList.remove("now"); } }
  }
  async function play() {
    if (TL.playing) return;
    TL.playing = true; $("tlxP").textContent = "❚❚"; $("tlxP").setAttribute("aria-label", "Pause");
    if (TL.at >= F.length - 1) seek(0);
    while (TL.playing && TL.at < F.length - 1) {
      seek(TL.at + 1, true);
      const fr = F[TL.at];
      await wait(Object.keys(fr.changed).length ? stepMs() : stepMs() / 2);
      if (TL.cameos) for (const id of fr.flows_born) if (TL.playing && cameoIds.has(id)) await cameo(byId.get(id));
      if (TL.playing) seek(TL.at);
    }
    pause();
  }
  function pause() { TL.playing = false; clearTimeout(TL.timer); $("tlxP").textContent = "▶"; $("tlxP").setAttribute("aria-label", "Play"); }
  async function enter() {
    if (TL.on) return;
    if (typeof endFlow === "function" && flow) endFlow();
    TL.saved = new Set(open);
    // Show the groups (the boxes that hold files) and everything above them; keep the groups themselves closed.
    open = new Set([D.root, ...D.nodes.filter((n) => (kids.get(n.id) || []).some((c) => N.get(c).kind !== "file")).map((n) => n.id)]);
    TL.on = true; document.body.classList.add("tlx");
    await refresh(); fitAll(); seek(0);
  }
  async function exit() {
    if (!TL.on) return;
    pause(); TL.on = false; document.body.classList.remove("tlx"); D.edges = ALL_EDGES;
    for (const el of els.values()) el.classList.remove("tl-off", "tl-ghost", "tl-born", "tl-pulse");
    open = TL.saved || new Set([D.root, ...D.open]); await refresh();
  }
  tlBtn.onclick = () => (TL.on ? exit() : enter());
  $("tlxP").onclick = () => (TL.playing ? pause() : play());
  $("tlxR").oninput = (ev) => { pause(); seek(+ev.target.value); };
  $("tlxS").onchange = (ev) => { TL.speed = +ev.target.value; };
  $("tlxF").onchange = (ev) => { TL.cameos = ev.target.checked; };
  $("tlxX").onclick = exit;
  $("tlxO").onclick = async () => {
    const sha = F[TL.at].sha, at = (D.history?.commits || []).findIndex((c) => c.sh === sha);
    await exit(); if (at > -1 && typeof setSpan === "function") setSpan(at, at); else flash("This commit isn't in the page's commit timeline.");
  };
  addEventListener("keydown", (ev) => {
    if (!TL.on || ev.target.closest?.("input[type=search],textarea,select")) return;
    if (ev.key === "Escape") { ev.stopImmediatePropagation(); exit(); }
    else if (ev.key === " ") { ev.preventDefault(); TL.playing ? pause() : play(); }
    else if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") { ev.preventDefault(); ev.stopImmediatePropagation(); pause(); seek(TL.at + (ev.key === "ArrowRight" ? 1 : -1)); }
  }, true);
  // For checks and recording: step without animation, read what's shown.
  window.__timelapse = {
    steps: F.length, enter, exit, play, pause, cameos: [...cameoIds],
    seek: (i) => seek(i, false),
    state: () => ({ at: TL.at, shown: [...els.keys()].filter((id) => TL.vis.has(id)).sort(), ghosts: [...els.keys()].filter((id) => !TL.vis.has(id) && TL.ever.has(id)).sort(),
                    edges: D.edges.length, caption: $("tlxT").textContent, counters: $("tlxN").textContent }),
  };
}
