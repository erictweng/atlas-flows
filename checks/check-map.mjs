// Check a built code map the way a reader uses it: opened from disk, network off.
//   node checks/check-map.mjs <map.html> [screenshots dir] [base map.html]
// Needs @playwright/test (npm install in this folder, then: npx playwright install chromium).
// The base map (optional) is the same plan built from an older page: a plan map's panel must then show fewer
// words at every step than the base does. Exits 1 if any check fails.
import { chromium } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

const [file, out = "map-check-shots", baseFile] = process.argv.slice(2);
if (!file) { console.error("usage: node checks/check-map.mjs <map.html> [screenshots dir] [base map.html]"); process.exit(2); }
mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
await ctx.setOffline(true);
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(String(e).slice(0, 300)));
await page.goto("file://" + path.resolve(file));
await page.waitForTimeout(3500);
const results = [];
const check = (name, ok, note = "") => results.push(`${ok ? "PASS" : "FAIL"}  ${name}${note ? ` (${note})` : ""}`);
const shot = (name) => page.screenshot({ path: `${out}/${name}.png` });
const input = page.locator("#findI"), list = page.locator("#findR"), panel = page.locator("#code");
// Words a reader sees in the panel at each step of each planned flow, data folded (code lines are not counted).
const measureWords = async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms)), api = window.__plans;
  const words = (s) => (String(s || "").match(/\S*[\p{L}\p{N}]\S*/gu) || []).length, steps = [];
  for (const t of FLOWS.filter((t) => t.planned && (!api.rich || api.rich(t)))) {
    await api.play(t.id, 0); await wait(80);
    for (let i = 0; i < t.steps.length; i++) {
      api.go(i); await wait(40);
      const lis = [...document.querySelectorAll("#codeM ol.steps > li")], b = document.getElementById("codeB");
      const text = ["codeT", "codeM", "codeN"].map((id) => document.getElementById(id).innerText).join(" ") + (b.querySelector(".plan") && b.style.display !== "none" ? " " + b.innerText : "");
      steps.push({ id: t.id, flow: t.title, step: i + 1, cur: words(lis[i]?.innerText), other: Math.max(0, ...lis.filter((_, k) => k !== i).map((l) => words(l.innerText))), panel: words(text) });
    }
  }
  document.getElementById("codeX").click();
  return { steps };
};

// 1. The map draws, and its data loaded from inside the file.
check("the map draws its top level", (await page.locator(".n").count()) > 0, `${await page.locator(".n").count()} boxes`);
const data = await page.evaluate(async () => ({ source: Object.keys(await (await fetch("source.json")).json()).length }));
check("the code is inside the file", data.source > 0, `${data.source} files`);
await shot("1-top");

// 2. Search finds a file by name, opens the map down to it and shows its code.
const target = await page.evaluate(() => DATA.nodes.find((n) => n.kind === "file" && n.lines > 30) || DATA.nodes.find((n) => n.kind === "file"));
await page.keyboard.press("/");
await input.fill(target.name.split("/").pop());
// The file's own row (its path alone in a <small>), not a flow row whose command merely contains the name (e.g. "python build.py").
const exact = new RegExp(`^${target.path.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`);
const row = list.locator("button").filter({ has: page.locator("small", { hasText: exact }) }).first();
await row.waitFor();
await row.click();
await page.waitForTimeout(1800);
const outlined = await page.evaluate(() => [...document.querySelectorAll(".n.found")].length);
check("search finds a file and outlines it on the map", outlined >= 1, target.path);
check("the code panel shows that file", (await panel.locator("#codeT").innerText()) === target.path && (await panel.locator("#codeB div").count()) >= target.lines - 1, `${await panel.locator("#codeB div").count()} lines`);
await shot("2-search-file");
await page.keyboard.press("Escape");
await page.keyboard.press("Escape");

