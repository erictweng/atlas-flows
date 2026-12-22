// atlas-flows: words fit inside their boxes, and arrow labels get room between boxes.
// - A closed box grows (wider for a long name, taller for a long summary) instead of cutting its words off.
// - An open box's header (name + summary) gets as much top padding as its wrapped words need.
// - Two boxes joined by a labelled arrow are pushed apart until the label fits between them.
// - Boxes that belong to a proposal (planned, not built) get the `prop` class: a dashed outline.
const fitCtx = document.createElement("canvas").getContext("2d");
const FIT = { name: '600 15px "Space Grotesk", Inter, sans-serif', head: '600 17px "Space Grotesk", Inter, sans-serif', sum: "13px Inter, sans-serif", slack: 1.08 };
function textWidth(text, font) { fitCtx.font = font; return fitCtx.measureText(text).width * FIT.slack; }
// How many lines `text` takes in `width` px, when the first line already has `start` px used.
function lineCount(text, width, font, start = 0) {
  if (!text) return 0;
  let lines = 1, x = start;
  for (const word of String(text).split(/\s+/).filter(Boolean)) {
    const w = textWidth(word + " ", font);
    if (x > 0 && x + w > width) { lines++; x = w; } else x += w;
  }
  return lines;
}
// A closed box: at least 214 x 76; wider for a long name, and tall enough for its whole summary (at most 6 lines)
// plus a clear row at the bottom for the file count, so the count never sits on the words.
function leafSize(n) {
  const pill = n.proposal || (chains.get(n.id) || []).some((x) => N.get(x)?.proposal) ? 74 : 0; // room for the "planned" pill
  const w = Math.round(Math.min(340, Math.max(214, textWidth(n.name || "", FIT.name) + 24 + 14 + pill)));
  const lines = Math.min(6, lineCount(n.summary || "", w - 24, FIT.sum));
  return [w, Math.max(76, 10 + 18 + 3 + lines * 17 + 22)];
}
// Top padding of an open box: room for its name and summary, wrapped to the box's width. Worked out again on
// every layout (layout() clears it first), so the same open boxes always get the same sizes.
const headTops = new Map();
function headTop(id) { return headTops.get(id) || 50; }
function headNeed(n, width) {
  const avail = width - 24, name = textWidth(n.name || "", FIT.head);
  const lines = n.summary ? lineCount(n.summary, avail, FIT.sum, name + 10) : 1;
  return Math.ceil(10 + 22 + (lines - 1) * 17 + 22);
}
// The least width of an open box: its name on one line plus the first word of its summary (the page puts no
// break between the two, so that word never wraps), with the side padding.
function headMin(id) {
  const n = N.get(id); if (id === D.root || !n) return 0;
  const first = String(n.summary || "").split(/\s+/)[0];
  return Math.ceil(textWidth(n.name || "", FIT.head) + (first ? 10 + textWidth(first + " ", FIT.sum) : 0) + 40);
}
// After a first layout: give every open box the header room its words need. True if anything changed.
function fitHeads(raw) {
  let changed = false;
  (function walk(g) {
    if (g.id !== D.root && g.children && g.children.length) {
      const need = Math.max(50, headNeed(N.get(g.id), g.width));
      if (need > headTop(g.id)) { headTops.set(g.id, need); changed = true; }
    }
    (g.children || []).forEach(walk);
  })(raw);
  return changed;
}
// Siblings joined by a labelled arrow, side by side: push the right-hand one (and everything right of it)
// over until the label fits in the gap with room to spare.
function labelGap(kids, rs) {
  if (kids.length < 2) return;
  const at = new Map(kids.map((c, i) => [c.id, i])), want = new Map();
  for (const e of D.edges) {
    if (!e.l || !e.l.length) continue;
    const a = (chains.get(e.s) || []).find((x) => at.has(x)), b = (chains.get(e.t) || []).find((x) => at.has(x));
    if (a == null || b == null || a === b) continue;
    const i = at.get(a), j = at.get(b), k = Math.min(i, j) + "|" + Math.max(i, j);
    const labels = want.get(k) || want.set(k, new Set()).get(k);
    e.l.forEach((x) => labels.add(x));
  }
  for (const [k, labels] of want) {
    const [i, j] = k.split("|").map(Number);
    const text = [...labels].slice(0, 2).join(" · "), gap = text.length * 6.6 + 14 + 40;
    const [L, R] = rs[i].x <= rs[j].x ? [rs[i], rs[j]] : [rs[j], rs[i]];
    const sideBySide = Math.min(L.y + L.h, R.y + R.h) - Math.max(L.y, R.y) > 0, have = R.x - (L.x + L.w);
    if (!sideBySide || have >= gap) continue;
    const d = gap - have, from = R.x;
    for (const r of rs) if (r.x >= from) r.x += d;
  }
}
function proposalOf(id) {
  for (const x of chains.get(id) || []) { const n = N.get(x); if (n && n.proposal) return n.proposal; }
  return null;
}
// For checks/check-map.mjs: open every box that holds boxes (as the time-lapse does), then give the first view back.
window.__atlasFit = {
  openAll: async () => { open = new Set([D.root, ...D.nodes.filter((n) => (kids.get(n.id) || []).some((c) => N.get(c).kind !== "file")).map((n) => n.id)]); await refresh(); return els.size; },
  reset: async () => { open = new Set([D.root, ...D.open]); await refresh(); return els.size; },
};
