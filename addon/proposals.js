// ---- Proposals (local add-on): planned modules, not built, drawn next to the real system. ----
// A planned part is a box with a name and a job. It has no code, so nothing here ever shows code for it:
// its details are the spec words it comes from. A banner says what is planned, how much of it is quoted
// from the spec, and what is still open; one switch hides every proposal and its arrows.
const PLANS = (typeof PROPOSALS !== "undefined" && PROPOSALS) || [];
const BUILT = { built: "Built as planned", differs: "Built, but different from the plan", missing: "Not built yet" };
const planOfBox = (id) => PLANS.find((p) => p.parts[id] || p.system === id);
const specWords = (x) => (x.assumed ? `<p class="spec as"><b>Assumed</b> ${esc(x.assumed)}</p>`
  : x.quote ? `<p class="spec"><b>From the spec</b> <span class="mono">${esc(x.source || "")}</span><q>${esc(x.quote)}</q></p>` : "");
// ---- The data side: types, what moves at each step, who holds what. ----
const planOf = (name) => PLANS.find((p) => p.name === name) || PLANS[0];
const ORIGIN = { api: "from the API", host: "in the host's code", planned: "planned" };
// The declared types an expression names ("Page<Equipment>", "Note[]", "Equipment, Note | null").
function typesIn(plan, expr) {
  let rest = String(expr || ""); const found = [];
  if (/^[a-z][a-z ]*:/.test(rest)) return found;
  for (const t of [...(plan?.types || [])].sort((a, b) => b.name.length - a.name.length)) {
    const at = rest.indexOf(t.name);
    if (at >= 0 && !/\w/.test(rest[at - 1] || "") && !/\w/.test(rest[at + t.name.length] || "")) { found.push(t); rest = rest.split(t.name).join(" "); }
  }
  return found;
}
// One type as a small table. `hit` fields are read at this step, `chg` fields are changed; the rest fold away.
// With a sample row (`sample`: "Type.field" -> value), a field that has a value shows it in place of its note.
function typeCard(t, hit = new Set(), chg = new Set(), sample = null) {
  const val = (f) => sample && Object.hasOwn(sample, `${t.name}.${f.name}`) ? sample[`${t.name}.${f.name}`] : undefined;
  const third = (f) => val(f) !== undefined ? `<td class="sv"${f.note ? ` title="${esc(f.note)}"` : ""}>${esc(String(val(f)))}${chg.has(f.name) ? " <b>changed</b>" : ""}</td>`
    : `<td>${f.values ? f.values.map(esc).join(" · ") : esc(f.note || "")}${chg.has(f.name) ? " <b>changed</b>" : ""}</td>`;
  const row = (f) => `<tr class="${chg.has(f.name) ? "chg" : hit.has(f.name) ? "hit" : ""}"><td>${esc(f.name)}${f.optional ? "?" : ""}</td>`
    + `<td>${esc(f.type)}${f.nullable ? " | null" : ""}</td>${third(f)}</tr>`;
  const lit = t.fields.filter((f) => hit.has(f.name) || chg.has(f.name)), rest = t.fields.filter((f) => !lit.includes(f));
  const fold = lit.length && rest.length > 3;
  return `<div class="ty" data-type="${esc(t.name)}"><p><b>${esc(t.name)}</b><i>${ORIGIN[t.origin] || ""}</i>${t.summary ? `<span>${esc(t.summary)}</span>` : ""}</p>`
    + `<table>${(fold ? lit : t.fields).map(row).join("")}</table>`
    + (fold ? `<details><summary>${rest.length} more field${rest.length === 1 ? "" : "s"}</summary><table>${rest.map(row).join("")}</table></details>` : "") + `</div>`;
}
// Under a flow step: what it takes in and gives out; for the current step, the types themselves, with the
// fields this step reads or changes marked, and the state it touches.
// A plan that carries meaning (a sample row, or a why on a flow) shows less: a step that is not current is one
// line, and the current step adds its example, its picture and what it takes and gives. The type cards, the spec
// words and the state sit behind one "Show data" control, which stays as it is while the reader steps.
const richPlan = (plan) => !!plan && !!(plan.sample || (plan.flows || []).some((f) => f.why));
const isRich = (t) => !!t?.planned && richPlan(planOf(t.proposal));
let dataOpen = false;
function dataOf(step, plan, sample) {
  const names = (list) => (list || []).map((x) => { const dot = x.lastIndexOf("."), owner = x.slice(0, dot); return plan.types.some((t) => t.name === owner) ? [owner, x.slice(dot + 1)] : [null, x]; });
  const uses = names(step.uses), changes = names(step.changes);
  const shown = new Map(); // type -> card, in / out first, then the owners of the fields it touches
  for (const t of [...typesIn(plan, step.in), ...typesIn(plan, step.out), ...[...uses, ...changes].map(([owner]) => plan.types.find((t) => t.name === owner)).filter(Boolean)]) {
    if (!shown.has(t.name)) shown.set(t.name, typeCard(t, new Set(uses.filter(([o]) => o === t.name).map(([, f]) => f)), new Set(changes.filter(([o]) => o === t.name).map(([, f]) => f)), sample));
  }
  const held = (pairs, verb) => pairs.filter(([owner]) => !owner).map(([, name]) => { const st = plan.state.find((x) => x.name === name); return st ? `<span class="st${verb === "changes" ? " chg" : ""}">${verb} <b>${esc(name)}</b>: ${esc(st.type.replace(/^[a-z ]+:\s*/, ""))}${st.derived ? " (worked out, not stored)" : ""}${sample && Object.hasOwn(sample, name) ? ` <span class="sv">${esc(String(sample[name]))}</span>` : ""}</span>` : ""; }).join("");
  const state = held(changes, "changes") + held(uses, "reads");
  const store = step.store && plan.stores[step.box] ? `<span class="st store">rests in <b>${esc(plan.stores[step.box].name)}</b> (${esc(plan.stores[step.box].kind)})</span>` : "";
  return store + (state ? `<div class="sts">${state}</div>` : "") + [...shown.values()].join("");
}
// A rule step's picture: a bar from 0 to 100, a labelled tick per mark, the stretch between them shaded and named.
function pictureBar(p) {
  const marks = (p.marks || []).filter((m) => Number.isFinite(+m.value)).map((m) => ({ label: m.label, v: +m.value, raw: m.value })).sort((a, b) => a.v - b.v);
  if (!marks.length) return "";
  // percent runs 0 to 100; any other unit runs to a quarter past its highest mark
  const full = p.unit === "%" ? 100 : Math.max(1, marks[marks.length - 1].v * 1.25);
  for (const m of marks) m.v = Math.max(0, Math.min(100, (m.v / full) * 100));
  const lo = marks[0].v, hi = marks[marks.length - 1].v, unit = p.unit ? (p.unit === "%" ? "%" : " " + p.unit) : "", text = (m) => `${m.label} ${m.raw}${unit}`;
  // the lowest mark's label sits above the bar and every other mark gets its own row below, so labels never meet
  const at = (m, i) => (marks.length > 1 && i === 0 ? (m.v > 24 ? `right:${100 - m.v}%` : "left:0") : m.v < 76 ? `left:${m.v}%` : "right:0");
  const edge = marks.slice(0, 1), mid = marks.slice(1);
  const tag = (m) => `<span class="mk" style="${at(m, marks.indexOf(m))}">${esc(text(m))}</span>`;
  const c = (lo + hi) / 2, gapAt = c < 14 ? "left:0" : c > 86 ? "right:0" : `left:${c}%;transform:translateX(-50%)`;
  return `<div class="pic" role="img" aria-label="${esc([...marks.map(text), p.gap || ""].filter(Boolean).join(", "))}">`
    + `<div class="pl">${edge.map(tag).join("")}</div>`
    + `<div class="pb"><span class="pg" style="left:${lo}%;width:${hi - lo}%"></span>${marks.map((m) => `<span class="pt" style="left:${m.v}%"></span>`).join("")}</div>`
    + mid.map((m) => `<div class="pl">${tag(m)}</div>`).join("")
    + (p.gap ? `<div class="pl"><span class="gp" style="${gapAt}">${esc(p.gap)}</span></div>` : "") + `</div>`;
}
function stepNow(step) {
  const plan = planOf(flow.proposal);
  let html = step.example ? `<em class="ex">${esc(step.example)}</em>` : "";
  if (step.picture?.kind === "bar") html += pictureBar(step.picture);
  const io = [step.in && `takes ${esc(step.in)}`, step.out && `gives ${esc(step.out)}`].filter(Boolean).join(" · ");
  if (io) html += `<em class="io">${io}</em>`;
  const more = specWords(step) + (stepBox(step) ? "" : `<small>not a box on the map</small>`) + (plan ? dataOf(step, plan, plan.sample?.values) : "");
  return html + `<button type="button" class="fold" data-fold="1" aria-expanded="${dataOpen}">${dataOpen ? "Hide data" : "Show data"}</button>`
    + (dataOpen ? `<div class="dat">${more}</div>` : "");
}
function stepData(step, current) {
  if (isRich(flow)) return current ? stepNow(step) : "";
  if (!flow || !(step.in || step.out || step.uses || step.changes)) return "";
  const plan = planOf(flow.proposal);
  const html = step.in || step.out ? `<em class="io">${step.in ? `<span>in</span> ${esc(step.in)}` : ""}${step.in && step.out ? " &nbsp;→&nbsp; " : ""}${step.out ? `<span>out</span> ${esc(step.out)}` : ""}</em>` : "";
  if (!current || !plan) return html;
  return html + dataOf(step, plan, null);
}
// The first screen: what is being built, for whom, the flows to play, the order, what goes first, the data.
const topBoxes = () => D.nodes.filter((n) => n.parent === D.root).map((n) => n.id);
// The overview sits along the bottom when that leaves the map clearly larger than a panel on the right would.
function dockOverview() {
  const b = boundsOf(topBoxes()); codeBox.classList.add("ov"); if (!b) return;
  const size = (low) => { codeBox.classList.toggle("low", low); const { vw, vh } = freeView(), pad = low ? 70 : 160; return Math.min(1.05, (vw - pad) / b.w, (vh - pad) / b.h); };
  const side = size(false), low = size(true);
  codeBox.classList.toggle("low", low > side * 1.15);
}
function showOverview() {
  if (!PLANS.length) return;
  flow = null; found = new Set(); codeBox.dataset.id = ""; codeBox.classList.remove("flow"); codeN.innerHTML = ""; showCode(null);
  codeT.textContent = PLANS.length === 1 ? (PLANS[0].title || PLANS[0].name) : "The plan";
  codeM.innerHTML = PLANS.map((p) => {
    const o = p.overview || {}, list = (items, tag = "ul") => (items?.length ? `<${tag} class="ov">${items.map((x) => `<li>${x.name ? `<b>${esc(x.name)}</b> ${esc(x.wants)}` : esc(x.text)}</li>`).join("")}</${tag}>` : "");
    const built = p.built ? `<p class="planned-note">Compared with the code: ${p.built.counts.built} built as planned · ${p.built.counts.differs} different · ${p.built.counts.missing} missing${p.built.extra?.length ? ` · ${p.built.extra.length} not in the plan` : ""}</p>` : "";
    return `<div id="overview"><p class="w">Plan · ${esc(p.status)} · not built · ${p.quoted} quoted from ${esc(p.spec.join(", "))}, ${p.assumed} assumed</p>`
      + (o.problem ? `<p class="lead">${esc(o.problem.text)}</p>` : "") + built
      + (o.users?.length ? `<h4>Who it is for</h4>${list(o.users)}` : "")
      + `<h4>Flows: press one to play it</h4><ol class="ov flows">${p.flows.map((f) => `<li><button type="button" class="play" data-play="${esc(f.id)}">${esc(f.title)}${f.why ? `<small class="why">${esc(f.why)}</small>` : ""}</button></li>`).join("")}</ol>`
      + (o.build_order?.length ? `<h4>Build order</h4>${list(o.build_order, "ol")}` : "")
      + (o.cut_first ? `<h4>If time runs short</h4><p>${esc(o.cut_first.text)}</p>` : "")
      + (o.decisions?.length ? `<h4>Already decided</h4>${list(o.decisions)}` : "")
      + `<h4>Data: ${p.types.length} types</h4>${p.types.map((t) => `<details class="tyd"><summary><b>${esc(t.name)}</b> · ${t.fields.length} fields · ${ORIGIN[t.origin] || ""}</summary>${typeCard(t)}</details>`).join("")}`
      + (p.unused?.length ? `<p class="w">Not used by this plan: ${p.unused.map((u) => `<span class="mono" title="${esc(u.why)}">${esc(u.field)}</span>`).join(", ")}</p>` : "")
      + (p.contract_only ? `<p class="w">The API is known from its contract only. Where it stores data is not known.</p>` : "") + `</div>`;
  }).join("");
  codeBox.classList.add("on"); dockOverview(); markFound();
  if (pos.size) reveal(topBoxes(), null);
}
// While a flow plays: a chip between the last step's box and this one, saying what moves across.
function dataChip() {
  document.getElementById("dflow")?.remove();
  if (!flow || !flowAt) return;
  const cur = flow.steps[flowAt], prev = flow.steps[flowAt - 1];
  // what arrives here: its input; or the fields it changes; or what the step before gave out (never an error outcome)
  const moved = cur.in || (cur.changes || []).join(", ") || (/^error:/.test(prev.out || "") ? "" : prev.out);
  const a = stepBox(prev) && rep(stepBox(prev)), b = stepBox(cur) && rep(stepBox(cur));
  if (!moved || !a || !b || a === b || !pos.get(a) || !pos.get(b)) return;
  const ra = pos.get(a), rb = pos.get(b), mid = (r) => [r.x + r.w / 2, r.y + r.h / 2], [ax, ay] = mid(ra), [bx, by] = mid(rb);
  // the point between the two boxes' facing edges, so the chip sits in the gap and not on a box
  const gapX = bx > ax ? (ra.x + ra.w + rb.x) / 2 : (rb.x + rb.w + ra.x) / 2, gapY = by > ay ? (ra.y + ra.h + rb.y) / 2 : (rb.y + rb.h + ra.y) / 2;
  const sideways = Math.abs(bx - ax) - (ra.w + rb.w) / 2 > Math.abs(by - ay) - (ra.h + rb.h) / 2;
  const x = sideways ? gapX : (ax + bx) / 2, y = sideways ? (ay + by) / 2 : gapY;
  const text = String(moved).replace(/^[a-z ]+:\s*/, ""), label = text.length > 44 ? text.slice(0, 43) + "…" : text, w = label.length * 7 + 44;
  let arrow = sideways ? (bx > ax ? "→" : "←") : by > ay ? "↓" : "↑", cx = x, cy = y;
  // too wide for the gap between the two boxes: sit just above the box it arrives at instead
  const gap = sideways ? Math.abs(bx - ax) - (ra.w + rb.w) / 2 : Math.abs(by - ay) - (ra.h + rb.h) / 2;
  if (sideways ? w > gap - 8 : 28 > gap - 8) {
    let top = b; while (N.get(top)?.parent && N.get(top).parent !== D.root && pos.get(N.get(top).parent)) top = N.get(top).parent;
    cx = Math.max(pos.get(top).x + w / 2, Math.min(rb.x + rb.w / 2, pos.get(top).x + pos.get(top).w - w / 2)); cy = pos.get(top).y - 20; arrow = "↓";
  }
  svg.insertAdjacentHTML("beforeend", `<g id="dflow" data-from="${esc(a)}" data-to="${esc(b)}"><rect x="${cx - w / 2}" y="${cy - 14}" width="${w}" height="28" rx="14"/><text x="${cx}" y="${cy + 4.5}" text-anchor="middle">${esc(label)} ${arrow}</text></g>`);
}