// 3. Flows, when the file has them.
const total = await page.evaluate(() => (typeof FLOWS !== "undefined" && FLOWS ? FLOWS.length : 0));
if (total) {
  const sided = await page.evaluate(() => !!document.getElementById("side"));
  if (sided) check("the sidebar lists every flow", (await page.locator("#sideL button[data-flow]").count()) === total, `${total} flows`);
  const first = await page.evaluate(() => (FLOWS.find((t) => t.level === "full") || FLOWS[0]).title);
  await input.fill(first);
  await list.locator("button").first().waitFor();
  await page.keyboard.press("Enter");
  await page.waitForTimeout(2200);
  const badges = await page.evaluate(() => [...document.querySelectorAll(".n[data-flow]")].length);
  // as many numbered boxes as the flow touches places (a one-file repo's flows touch one); always at least one
  const places = await page.evaluate((title) => new Set(FLOWS.find((t) => t.title === title).steps.map((s) => s.file).filter((f) => DATA.nodes.some((n) => n.kind === "file" && n.path === f))).size, first);
  check("playing a flow numbers its boxes on the map", badges >= Math.min(2, places) && badges >= 1, `${first}: ${badges} boxes marked, ${places} places in the flow`);
  check("the flow panel lists the steps", (await panel.locator(".steps li, .rail li").count()) >= 3);
  await shot("3-flow");
  await page.keyboard.press("Escape");
  const bad = await page.evaluate(async () => {
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const squash = (s) => s.replace(/\s+/g, " ").trim();
    const problems = [];
    for (const t of FLOWS) {
      const row = document.querySelector(`#sideL button[data-flow="${CSS.escape(t.id)}"]`);
      if (row) row.click(); else if (document.getElementById("side")) { problems.push(`${t.id}: not in the sidebar`); continue; } else await window.__plans.play(t.id, 0);
      await wait(700);
      for (let i = 0; i < t.steps.length; i++) {
        const at = document.querySelector("#codeB div.at");
        if (t.steps[i].planned) { // a planned step has no code: it shows its spec words, and no code line at all
          if (at || document.querySelector("#codeB u") || !document.querySelector("#codeB .plan")) problems.push(`${t.id} step ${i + 1}: a planned step shows code`);
        } else if (t.steps[i].contract) { // a step on the API's contract shows no raw contract text
          if (at || document.querySelector("#codeB u")) problems.push(`${t.id} step ${i + 1}: a contract step shows the raw contract`);
        } else if (!at || !squash(at.textContent).includes(squash(t.steps[i].text))) problems.push(`${t.id} step ${i + 1}: its line isn't shown`);
        document.querySelector('#codeN button[data-nav="1"]')?.click(); await wait(15);
      }
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); await wait(40);
    }
    return problems;
  });
  check(`all ${total} flows play, and every step shows the line it quotes (planned steps: no code)`, bad.length === 0, bad.slice(0, 4).join("; "));

  // 3b. A real (traced) flow: its why on top and in the Flows list (a quoted one opens its line, an inferred one says
  //     so and names no source), steps one line until current, details folded behind one press, the verdict badge kept.
  if (await page.evaluate(() => FLOWS.some((t) => !t.planned))) {
    const Rl = await page.evaluate(async () => {
      const wait = (ms) => new Promise((r) => setTimeout(r, ms)), api = window.__plans, squash = (s) => String(s).replace(/\s+/g, " ").trim();
      const words = (s) => (String(s || "").match(/\S*[\p{L}\p{N}]\S*/gu) || []).length, fileLine = /[\w.-]+\.\w+:\d+/;
      const out = { why: [], whyN: 0, quoted: 0, inferred: 0, offMap: [], steps: [], stepN: 0, most: 0, fold: [], badge: [], badgeN: 0, flagged: 0 };
      const onPage = new Set(Object.entries(await (await fetch("source.json")).json()).filter(([, s]) => s?.t).map(([f]) => f));
      const real = FLOWS.filter((t) => !t.planned), M = () => document.getElementById("codeM");
      // the sidebar: each real flow's why under its title, an inferred one tagged; nothing else until it is picked
      const rowOf = (t) => document.querySelector(`#sideL button[data-flow="${CSS.escape(t.id)}"]`);
      for (const t of real.filter((t) => t.why?.text)) {
        const small = rowOf(t)?.querySelector("small.why");
        if (!small || !small.textContent.includes(t.why.text)) out.why.push(`${t.id}: no why under its title in the sidebar`);
        else if (!!t.why.inferred !== !!small.querySelector("i.inf")) out.why.push(`${t.id}: the sidebar ${t.why.inferred ? "doesn't say" : "says"} inferred`);
      }
      for (const t of real.filter((t) => !t.why?.text)) if (rowOf(t)?.querySelector("small.why")) out.why.push(`${t.id}: has no why, yet the sidebar shows one`);
      for (const t of real) {
        const row = rowOf(t); if (!row) { out.why.push(`${t.id}: not in the sidebar`); continue; }
        if (row.innerText.includes(t.entries[0] || "\u0000") || row.innerText.includes(t.sentence)) out.why.push(`${t.id}: the sidebar shows its command or summary before it is picked`);
        if ((t.review?.verdict === "flagged") !== !!row.querySelector("i.dot")) out.why.push(`${t.id}: the sidebar's flagged dot is ${t.review?.verdict === "flagged" ? "missing" : "on a flow that isn't flagged"}`);
      }
      for (const t of real) {
        await api.play(t.id, 0); await wait(60);
        const why = M().querySelector("p.why"), sentence = [...M().querySelectorAll(":scope > p")].find((p) => p.textContent === t.sentence), list = M().querySelector("ol.rail");
        if (t.why?.text) {
          out.whyN++;
          const first = [...M().children].find((e) => !e.classList.contains("w"));
          if (!why || first !== why || !why.textContent.includes(t.why.text) || (sentence && !(why.compareDocumentPosition(sentence) & Node.DOCUMENT_POSITION_FOLLOWING)) || !(why.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING)) out.why.push(`${t.id}: no why at the top of its panel`);
          else if (t.why.inferred) {
            out.inferred++;
            const tag = why.querySelector(".who.as");
            if (tag?.textContent !== "inferred" || tag.title !== t.why.inferred) out.why.push(`${t.id}: an inferred why isn't labelled inferred (with what it was worked out from)`);
            if (why.querySelector("button") || /\bfrom\b\s+\S+:\d+/.test(why.textContent) || why.classList.contains("q")) out.why.push(`${t.id}: an inferred why shows a source`);
          } else {
            out.quoted++;
            const at = t.why.source.lastIndexOf(":"), file = t.why.source.slice(0, at), line = +t.why.source.slice(at + 1), src = why.querySelector("button.src");
            if (!src || !src.textContent.includes(`${file}:${line}`) || why.querySelector(".who.as")) out.why.push(`${t.id}: a quoted why doesn't show its source`);
            else {
              src.click(); await wait(80);
              const cur = document.querySelector("#codeB div.at"), q = M().querySelector("q.wq");
              if (!onPage.has(file) && !t.why.near) { out.offMap.push(`${file}:${line}`); if (cur || !/not on the map/.test(document.getElementById("codeN").textContent)) out.why.push(`${t.id}: ${file} isn't on the map, and the page doesn't say so`); }
              else if (!cur || +cur.querySelector("u")?.textContent !== line || !squash(cur.textContent).includes(squash(t.why.quote))) out.why.push(`${t.id}: pressing its source doesn't put ${file}:${line} in the code pane`);
              if (!q || squash(q.textContent) !== squash(t.why.quote)) out.why.push(`${t.id}: pressing its source doesn't show the quoted words`);
            }
          }
        } else if (why) out.why.push(`${t.id}: has no why, yet its panel shows one`);
        // with details folded: one step at a time. The steps are a row of numbers (each one only its number, the
        // current one marked); the current step alone shows its sentence and file:line.
        for (const i of [...new Set([0, Math.min(1, t.steps.length - 1)])]) {
          api.go(i); await wait(30);
          if (api.details()) out.steps.push(`${t.id}: details open before they are pressed`);
          const rail = [...M().querySelectorAll("ol.rail > li")], now = M().querySelector(".now");
          if (rail.length !== t.steps.length) out.steps.push(`${t.id}: ${rail.length} numbers for ${t.steps.length} steps`);
          rail.forEach((li, k) => {
            out.stepN++; out.most = Math.max(out.most, words(li.innerText) - 1);
            if (squash(li.innerText) !== String(k + 1)) out.steps.push(`${t.id} step ${k + 1}: its number shows more than the number`);
            if (li.classList.contains("cur") !== (k === i)) out.steps.push(`${t.id} step ${k + 1}: the current-step mark is wrong`);
          });
          if (!now || !now.querySelector("p.does")?.textContent.includes(t.steps[i].does)) out.steps.push(`${t.id} step ${i + 1}: the current step's sentence isn't shown`);
          else if (!t.steps[i].contract && !t.steps[i].planned && !now.querySelector(":scope > small")?.textContent.includes(`:${t.steps[i].line}`)) out.steps.push(`${t.id} step ${i + 1}: the current step lost its file:line`);
          if (M().querySelectorAll(".now").length !== 1) out.steps.push(`${t.id}: more than one step shown in full`);
        }
        // the review badge stays visible with details folded
        if (t.review) {
          out.badgeN++; if (t.review.verdict === "flagged") out.flagged++;
          const b = M().querySelector(`.vb.${t.review.verdict}`), r = b?.getBoundingClientRect();
          if (!b || !r.width || !r.height || getComputedStyle(b).visibility !== "visible" || (t.review.verdict === "flagged" && !/flagged/i.test(b.textContent))) out.badge.push(`${t.id}: no ${t.review.verdict} badge with details folded`);
          if (M().querySelector("p.rv")) out.badge.push(`${t.id}: the review note shows with details folded`);
        }
      }
      // "Show details" opens and folds, and stays as set while stepping
      const t = real.find((x) => x.level === "full" && x.failure && x.steps.length >= 3) || real.find((x) => x.steps.length >= 3);
      if (!t) out.fold.push("no real flow with three steps");
      else {
        const btn = () => M().querySelector("button[data-details]"), shown = () => !!M().querySelector(".det") && /Returns/.test(M().querySelector(".det").innerText);
        const folded = () => !M().querySelector(".det, .more, p.rv") && ![...M().querySelectorAll(".l")].some((l) => /Returns|Tables|Outside/.test(l.textContent));
        await api.play(t.id, 1); await wait(80);
        if (!btn() || !folded() || btn().getAttribute("aria-expanded") !== "false") out.fold.push("the details are open before Show details is pressed");
        btn()?.click(); await wait(40);
        if (!shown() || btn()?.getAttribute("aria-expanded") !== "true" || !/Hide details/.test(btn()?.textContent)) out.fold.push("pressing Show details doesn't open them");
        if (t.failure && !M().querySelector('.det button[data-spot="failure"]')) out.fold.push("the open details don't show the failure");
        if (t.review?.note && !M().querySelector(".det p.rv")?.textContent.includes(t.review.note)) out.fold.push("the open details don't show the review note");
        document.querySelector('#codeN button[data-nav="1"]')?.click(); await wait(40); if (!shown()) out.fold.push("the details fold again after Next");
        document.querySelector('#codeN button[data-nav="-1"]')?.click(); await wait(40); if (!shown()) out.fold.push("the details fold again after Back");
        btn()?.click(); await wait(40); if (!folded()) out.fold.push("pressing it again doesn't fold them");
        api.go(2); await wait(40); if (!folded()) out.fold.push("the details open again by itself after a step");
      }
      document.getElementById("codeX").click();
      return out;
    });
    if (Rl.whyN) check(`every real flow with a why shows it at the top and in the sidebar; quoted ones open their line, inferred ones say so (${Rl.quoted} quoted, ${Rl.inferred} inferred${Rl.offMap.length ? `; ${Rl.offMap.length} sources not on the map, quote only: ${Rl.offMap.join(", ")}` : ""})`, Rl.why.length === 0, Rl.why.slice(0, 3).join("; "));
    else check("a real flow with no why shows none (no flow here carries one)", Rl.why.length === 0, Rl.why.slice(0, 3).join("; "));
    check(`one step at a time: the steps are a row of numbers, only the current one shows its sentence and file:line (${Rl.stepN} numbers checked)`, Rl.steps.length === 0 && Rl.stepN > 0, Rl.steps.slice(0, 3).join("; "));
    check("Show details opens and folds a real flow's details, and stays as set while stepping", Rl.fold.length === 0, Rl.fold.join("; "));
    check(`the review badge stays visible with details folded (${Rl.badgeN} reviewed, ${Rl.flagged} flagged)`, Rl.badge.length === 0, Rl.badge.slice(0, 3).join("; "));
  }
}

