// Record a map's time-lapse as an MP4: every step drawn exactly (animations paused and stepped), no screen capture.
//   node checks/record-timelapse.mjs <map-flows.html> --out <video.mp4> [--fps 30] [--seconds 40] [--size 1920x1080] [--no-flows]
// --seconds is the time spent on commits; each flow that becomes possible adds 2–3 s on top.
// Needs @playwright/test (as check-map.mjs) and ffmpeg on PATH.
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import path from "node:path";

const args = process.argv.slice(2);
const opt = (name, fallback) => { const i = args.indexOf("--" + name); return i > -1 ? args[i + 1] : fallback; };
const file = args[0], out = opt("out", "timelapse.mp4"), fps = +opt("fps", 30), seconds = +opt("seconds", 30);
const [W, H] = opt("size", "1920x1080").split("x").map(Number), flows = !args.includes("--no-flows");
if (!file || file.startsWith("--")) { console.error("usage: node checks/record-timelapse.mjs <map.html> --out video.mp4"); process.exit(2); }

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
await ctx.setOffline(true);
const page = await ctx.newPage();
const errors = []; page.on("pageerror", (e) => errors.push(String(e)));
await page.goto("file://" + path.resolve(file));
await page.waitForTimeout(3500);
if (!(await page.evaluate(() => !!window.__timelapse))) { console.error("this map has no time-lapse: build it with --timelapse"); process.exit(2); }
await page.locator("#more").click(); await page.locator("#tlB").click(); await page.waitForTimeout(1500);
const steps = await page.evaluate(() => window.__timelapse.steps);

const ffmpeg = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(fps), "-i", "-",
  "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], { stdio: ["pipe", "inherit", "inherit"] });
const done = new Promise((resolve, reject) => ffmpeg.on("close", (code) => (code ? reject(new Error("ffmpeg exited " + code)) : resolve())));
let frames = 0;
const write = (buf) => new Promise((resolve) => (ffmpeg.stdin.write(buf) ? resolve() : ffmpeg.stdin.once("drain", resolve)));

// One video frame: ease the camera toward `target` (a box in map coordinates), advance the page's animations by
// one frame on a virtual clock, and take the picture. Each animation keeps its own start time, so one that
// outlasts a step carries on into the next instead of starting over.
await page.evaluate(() => { window.__rec = { now: 0, start: new WeakMap() }; });
async function frame(target, ease = 0.18) {
  await page.evaluate(({ target, ease, dt }) => {
    window.__timelapse.camera(target, ease);
    const rec = window.__rec;
    rec.now += dt;
    for (const a of document.getAnimations()) {
      if (!rec.start.has(a)) rec.start.set(a, rec.now - dt);
      a.pause();
      a.currentTime = Math.min(rec.now - rec.start.get(a), a.effect?.getComputedTiming().endTime ?? Infinity);
    }
  }, { target, ease, dt: 1000 / fps });
  await write(await page.screenshot({ type: "png" }));
  frames++;
}
const hold = async (n, target) => { for (let k = 0; k < n; k++) await frame(target, 0.2); };

const per = Math.max(2, Math.round((seconds * fps) / steps));
const tl = (fn, arg) => page.evaluate(fn, arg);
// Opening card over the first frame, then commits; the camera eases toward the player's own focus for each
// step (the boxes that changed lately, with an overview every 25 steps); flows zoom in and out; closing card.
await tl(() => { window.__timelapse.seek(0); window.__timelapse.camera(window.__timelapse.frame(), 1); window.__timelapse.card("intro"); });
await hold(Math.round(fps * 2.5), await tl(() => window.__timelapse.frame()));
await tl(() => window.__timelapse.card(null));
for (let i = 1; i < steps; i++) {
  await tl((i) => window.__timelapse.seekAnimated(i), i);
  const target = await tl((i) => window.__timelapse.focus(i), i);
  const n = (await tl((i) => window.__timelapse.changed(i), i)) ? per : Math.max(1, Math.round(per / 3));
  for (let k = 0; k < n; k++) await frame(target, 0.1);
  if (flows) for (const id of await tl((i) => window.__timelapse.born(i), i)) {
    const box = await tl((id) => window.__timelapse.cameoFrame(id), id);
    const count = await tl((id) => window.__timelapse.cameoSteps(id), id);
    await tl((id) => window.__timelapse.cameoStep(id, 0), id);
    for (let r = 0; r < Math.round(fps * 0.6); r++) await frame(box, 0.2);   // fly in
    for (let k = 1; k < count; k++) {
      await tl(({ id, k }) => window.__timelapse.cameoStep(id, k), { id, k });
      for (let r = 0; r < 3; r++) await frame(box, 0.3);
    }
    await hold(Math.round(fps * 0.7), box);
    await tl(() => window.__timelapse.cameoClear());
    for (let r = 0; r < Math.round(fps * 0.5); r++) await frame(target, 0.2);  // fly back out
  }
  if (i % 25 === 0) console.log(`step ${i} of ${steps - 1}, ${frames} frames`);
}
const all = await tl(() => window.__timelapse.frame());
for (let r = 0; r < Math.round(fps * 0.8); r++) await frame(all, 0.15);
await tl(() => window.__timelapse.card("outro"));
await hold(fps * 3, all);
ffmpeg.stdin.end();
await done;
await browser.close();
console.log(`${out}: ${frames} frames, ${(frames / fps).toFixed(1)} s at ${fps} fps, ${W}x${H}${errors.length ? `; page errors: ${errors.slice(0, 2).join(" | ")}` : ""}`);
process.exit(errors.length ? 1 : 0);