// The details of a box: for a planned part, its spec words and the file names the spec gives (as names only);
// for a real box, the proposals that will call into it.
function proposalInfo(id) {
  const plan = planOfBox(id);
  const stored = PLANS.find((p) => p.stores?.[id]);
  if (stored) {
    const st = stored.stores[id];
    return `<p class="planned-note">Where the data rests: ${esc(st.kind)}, at <span class="mono">${esc(st.file)}:${st.line}</span>.</p>`
      + st.holds.map((name) => typeCard(stored.types.find((t) => t.name === name))).join("");
  }
  if (plan && plan.parts[id]) {
    const part = plan.parts[id], status = plan.built?.parts?.[id];
    let html = (status ? `<p class="planned-note built-${esc(status.status)}">${BUILT[status.status]}${status.note ? `: ${esc(status.note)}` : ""}</p>`
      : `<p class="planned-note">Planned, not built: there is no code for this yet.</p>`) + specWords(part);
    const holds = plan.state.filter((x) => x.box === id);
    if (holds.length) html += `<div class="c"><span class="l">Holds</span><span class="t">${holds.map((x) => `<span class="mono">${esc(x.name)}</span>: ${esc(x.type.replace(/^[a-z ]+:\s*/, ""))}${x.derived ? ` (worked out from ${x.from.map(esc).join(", ")})` : x.initial ? ` (starts ${esc(x.initial)})` : ""}`).join("<br>")}</span></div>`;
    if (part.files?.length) html += `<div class="c"><span class="l">The spec plans</span><span class="t mono">${part.files.map(esc).join(", ")}</span></div>`;
    const out = plan.attachments.filter((a) => a.from === id);
    if (out.length) html += `<div class="c"><span class="l">Will call</span><span class="t">${out.map((a) => `<span class="mono">${esc(a.route || a.label || "")}</span> in ${esc(a.file)}`).join("; ")}</span></div>`;
    return html;
  }
  if (plan && plan.system === id) {
    return `<p class="planned-note">Proposal: planned, not built. ${plan.quoted} parts quoted from the spec, ${plan.assumed} assumed.</p>`
      + `<div class="c"><span class="l">Spec</span><span class="t mono">${plan.spec.map(esc).join(", ")}</span></div>`;
  }
  const n = N.get(id), uses = PLANS.flatMap((p) => p.attachments.filter((a) => n?.kind === "file" ? a.file === n.path : chains.get(fileId(a.file))?.includes(id)).map((a) => [p, a]));
  return uses.length ? `<div class="c"><span class="l">Planned use</span><span class="t">${uses.map(([p, a]) => `proposal ${esc(p.name)}: <span class="mono">${esc(a.route || a.label || "")}</span>`).join("; ")}</span></div>` : "";
}
// A planned step's panel: its sentence and the spec words; no code pane. In a plan that carries meaning the spec
// words sit in the step's "Show data" fold instead, and the code pane stays closed.
function showPlan(step) {
  if (isRich(flow) && flow.steps.includes(step)) { codeB.innerHTML = `<div class="plan" hidden></div>`; codeB.style.display = "none"; codeBox.classList.add("nocode"); return; }
  codeB.innerHTML = `<div class="plan"><p class="planned-note">Planned step: there is no code for this yet.</p>${specWords(step)}</div>`;
  codeB.style.display = "";
}