// 3c. The layout: a few controls (the rest behind ⋯), the commit history hidden until asked for, the first view
//     filling the free part of the window, and a playing flow fading what it doesn't touch.
{
  await page.reload(); await page.waitForTimeout(3500);
  const L = await page.evaluate(async () => {
    const wait = (ms) => new Promise((r) => setTimeout(r, ms)), out = [], vis = (el) => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
    const shown = [...document.querySelectorAll("#ui > *")].filter(vis).map((e) => e.id);
    if (shown.join(",") !== "zout,zin,fit,more") out.push(`the controls are ${shown.join(", ")}, not − + Fit ⋯`);
    const side = document.getElementById("side"), left = side && vis(side) ? side.offsetWidth : 0;
    const boxes = [...document.querySelectorAll(".n")].map((n) => n.getBoundingClientRect()).filter((b) => b.width);
    const x0 = Math.min(...boxes.map((b) => b.left)), x1 = Math.max(...boxes.map((b) => b.right)), y0 = Math.min(...boxes.map((b) => b.top)), y1 = Math.max(...boxes.map((b) => b.bottom));
    const fw = innerWidth - left, fh = innerHeight - (left ? 84 : 130), fill = Math.max((x1 - x0) / fw, (y1 - y0) / fh);
    if (fill < 0.8) out.push(`the first view fills ${Math.round(fill * 100)}% of the free window`);
    if (x0 < left - 2) out.push("the first view starts under the sidebar");
    const tl = document.getElementById("tl"), hb = document.getElementById("histB");
    if (vis(tl)) out.push("the commit history shows before it is asked for");
    const more = document.getElementById("more"); more.click(); await wait(60);
    const menu = document.getElementById("moreM");
    if (!vis(menu) || !["theme", "tidy", "reset"].every((id) => menu.contains(document.getElementById(id)))) out.push("⋯ doesn't open a menu with Theme, Tidy and Close all");
    if (hb) { hb.click(); await wait(60); if (!vis(tl)) out.push("Commit history doesn't show the history"); more.click(); await wait(30); hb.click(); await wait(30); if (vis(tl)) out.push("the history doesn't hide again"); }
    else { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); await wait(30); }
    if (vis(menu)) out.push("the menu stays open after a choice or Esc");
    const real = (typeof FLOWS !== "undefined" && FLOWS || []).filter((t) => !t.planned), t = real.find((x) => new Set(x.steps.map((s) => s.file)).size > 1) || real[0];
    let note = `${Math.round(fill * 100)}% filled`;
    if (t) {
      document.querySelector(`#sideL button[data-flow="${CSS.escape(t.id)}"]`)?.click(); await wait(1500);
      if (!document.body.classList.contains("flowing")) out.push("playing a flow doesn't fade the rest of the map");
      const faded = [...document.querySelectorAll(".n:not(.found):not(.open):not(.now)")].filter((n) => +getComputedStyle(n).opacity < 0.5).length;
      const lit = [...document.querySelectorAll(".n.found")].filter((n) => +getComputedStyle(n).opacity > 0.9).length;
      if (!lit) out.push("the flow's own boxes are faded too");
      const cur = document.querySelector(".n.now")?.getBoundingClientRect(), panel = document.getElementById("code").getBoundingClientRect();
      if (cur && (cur.left < left - 2 || cur.right > panel.left + 2 || cur.top < 0 || cur.bottom > innerHeight)) out.push("the current step's box is off the free part of the screen");
      if (!document.querySelector("#sideL button.cur")) out.push("the sidebar doesn't mark the flow being played");
      note += `; ${t.id}: ${lit} boxes lit, ${faded} faded`;
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); await wait(60);
      if (document.body.classList.contains("flowing")) out.push("Esc leaves the map faded");
    }
    return { out, note };
  });
  check(`the layout: − + Fit ⋯, history hidden until asked, the first view filling the window, a flow fading the rest (${L.note})`, L.out.length === 0, L.out.slice(0, 3).join("; "));
}

