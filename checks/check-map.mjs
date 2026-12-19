// Check a built code map the way a reader uses it: opened from disk, network off.
//   node checks/check-map.mjs <map.html> [screenshots dir]
// Needs @playwright/test (npm install in this folder, then: npx playwright install chromium).
// Exits 1 if any check fails.
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";

const [file, out = "map-check-shots"] = process.argv.slice(2);
if (!file) { console.error("usage: node checks/check-map.mjs <map.html> [screenshots dir]"); process.exit(2); }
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

// 1. The map draws, and its data loaded from inside the file.
check("the map draws its top level", (await page.locator(".n").count()) > 0, `${await page.locator(".n").count()} boxes`);
const data = await page.evaluate(async () => ({ source: Object.keys(await (await fetch("source.json")).json()).length }));
check("the code is inside the file", data.source > 0, `${data.source} files`);
await shot("1-top");

// 2. Search finds a file by name, opens the map down to it and shows its code.
const target = await page.evaluate(() => DATA.nodes.find((n) => n.kind === "file" && n.lines > 30));
await page.keyboard.press("/");
await input.fill(target.name.split("/").pop());
const row = list.locator("button", { hasText: target.path }).first();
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
  await page.locator("#flowsB").click();
  check("the Flows button lists every flow", (await list.locator("button").count()) === total, `${total} flows`);
  await page.locator("#flowsB").click();
  const first = await page.evaluate(() => (FLOWS.find((t) => t.level === "full") || FLOWS[0]).title);
  await input.fill(first);
  await list.locator("button").first().waitFor();
  await page.keyboard.press("Enter");
  await page.waitForTimeout(2200);
  const badges = await page.evaluate(() => [...document.querySelectorAll(".n[data-flow]")].length);
  check("playing a flow numbers its boxes on the map", badges >= 2, `${first}: ${badges} boxes marked`);
  check("the flow panel lists the steps", (await panel.locator(".steps li").count()) >= 3);
  await shot("3-flow");
  await page.keyboard.press("Escape");
  const bad = await page.evaluate(async () => {
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const squash = (s) => s.replace(/\s+/g, " ").trim();
    const problems = [];
    for (const t of FLOWS) {
      document.getElementById("findI").value = "";
      document.getElementById("flowsB").click(); await wait(20);
      const row = [...document.querySelectorAll("#findR button")].find((b) => b.querySelector("b").textContent === t.title && b.innerText.includes(t.entries[0]));
      if (!row) { problems.push(`${t.id}: not in the list`); continue; }
      row.click(); await wait(700);
      for (let i = 0; i < t.steps.length; i++) {
        const at = document.querySelector("#codeB div.at");
        if (!at || !squash(at.textContent).includes(squash(t.steps[i].text))) problems.push(`${t.id} step ${i + 1}: its line isn't shown`);
        document.querySelector('#codeN button[data-nav="1"]')?.click(); await wait(15);
      }
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); await wait(40);
    }
    return problems;
  });
  check(`all ${total} flows play, and every step shows the line it quotes`, bad.length === 0, bad.slice(0, 4).join("; "));
}

check("no page errors", errors.length === 0, errors.slice(0, 3).join(" | "));
console.log(results.join("\n"));
await browser.close();
process.exit(results.some((r) => r.startsWith("FAIL")) ? 1 : 0);