// The banner, the switch and the questions.
let plansShown = true;
const isPlanned = (id) => !!proposalOf(id);
if (PLANS.length) {
  const bar = document.createElement("div");
  bar.id = "plans"; bar.setAttribute("role", "status");
  const open = PLANS.reduce((n, p) => n + p.questions.filter((q) => !q.answer).length, 0);
  bar.innerHTML = `<b>${PLANS.length === 1 ? `Proposal: ${esc(PLANS[0].name)}` : `${PLANS.length} proposals`}</b><span>not built</span>`
    + `<span>${PLANS.reduce((n, p) => n + p.quoted, 0)} quoted from the spec · ${PLANS.reduce((n, p) => n + p.assumed, 0)} assumed</span>`
    + (PLANS.some((p) => p.built) ? `<span id="plansB">${PLANS.reduce((n, p) => n + (p.built?.counts.built || 0), 0)} built · ${PLANS.reduce((n, p) => n + (p.built?.counts.differs || 0), 0)} different · ${PLANS.reduce((n, p) => n + (p.built?.counts.missing || 0), 0)} missing</span>` : "")
    + `<button type="button" id="plansO">Overview</button>`
    + `<button type="button" id="plansQ"${open ? "" : " disabled"}>${open} question${open === 1 ? "" : "s"} open</button>`
    + `<button type="button" id="plansT" aria-pressed="true">Hide proposals</button>`;
  document.body.appendChild(bar);
  document.getElementById("plansO").onclick = showOverview;
  const realEdges = D.edges;
  document.getElementById("plansT").onclick = async (ev) => {
    plansShown = !plansShown;
    ev.target.textContent = plansShown ? "Hide proposals" : "Show proposals"; ev.target.setAttribute("aria-pressed", String(plansShown));
    document.body.classList.toggle("plans-off", !plansShown);
    D.edges = plansShown ? realEdges : realEdges.filter((e) => !isPlanned(e.s) && !isPlanned(e.t));
    if (flow?.planned && !plansShown) endFlow();
    renderEdges(); markFound();
  };
  document.getElementById("plansQ").onclick = () => {
    flow = null; codeBox.dataset.id = ""; codeBox.classList.remove("flow", "ov", "low"); codeN.innerHTML = ""; showCode(null);
    codeT.textContent = "Open questions";
    codeM.innerHTML = PLANS.map((p) => `<p class="w">Proposal ${esc(p.name)}</p><ol class="qs">${p.questions.filter((q) => !q.answer)
      .map((q) => `<li><b>${esc(q.q)}</b><small>${esc(q.why || "")}</small></li>`).join("")}</ol>`).join("");
    codeBox.classList.add("on");
  };
}
// After every repaint: real boxes a proposal will call get a "used by" marker.
function markPlanned() {
  if (!PLANS.length) return;
  const used = new Map();
  for (const p of PLANS) for (const a of p.attachments) {
    const id = fileId(a.file); if (!N.has(id)) continue;
    const at = rep(id); (used.get(at) || used.set(at, new Set()).get(at)).add(p.name);
  }
  for (const [id, el] of els) {
    if (plansShown && used.has(id)) el.dataset.used = "used by " + [...used.get(id)].join(", "); else delete el.dataset.used;
    const status = PLANS.map((p) => p.built?.parts?.[id]).find(Boolean);
    if (status) el.dataset.built = status.status; else delete el.dataset.built;
  }
  dataChip();
}
// For checks/check-map.mjs (the add-ons live inside the viewer's script scope, not on window).
window.__plans = { D, viewCode: (id) => viewCode(id), proposalOf, rep: (id) => rep(id), play: (id, at) => playFlow(TRACES.find((t) => t.id === id), at || 0),
  go: (i) => goStep(i), flow: () => flow, box: (step) => stepBox(step), overview: showOverview, rich: (t) => isRich(t || flow), dataOpen: () => dataOpen, details: () => detailsOpen };
// First view: the overview, with the whole map moved into the space it leaves free.
if (PLANS.length) { showOverview(); setTimeout(() => { if (!flow && document.getElementById("overview")) { dockOverview(); reveal(topBoxes(), null); } }, 900); }