// 4. The time-lapse, when the file has one.
if (await page.evaluate(() => !!window.__timelapse)) {
  const T = (expr) => page.evaluate(expr);
  const steps = await T(() => window.__timelapse.steps), edgesBefore = await T(() => DATA.edges.length);
  const sizes = () => T(() => { document.getAnimations().forEach((a) => a.finish()); return [...document.querySelectorAll(".n")].map((e) => `${e.dataset.id}:${e.style.left},${e.style.top},${e.style.width},${e.style.height}`).sort().join("|"); });
  const sizesIn = await sizes();
  await page.locator("#more").click(); await page.locator("#tlB").click(); await page.waitForTimeout(1500);
  const intro = await T(() => document.getElementById("tlxCard").classList.contains("on") && document.getElementById("tlxCard").textContent);
  check("entering shows the opening card", !!intro && intro.includes("merged PRs"), String(intro).slice(0, 80));
  const boxes = await T(() => document.querySelectorAll(".n").length);
  const first = await T(() => window.__timelapse.state());
  await shot("4-timelapse-start");
  await T(() => window.__timelapse.seek(Math.floor(window.__timelapse.steps / 2))); await shot("5-timelapse-middle");
  const last = await T(() => { window.__timelapse.seek(window.__timelapse.steps - 1); return window.__timelapse.state(); });
  await shot("6-timelapse-end");
  check("the time-lapse starts small", first.shown.length < last.shown.length, `step 1: ${first.shown.length} boxes, last step: ${last.shown.length}`);
  check("its last step is today's map", last.shown.length === boxes && last.ghosts.length === 0 && last.edges === edgesBefore,
        `${last.shown.length} of ${boxes} boxes, ${last.edges} of ${edgesBefore} arrows`);
  // Boxes only grow while it plays: replay the first 40 steps on a frame-by-frame clock (as the video recorder
  // does) and look for any shown box that gets narrower or fainter from one frame to the next.
  const steady = await T(() => {
    const t = window.__timelapse, rec = { now: 0, start: new WeakMap() }, dt = 1000 / 30, bad = [];
    const tick = () => { rec.now += dt; for (const a of document.getAnimations()) { if (!rec.start.has(a)) rec.start.set(a, rec.now - dt); a.pause();
      a.currentTime = Math.min(rec.now - rec.start.get(a), a.effect?.getComputedTiming().endTime ?? Infinity); } };
    const look = () => new Map([...document.querySelectorAll(".n:not(.tl-off)")].map((e) => [e.dataset.id, [e.getBoundingClientRect().width, +getComputedStyle(e).opacity]]));
    t.seek(0); let last = look();
    for (let i = 1; i <= Math.min(40, t.steps - 1); i++) {
      t.seekAnimated(i);
      for (let k = 0; k < 6; k++) { tick(); const now = look();
        for (const [id, [w, o]] of now) { const was = last.get(id); if (was && (w < was[0] - 1 || o < was[1] - 0.05)) bad.push(`step ${i}: ${id}`); }
        last = now; }
    }
    document.getAnimations().forEach((a) => a.finish());
    return bad;
  });
  check("boxes never shrink or fade while it plays", steady.length === 0, steady.slice(0, 3).join(", "));
  const again = await T(() => { const t = window.__timelapse; t.seek(70); const a = JSON.stringify(t.state()); t.seek(10); t.seek(70); return a === JSON.stringify(t.state()); });
  check("seeking forward and back gives the same picture", again);
  const cameo = await T(async () => {
    const t = window.__timelapse, at = TIMELINE.frames.findIndex((f) => f.flows_born.some((id) => t.cameos.includes(id)));
    if (at < 1) return "no flow to play";
    document.getElementById("tlxS").value = "4"; document.getElementById("tlxS").dispatchEvent(new Event("change"));
    t.seek(at - 1); t.play();
    for (let k = 0; k < 80; k++) { await new Promise((r) => setTimeout(r, 50)); if (document.querySelector(".n[data-flow]")) { t.pause(); return document.getElementById("tlxT").textContent; } }
    t.pause(); return "";
  });
  if (cameo !== "no flow to play") check("playing reaches a flow and plays it on the map", cameo.endsWith("works end to end"), cameo);
  // What a step looks like: recent work is labelled, new arrows draw in, the search and zoom bars are out of the way.
  const look = await T(() => { const t = window.__timelapse;
    let i = 1; for (; i < t.steps; i++) { t.seek(i - 1); t.seekAnimated(i); if (document.querySelector("path.tl-draw")) break; }
    const r = { labels: [...document.querySelectorAll(".n[data-tl-delta]")].map((e) => e.dataset.tlDelta), drawing: document.querySelectorAll("path.tl-draw").length,
      glow: document.querySelectorAll(".n.tl-recent").length, chrome: ["find", "ui"].map((id) => getComputedStyle(document.getElementById(id)).display) };
    document.getAnimations().forEach((a) => a.finish()); return r; });
  check("a step labels what changed and lights it up", look.labels.some((l) => /^(NEW|\+)/.test(l)) && look.glow > 0, `${look.glow} lit, e.g. ${look.labels.slice(0, 2).join(", ")}`);
  check("new arrows draw in", look.drawing > 0, `${look.drawing} drawing`);
  check("the search and zoom bars hide during the time-lapse", look.chrome.every((d) => d === "none"), look.chrome.join(","));
  const opened = await T(async () => { const t = window.__timelapse, wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const i = TIMELINE.frames.findIndex((f, k) => k > 3 && Object.keys(f.changed).length); t.seek(i);
    document.getElementById("tlxO").click(); await wait(400);
    const panel = document.getElementById("tlxD"), rows = panel.querySelectorAll("li button").length, shown = getComputedStyle(panel).visibility === "visible";
    panel.querySelector("button.tl").click(); await wait(1500);
    return { rows, shown, hist: document.body.classList.contains("hist") && !document.body.classList.contains("tlx") }; });
  check("Changes lists the PR's files, and opens it in the commit timeline", opened.shown && opened.rows > 0 && opened.hist, JSON.stringify(opened));
  await page.keyboard.press("Escape"); await page.waitForTimeout(400);
  await page.locator("#more").click(); await page.locator("#tlB").click(); await page.waitForTimeout(1200);
  await page.keyboard.press("Escape"); await page.waitForTimeout(1200);
  const back = await T(() => ({ edges: DATA.edges.length, hidden: document.querySelectorAll(".n.tl-off,.n.tl-ghost").length, bar: getComputedStyle(document.getElementById("tlx")).display }));
  const sizesOut = await sizes();
  check("Esc leaves the time-lapse and restores today's map", back.edges === edgesBefore && back.hidden === 0 && back.bar === "none" && sizesOut === sizesIn,
        JSON.stringify(back) + (sizesOut === sizesIn ? "" : "; boxes didn't get their sizes back"));
  check(`the time-lapse has one step per commit`, steps === (await T(() => DATA.history?.commits?.length)), `${steps} steps`);
}

