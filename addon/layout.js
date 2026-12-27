
// ---- Page layout (local add-on): flows first, few controls, the map filling the window. ----
// A page with real (traced) flows gets a sidebar on the left listing every flow: its title and why, details only
// once it is picked. The map's controls are − + Fit; Theme, Tidy, Close all, History and Time-lapse sit behind ⋯.
// Runs after the other add-ons, so their controls exist to be moved.
{
const sideFlows = TRACES.some((t) => !t.planned);
if (sideFlows) {
  const side = document.createElement("aside"); side.id = "side"; side.setAttribute("aria-label", "Flows");
  const real = TRACES.filter((t) => !t.planned).length;
  side.innerHTML = `<div class="hd"><b>${esc(D.name || "Map")}</b><span>${TRACES.length} flow${TRACES.length === 1 ? "" : "s"}${real < TRACES.length ? ` · ${TRACES.length - real} planned` : ""}</span></div><div id="sideF"></div><nav id="sideL"></nav>`;
  document.body.appendChild(side);
  side.querySelector("#sideF").appendChild(document.getElementById("find"));
  document.getElementById("findI").placeholder = "Search the map and code   /";
  const flowBtn = (t) => `<button type="button" data-flow="${esc(t.id)}"><b>${esc(t.title)}${t.review?.verdict === "flagged" ? `<i class="dot" title="${esc(REVIEWED.flagged)}" aria-label="flagged"></i>` : ""}${t.planned ? '<i class="plan">Planned</i>' : ""}</b>${whyRow(t)}</button>`;
  const areas = [...new Set(TRACES.map((t) => t.area))], full = TRACES.filter((t) => t.level === "full");
  let html = full.length ? `<h4>Main flows</h4>` + full.map(flowBtn).join("") : "";
  for (const area of areas) {
    const list = TRACES.filter((t) => t.area === area && t.level !== "full"); if (!list.length) continue;
    html += `<h4>${esc(area || "Other")}</h4>` + list.map(flowBtn).join("");
  }
  side.querySelector("#sideL").innerHTML = html;
  side.querySelector("#sideL").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-flow]"); if (!b) return;
    document.body.classList.remove("side-open");
    playFlow(TRACES.find((t) => t.id === b.dataset.flow));
  });
  document.body.classList.add("side");
  // a narrow screen: the sidebar folds away, and the Flows button lays it over the map
  const btn = document.getElementById("flowsB");
  btn.hidden = false; btn.textContent = `Flows (${TRACES.length})`; btn.setAttribute("aria-controls", "side");
  btn.onclick = () => document.body.classList.toggle("side-open");
  document.querySelector("#find .bar").appendChild(btn);
  const narrow = matchMedia("(max-width: 760px)"), over = () => document.body.classList.toggle("side-over", narrow.matches);
  narrow.addEventListener("change", over); over();
}

// The controls: − + Fit, then ⋯ for the rest. The commit history stays hidden until History is pressed.
const ui = document.getElementById("ui"), more = document.createElement("button");
more.type = "button"; more.id = "more"; more.textContent = "⋯"; more.title = "More"; more.setAttribute("aria-label", "More"); more.setAttribute("aria-haspopup", "menu"); more.setAttribute("aria-expanded", "false");
ui.appendChild(more);
const menuEl = document.createElement("div"); menuEl.id = "moreM"; menuEl.setAttribute("role", "menu"); document.body.appendChild(menuEl);
const label = document.createElement("label"); label.textContent = "Theme"; label.htmlFor = "theme"; menuEl.appendChild(label);
menuEl.appendChild(document.getElementById("theme"));
for (const id of ["tidy", "reset"]) { const b = document.getElementById(id); b.setAttribute("role", "menuitem"); menuEl.appendChild(b); }
document.getElementById("tidy").textContent = "Tidy the layout";
document.getElementById("reset").textContent = "Close all boxes";
const tl = document.getElementById("tl"), hasHistory = tl && tl.style.display !== "none" && !!(D.history?.commits?.length);
if (hasHistory) {
  const h = document.createElement("button"); h.type = "button"; h.id = "histB"; h.setAttribute("role", "menuitem");
  const label = () => { h.textContent = document.body.classList.contains("showhist") ? "Hide commit history" : "Commit history"; };
  h.onclick = () => { document.body.classList.toggle("showhist"); label(); }; label(); menuEl.appendChild(h);
}
const tlB = document.getElementById("tlB");
if (tlB) { tlB.setAttribute("role", "menuitem"); tlB.textContent = "Time-lapse"; menuEl.appendChild(tlB); }
const closeMenu = () => { menuEl.classList.remove("on"); more.setAttribute("aria-expanded", "false"); };
more.onclick = (ev) => {
  ev.stopPropagation(); const r = more.getBoundingClientRect();
  menuEl.style.right = innerWidth - r.right + "px"; menuEl.style.bottom = innerHeight - r.top + 8 + "px";
  const on = menuEl.classList.toggle("on"); more.setAttribute("aria-expanded", String(on));
};
menuEl.addEventListener("click", (ev) => { if (ev.target.closest("button")) closeMenu(); });
addEventListener("pointerdown", (ev) => { if (!ev.target.closest("#moreM, #more")) closeMenu(); });
addEventListener("keydown", (ev) => { if (ev.key === "Escape" && menuEl.classList.contains("on")) { closeMenu(); more.focus(); } });

// One short hint, gone at the first press.
const hint = document.getElementById("hint");
hint.textContent = sideFlows ? "Pick a flow on the left, or press / to search. Double-click a box to open it." : "Press / to search. Double-click a box to open it. Drag to move, scroll to zoom.";
addEventListener("pointerdown", () => { hint.style.opacity = 0; }, { once: true });
}
// The map fills the part of the window the sidebar and panel leave free (Fit, the 0 key, the first view).
// Atlas's own fitAll calls this (build_map.py).
function fitMap() {
  const r = pos.get(D.root); if (!r) return;
  const { vw, vh, top, left } = freeView(), pad = 28;
  const k = Math.max(0.05, Math.min(1.4, (vw - pad * 2) / r.w, (vh - pad * 2) / r.h));
  cam = { k, x: left + vw / 2 - (r.x + r.w / 2) * k, y: top + vh / 2 - (r.y + r.h / 2) * k }; applyCam(true);
}
