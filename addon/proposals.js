// ---- Proposals (local add-on): planned modules, not built, drawn next to the real system. ----
// A planned part is a box with a name and a job. It has no code, so nothing here ever shows code for it:
// its details are the spec words it comes from. A banner says what is planned, how much of it is quoted
// from the spec, and what is still open; one switch hides every proposal and its arrows.
const PLANS = (typeof PROPOSALS !== "undefined" && PROPOSALS) || [];
const planOfBox = (id) => PLANS.find((p) => p.parts[id] || p.system === id);
const specWords = (x) => (x.assumed ? `<p class="spec as"><b>Assumed</b> ${esc(x.assumed)}</p>`
  : x.quote ? `<p class="spec"><b>From the spec</b> <span class="mono">${esc(x.source || "")}</span><q>${esc(x.quote)}</q></p>` : "");
// The details of a box: for a planned part, its spec words and the file names the spec gives (as names only);
// for a real box, the proposals that will call into it.
function proposalInfo(id) {
  const plan = planOfBox(id);
  if (plan && plan.parts[id]) {
    const part = plan.parts[id];
    let html = `<p class="planned-note">Planned, not built: there is no code for this yet.</p>` + specWords(part);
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
// A planned step's panel: its sentence and the spec words; no code pane.
function showPlan(step) {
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
    + `<button type="button" id="plansQ"${open ? "" : " disabled"}>${open} question${open === 1 ? "" : "s"} open</button>`
    + `<button type="button" id="plansT" aria-pressed="true">Hide proposals</button>`;
  document.body.appendChild(bar);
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
    flow = null; codeBox.dataset.id = ""; codeBox.classList.remove("flow"); codeN.innerHTML = ""; showCode(null);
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
  }
}
// For checks/check-map.mjs (the add-ons live inside the viewer's script scope, not on window).
window.__plans = { D, viewCode: (id) => viewCode(id), proposalOf, rep: (id) => rep(id) };