// 6. Proposals (planned, not built): drawn outside the real system, no code anywhere, arrows into the real
//    boxes they will call, a banner with the right counts, and one switch that hides them.
if (await page.evaluate(() => typeof PROPOSALS !== "undefined" && Array.isArray(PROPOSALS) && PROPOSALS.length > 0)) {
  await page.keyboard.press("Escape"); await page.keyboard.press("Escape");
  const P = await page.evaluate(async () => {
    const { D, viewCode, proposalOf, rep } = window.__plans;
    const wait = (ms) => new Promise((r) => setTimeout(r, ms)), R = (id) => document.querySelector(`.n[data-id="${CSS.escape(id)}"]`)?.getBoundingClientRect();
    const out = { code: [], outside: [], arrows: [], used: [], facing: [], parts: 0 };
    for (const p of PROPOSALS) {
      for (const id of Object.keys(p.parts)) {
        out.parts++;
        await viewCode(id); await wait(60);
        const shows = document.querySelectorAll("#codeB u, #codeB div.at").length || document.getElementById("codeB").style.display !== "none" && document.getElementById("codeB").textContent.trim();
        if (shows || !document.querySelector("#codeM .planned-note")) out.code.push(id);
      }
      const box = R(p.system), others = D.nodes.filter((n) => n.parent === D.root && n.id !== p.system && !n.proposal).map((n) => [n.id, R(n.id)]).filter(([, r]) => r);
      if (!box) out.outside.push(`${p.name}: not drawn`);
      else for (const [id, r] of others) if (Math.min(box.right, r.right) > Math.max(box.left, r.left) && Math.min(box.bottom, r.bottom) > Math.max(box.top, r.top)) out.outside.push(`${p.name} overlaps ${id}`);
      // the parts that call the real system face it: no other planned part between them and the host
      const callers = new Set(p.attachments.map((a) => a.from)), hostX = R(DATA.nodes.find((n) => n.parent === DATA.root && n.kind === "system" && !n.proposal)?.id || "")?.x;
      if (box && hostX != null) for (const id of Object.keys(p.parts)) {
        if (callers.has(id) || !R(id)) continue;
        for (const c of callers) if (R(c) && (hostX < box.x ? R(id).x + 1 < R(c).x : R(id).x - 1 > R(c).x)) out.facing.push(`${id} sits between ${c} and the real system`);
      }
      for (const a of p.attachments) {
        if (!D.edges.some((e) => e.s === a.from && e.t === "f:" + a.file)) out.arrows.push(`${a.from} -> ${a.file}`);
        const host = document.querySelector(`.n[data-id="${CSS.escape(rep("f:" + a.file))}"]`);
        if (!host?.dataset.used?.includes(p.name)) out.used.push(a.file);
      }
    }
    document.getElementById("codeX").click(); await wait(100);
    const banner = document.getElementById("plans")?.innerText || "";
    const sum = (k) => PROPOSALS.reduce((n, p) => n + p[k], 0), open = PROPOSALS.reduce((n, p) => n + p.questions.filter((q) => !q.answer).length, 0);
    out.banner = banner.includes(`${sum("quoted")} quoted`) && banner.includes(`${sum("assumed")} assumed`) && banner.includes(`${open} question`) && /not built/.test(banner);
    const seen = () => ({ boxes: [...document.querySelectorAll(".n.prop")].filter((e) => e.offsetParent !== null).length,
                          edges: D.edges.filter((e) => proposalOf(e.s) || proposalOf(e.t)).length, used: document.querySelectorAll(".n[data-used]").length });
    out.before = seen(); document.getElementById("plansT").click(); await wait(300);
    out.hidden = seen(); document.getElementById("plansT").click(); await wait(300);
    out.after = seen();
    return out;
  });
  check("no planned part shows code (its details are the spec words)", P.code.length === 0 && P.parts > 0, P.code.length ? P.code.slice(0, 3).join(", ") : `${P.parts} parts`);
  check("each proposal sits outside the real system", P.outside.length === 0, P.outside.join("; "));
  check("each attachment is an arrow into the real box it will call, marked 'used by'", P.arrows.length + P.used.length === 0,
        [...P.arrows.map((a) => "no arrow " + a), ...P.used.map((f) => "no marker on " + f)].join("; "));
  check("the parts that call the real system sit on the side facing it", P.facing.length === 0, P.facing.slice(0, 2).join("; "));
  check("the banner says not built, with the quoted / assumed / open-question counts", P.banner);
  check("the switch hides every proposal and its arrows, and brings them back", P.before.boxes > 0 && P.before.edges > 0 && P.hidden.boxes === 0 && P.hidden.edges === 0
        && P.hidden.used === 0 && JSON.stringify(P.after) === JSON.stringify(P.before), JSON.stringify([P.before, P.hidden, P.after]));
  await shot("8-proposal");

  // 7. The data side of a plan: the overview, what moves at each step, type cards, storage, plan vs built.
  const Dt = await page.evaluate(async () => {
    const wait = (ms) => new Promise((r) => setTimeout(r, ms)), api = window.__plans, out = { overview: [], io: [], cards: [], chips: [], stores: [], built: [], steps: 0, chipN: 0 };
    const clean = (x) => String(x).replace(/^[a-z ]+:\s*/, ""), R = (el) => el.getBoundingClientRect();
    for (const p of PROPOSALS) {
      api.overview(); await wait(80);
      const lead = document.querySelector("#overview .lead")?.textContent, plays = [...document.querySelectorAll("#overview ol.flows button[data-play]")];
      if (p.overview?.problem && lead !== p.overview.problem.text) out.overview.push(`${p.name}: the problem isn't shown`);
      if (plays.length !== p.flows.length) out.overview.push(`${p.name}: ${plays.length} of ${p.flows.length} flows listed`);
      if (document.querySelectorAll("#overview details.tyd").length !== p.types.length) out.overview.push(`${p.name}: not every type is listed`);
      if (plays[0]) { plays[0].click(); await wait(500); if (api.flow()?.id !== p.flows[0].id) out.overview.push(`${p.name}: pressing a flow doesn't play it`); }
      const typeNames = new Set(p.types.map((t) => t.name));
      for (const f of p.flows) {
        await api.play(f.id, 0); await wait(120);
        const steps = api.flow().steps;
        for (let i = 0; i < steps.length; i++) {
          const st = steps[i]; if (!(st.in || st.out || st.uses || st.changes)) continue;
          out.steps++; api.go(i); await wait(70);
          // a plan that carries meaning folds the cards behind "Show data": press it first (it stays open while stepping)
          if (api.rich?.() && !api.dataOpen()) { document.querySelector("#codeM li.cur button[data-fold]")?.click(); await wait(40); }
          const li = document.querySelector("#codeM li.cur"), io = li?.querySelector("em.io")?.textContent || "", where = `${f.id} step ${i + 1}`;
          for (const k of ["in", "out"]) if (st[k] && !io.includes(st[k])) out.io.push(`${where}: ${k} not shown`);
          const cards = new Map([...(li?.querySelectorAll(".ty") || [])].map((e) => [e.dataset.type, e]));
          for (const [key, cls] of [["uses", "hit"], ["changes", "chg"]]) for (const name of st[key] || []) {
            const dot = name.lastIndexOf("."), owner = name.slice(0, dot), field = name.slice(dot + 1);
            if (!typeNames.has(owner)) { if (!li.querySelector(".st b") || ![...li.querySelectorAll(".st b")].some((b) => b.textContent === name)) out.cards.push(`${where}: state ${name} not shown`); continue; }
            const rows = [...(cards.get(owner)?.querySelectorAll(`tr.${cls}`) || [])].map((r) => r.cells[0].textContent.replace("?", ""));
            if (!rows.includes(field) && !(cls === "hit" && [...(cards.get(owner)?.querySelectorAll("tr.chg") || [])].some((r) => r.cells[0].textContent.replace("?", "") === field))) out.cards.push(`${where}: ${name} not marked on its type card`);
          }
          if (st.store && !document.querySelector(`.n[data-id="${CSS.escape(st.box)}"]`)?.dataset.flow) out.stores.push(`${where}: its store box isn't numbered`);
          const prev = steps[i - 1], a = prev && api.box(prev) && api.rep(api.box(prev)), b = api.box(st) && api.rep(api.box(st));
          if (st.in && a && b && a !== b) {
            out.chipN++;
            const chip = document.getElementById("dflow");
            if (!chip || !chip.textContent.includes(clean(st.in).slice(0, 40))) { out.chips.push(`${where}: no chip saying ${clean(st.in)}`); continue; }
            const c = R(chip.querySelector("rect"));
            for (const id of [a, b]) { const r = R(document.querySelector(`.n[data-id="${CSS.escape(id)}"]`)), name = document.querySelector(`.n[data-id="${CSS.escape(id)}"] .nm, .n[data-id="${CSS.escape(id)}"] b`);
              const t = name ? R(name) : null; if (t && Math.min(c.right, t.right) - Math.max(c.left, t.left) > 2 && Math.min(c.bottom, t.bottom) - Math.max(c.top, t.top) > 2) out.chips.push(`${where}: the chip covers the name of ${id}`); }
          }
        }
      }
      for (const [id, st] of Object.entries(p.stores || {})) {
        if (!document.querySelector(`.n[data-id="${CSS.escape(id)}"]`)) { out.stores.push(`${st.name}: not a box on the map`); continue; }
        await api.viewCode(id); await wait(60);
        for (const name of st.holds) if (![...document.querySelectorAll("#codeM .ty")].some((e) => e.dataset.type === name)) out.stores.push(`${st.name}: doesn't show ${name}`);
      }
      if (p.built) {
        out.hasBuilt = true;
        for (const [id, st] of Object.entries(p.built.parts)) { const el = document.querySelector(`.n[data-id="${CSS.escape(id)}"]`); if (el && el.dataset.built !== st.status) out.built.push(`${id}: not marked ${st.status}`); }
        const bar = document.getElementById("plansB")?.textContent || "";
        if (!bar.includes(`${p.built.counts.built} built`) || !bar.includes(`${p.built.counts.missing} missing`)) out.built.push("the banner doesn't count built / missing");
      }
      out.storeN = (out.storeN || 0) + Object.keys(p.stores || {}).length; out.typeN = (out.typeN || 0) + p.types.length;
    }
    document.getElementById("codeX").click();
    return out;
  });
  if (Dt.typeN) {
    check("the overview shows the problem, every planned flow (pressing one plays it) and every type", Dt.overview.length === 0, Dt.overview.slice(0, 2).join("; "));
    check(`every step that names data shows what it takes in and gives out (${Dt.steps} steps)`, Dt.io.length === 0 && Dt.steps > 0, Dt.io.slice(0, 2).join("; "));
    check("the current step's type cards mark the fields it reads and changes, and the state it touches", Dt.cards.length === 0, Dt.cards.slice(0, 3).join("; "));
    check(`a chip on the map says what moves into the step (${Dt.chipN} moves)`, Dt.chips.length === 0 && Dt.chipN > 0, Dt.chips.slice(0, 3).join("; "));
    check(`storage is on the map: each store is a box showing its types, numbered by the steps that touch it (${Dt.storeN} stores)`, Dt.stores.length === 0, Dt.stores.slice(0, 3).join("; "));
    if (Dt.hasBuilt) check("plan vs built: each planned part is marked built, different or missing, and the banner counts them", Dt.built.length === 0, Dt.built.slice(0, 3).join("; "));
    await shot("9-plan-data");
    // The panel never hides what is being shown: the whole map beside the overview, and each step's box while a flow plays.
    const View = await page.evaluate(async () => {
      const wait = (ms) => new Promise((r) => setTimeout(r, ms)), api = window.__plans, out = { first: [], steps: [], n: 0 };
      const R = (el) => el.getBoundingClientRect(), panel = () => R(document.getElementById("code"));
      const hidden = (r, q) => r.left < 0 || r.top < 0 || r.right > innerWidth || r.bottom > innerHeight ? "off the screen" : r.left < q.right && r.right > q.left && r.top < q.bottom && r.bottom > q.top ? "under the panel" : "";
      api.overview(); await wait(1600);
      for (const n of DATA.nodes.filter((n) => n.parent === DATA.root)) { const el = document.querySelector(`.n[data-id="${CSS.escape(n.id)}"]`), why = el ? hidden(R(el), panel()) || (hidden(R(el), R(document.getElementById("plans"))) && "under the proposal banner") : "not drawn"; if (why) out.first.push(`${n.name}: ${why}`); }
      const text = R(document.getElementById("codeM")), q = panel();
      if (q.bottom - text.bottom > 24) out.first.push(`the overview's text stops ${Math.round(q.bottom - text.bottom)}px above the bottom of its panel`);
      for (const id of PROPOSALS.flatMap((p) => p.flows.map((f) => f.id))) {
        await api.play(id, 0); const t = api.flow();
        for (let i = 0; i < t.steps.length; i++) {
          const id = api.box(t.steps[i]); if (!id) continue;
          api.go(i); await wait(650); out.n++;
          const last = i ? api.box(t.steps[i - 1]) : null;
          for (const [box, what] of [[id, "its box"], [last, "the box it came from"]]) {
            const el = box && document.querySelector(`.n[data-id="${CSS.escape(api.rep(box))}"]`); if (!box) continue;
            const why = el ? hidden(R(el), panel()) : "not drawn"; if (why) out.steps.push(`${t.title} step ${i + 1}: ${what} is ${why}`);
          }
        }
      }
      document.getElementById("codeX").click();
      return out;
    });
    check("first view: the whole map sits clear of the overview, and the overview fills its panel", View.first.length === 0, View.first.slice(0, 3).join("; "));
    check(`while a planned flow plays, the current step's box and the one it came from are never under the panel (${View.n} steps)`, View.steps.length === 0 && View.n > 0, View.steps.slice(0, 3).join("; "));
  }

  // 8. What a plan means, with few words (only when a proposal carries a why, a sample row, examples or pictures):
  //    a why line per flow, a picture on rule steps, one sample row, and steps that are one line until pressed.
  if (await page.evaluate(() => PROPOSALS.some((p) => p.sample || p.flows.some((f) => f.why)))) {
    const Mn = await page.evaluate(async () => {
      const wait = (ms) => new Promise((r) => setTimeout(r, ms)), api = window.__plans, R = (el) => el.getBoundingClientRect();
      const out = { why: [], whyN: 0, pic: [], picN: 0, ex: [], exN: 0, sv: [], svN: 0, fold: [] };
      const cur = () => document.querySelector("#codeM li.cur"), press = async () => { cur()?.querySelector("button[data-fold]")?.click(); await wait(60); };
      const traces = FLOWS.filter((t) => t.planned && api.rich(t));
      api.overview(); await wait(80);
      for (const t of traces) {
        if (!t.why?.text) continue; out.whyN++;
        const small = document.querySelector(`#overview button[data-play="${CSS.escape(t.id)}"] small.why`);
        if (small?.textContent !== t.why.text) out.why.push(`${t.title}: no why under its button in the overview`);
      }
      for (const t of traces) {
        await api.play(t.id, 0); await wait(100);
        const why = document.querySelector("#codeM p.why"), list = document.querySelector("#codeM ol.steps");
        if (t.why?.text) {
          if (!why || !why.textContent.includes(t.why.text) || !(why.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING)) out.why.push(`${t.title}: no why at the top of its panel`);
          else if (t.why.user && why.querySelector(".who")?.textContent !== t.why.user) out.why.push(`${t.title}: the user's tag is missing`);
          if ([...document.querySelectorAll("#codeM > p")].some((p) => p.textContent === t.sentence)) out.why.push(`${t.title}: the old paragraph of step sentences is still there`);
        }
        const sample = PROPOSALS.find((p) => p.name === t.proposal)?.sample;
        if (sample?.name) { const s = [...document.querySelectorAll("#codeM p.smp")]; if (s.length !== 1 || !s[0].textContent.includes(`Sample: ${sample.name}.`)) out.ex.push(`${t.title}: the sample is not said once`); }
        for (let i = 0; i < t.steps.length; i++) {
          const st = t.steps[i]; if (!st.example && !st.picture) continue;
          api.go(i); await wait(60); const li = cur(), where = `${t.title} step ${i + 1}`;
          if (st.example) { out.exN++; if (li?.querySelector("em.ex")?.textContent !== st.example) out.ex.push(`${where}: its example isn't shown`); }
          if (st.picture) {
            out.picN++; li.scrollIntoView({ block: "nearest" }); await wait(30);
            const pic = li.querySelector(".pic"), box = R(document.getElementById("codeM")); if (!pic) { out.pic.push(`${where}: no picture`); continue; }
            const labels = [...pic.querySelectorAll(".mk, .gp")];
            for (const m of st.picture.marks) if (!labels.some((l) => l.textContent.replace(/\s+/g, "") === `${m.label}${m.value}${st.picture.unit || ""}`.replace(/\s+/g, ""))) out.pic.push(`${where}: mark "${m.label}" isn't drawn`);
            if (pic.querySelectorAll(".pt").length !== st.picture.marks.length) out.pic.push(`${where}: ${pic.querySelectorAll(".pt").length} ticks for ${st.picture.marks.length} marks`);
            if (st.picture.gap && !labels.some((l) => l.classList.contains("gp") && l.textContent === st.picture.gap)) out.pic.push(`${where}: the gap label isn't drawn`);
            for (const l of labels) { const r = R(l); if (r.left < box.left || r.right > box.right || r.top < box.top || r.bottom > box.bottom || !r.width) out.pic.push(`${where}: "${l.textContent}" is outside the panel`); }
            labels.forEach((a, j) => labels.slice(j + 1).forEach((b) => { const p = R(a), q = R(b); if (Math.min(p.right, q.right) > Math.max(p.left, q.left) && Math.min(p.bottom, q.bottom) > Math.max(p.top, q.top)) out.pic.push(`${where}: "${a.textContent}" overlaps "${b.textContent}"`); }));
          }
        }
        // the sample row on the type cards, once the data is open
        if (!sample?.values) continue;
        for (let i = 0; i < t.steps.length; i++) {
          api.go(i); await wait(40); if (!api.dataOpen()) await press();
          for (const card of cur()?.querySelectorAll(".ty") || []) for (const tr of card.querySelectorAll("tr")) {
            const key = `${card.dataset.type}.${tr.cells[0].textContent.replace("?", "")}`; if (!Object.hasOwn(sample.values, key)) continue;
            out.svN++; if (!tr.cells[2]?.textContent.startsWith(String(sample.values[key]))) out.sv.push(`${t.title} step ${i + 1}: ${key} doesn't show ${sample.values[key]}`);
          }
        }
      }
      // "Show data" opens and folds the cards, and stays as set while the reader steps
      const t = traces.find((x) => x.steps.filter((s) => s.in || s.out || s.uses || s.changes).length >= 2);
      if (!t) out.fold.push("no flow with two steps that carry data");
      else {
        const at = t.steps.map((s, i) => [s, i]).filter(([s]) => s.in || s.out || s.uses || s.changes).map(([, i]) => i);
        const cards = () => cur()?.querySelectorAll(".ty, .sts, .spec").length || 0;
        await api.play(t.id, at[0]); await wait(100);
        if (document.querySelectorAll("#codeM .ty, #codeM .sts, #codeM .spec").length || api.dataOpen()) out.fold.push("the data is open before it is pressed");
        await press(); if (!cards() || cur().querySelector("button[data-fold]")?.getAttribute("aria-expanded") !== "true") out.fold.push("pressing Show data doesn't open the cards");
        api.go(at[1]); await wait(60); if (!cards()) out.fold.push("the data folds again after a step");
        document.querySelector('#codeN button[data-nav="-1"]')?.click(); await wait(60); if (!api.dataOpen() || !cur()?.querySelector(".dat")) out.fold.push("the data folds again after Back");
        await press(); if (cards() || document.querySelectorAll("#codeM .ty").length) out.fold.push("pressing it again doesn't fold the cards");
        api.go(at[1]); await wait(60); if (cards()) out.fold.push("the data opens again by itself after a step");
      }
      document.getElementById("codeX").click();
      return out;
    });
    // the text budget: every step of every planned flow, data folded
    const words = await page.evaluate(measureWords);
    writeFileSync(`${out}/words.json`, JSON.stringify(words, null, 1));
    const over = words.steps.filter((s) => s.cur > 45 || s.other > 20).map((s) => `${s.flow} step ${s.step}: ${s.cur} words on the current step, up to ${s.other} on the others`);
    let base = null;
    if (baseFile) { const bp = await ctx.newPage(); await bp.goto("file://" + path.resolve(baseFile)); await bp.waitForTimeout(3500); base = await bp.evaluate(measureWords); await bp.close(); writeFileSync(`${out}/words-base.json`, JSON.stringify(base, null, 1)); }
    const more = base ? words.steps.filter((s) => { const b = base.steps.find((x) => x.id === s.id && x.step === s.step); return !b || s.panel >= b.panel; }).map((s) => `${s.flow} step ${s.step}: ${s.panel} words`) : [];
    const sum = (w, f) => w.steps.filter((s) => s.flow === f).reduce((n, s) => n + s.panel, 0);
    const per = [...new Set(words.steps.map((s) => s.flow))].map((f) => `${f}: ${base ? `${sum(base, f)} -> ` : ""}${sum(words, f)}`).join("; ");
    check(`every planned flow says why at the top of its panel and under its button in the overview (${Mn.whyN} flows)`, Mn.why.length === 0 && Mn.whyN > 0, Mn.why.slice(0, 3).join("; "));
    if (Mn.picN) check(`a rule step's picture draws every mark and the gap, inside the panel, no labels overlapping (${Mn.picN} pictures)`, Mn.pic.length === 0, Mn.pic.slice(0, 3).join("; "));
    check(`a step's example is shown, the sample is named once, and open type cards show its values (${Mn.exN} examples, ${Mn.svN} values)`, Mn.ex.length + Mn.sv.length === 0 && (Mn.exN + Mn.svN) > 0, [...Mn.ex, ...Mn.sv].slice(0, 3).join("; "));
    check(`text budget, data folded: a step at most 20 words, the current one at most 45${base ? ", and fewer words in the panel than the base map at every step" : " (no base map given: not compared)"}`,
          over.length + more.length === 0 && words.steps.length > 0, [...over, ...more].slice(0, 3).join("; ") || `panel words per flow ${per}`);
    check("Show data opens and folds the cards, and stays as set while stepping", Mn.fold.length === 0, Mn.fold.join("; "));
  }
}

// 5. Words fit inside their boxes, and arrow labels sit clear of boxes: at the first view, and with every box that
//    holds boxes opened (closed boxes: no name or summary cut off; open boxes: header text ends above the boxes inside).
const fitProblems = () => page.evaluate(() => {
  document.getAnimations().forEach((a) => a.finish());
  const bad = [], R = (e) => e.getBoundingClientRect(), boxes = [...document.querySelectorAll(".n")];
  for (const el of boxes) {
    const box = R(el), id = el.dataset.id, isOpen = el.classList.contains("open");
    const name = el.querySelector(":scope > b"), sum = el.querySelector(":scope > .s"), texts = [name, sum].filter(Boolean);
    if (!isOpen && name && name.scrollWidth > name.clientWidth + 1) bad.push(`${id}: name cut off`);
    if (!isOpen && sum && sum.scrollHeight > sum.clientHeight + 1) bad.push(`${id}: summary cut off`);
    if (texts.some((t) => [...t.getClientRects()].some((q) => q.bottom > box.bottom + 1 || q.right > box.right + 1))) bad.push(`${id}: text spills out`);
    const count = el.querySelector(":scope > .c");
    if (!isOpen && count && count.offsetParent && sum) {
      const c = R(count);
      if ([...sum.getClientRects()].some((q) => Math.min(q.right, c.right) > Math.max(q.left, c.left) && Math.min(q.bottom, c.bottom) > Math.max(q.top, c.top) + 1)) bad.push(`${id}: the count sits on the summary`);
    }
    if (isOpen) {
      const inner = boxes.filter((k) => k !== el && (() => { const q = R(k); return q.left >= box.left && q.right <= box.right && q.top >= box.top && q.bottom <= box.bottom; })());
      const textEnd = Math.max(...texts.flatMap((t) => [...t.getClientRects()].map((q) => q.bottom)));
      if (inner.length && textEnd > Math.min(...inner.map((k) => R(k).top)) - 6) bad.push(`${id}: header text runs into the boxes inside it`);
    }
  }
  for (const l of document.querySelectorAll("#edges g.lb rect")) {
    const q = R(l);
    for (const el of boxes) {
      const k = R(el), inside = q.left >= k.left && q.right <= k.right && q.top >= k.top && q.bottom <= k.bottom;
      if (Math.min(q.right, k.right) - Math.max(q.left, k.left) > 2 && Math.min(q.bottom, k.bottom) - Math.max(q.top, k.top) > 2
          && !(el.classList.contains("open") && inside)) bad.push(`label "${l.nextElementSibling?.textContent}" covers ${el.dataset.id}`);
    }
  }
  return bad;
});
await page.evaluate(() => window.__atlasFit.reset()); await page.waitForTimeout(1200);
const fitTop = await fitProblems();
const opened = await page.evaluate(() => window.__atlasFit.openAll()); await page.waitForTimeout(1200);
const fitOpen = await fitProblems();
await shot("7-all-open");
check("words fit inside their boxes, and arrow labels sit clear of boxes", fitTop.length + fitOpen.length === 0,
      `first view: ${fitTop.length}, all ${opened} boxes open: ${fitOpen.length}` + (fitTop.length + fitOpen.length ? "; " + [...fitTop, ...fitOpen].slice(0, 4).join("; ") : ""));
await page.evaluate(() => window.__atlasFit.reset());

check("no page errors", errors.length === 0, errors.slice(0, 3).join(" | "));
console.log(results.join("\n"));
await browser.close();
process.exit(results.some((r) => r.startsWith("FAIL")) ? 1 : 0);
