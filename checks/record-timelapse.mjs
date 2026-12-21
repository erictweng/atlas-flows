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
await page.locator("#tlB").click(); await page.waitForTimeout(1500);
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
const hold = async (n, target) => { for (let k = 0; k < n; k++) await frame(target); };

const per = Math.max(2, Math.round((seconds * fps) / steps));
// Where the camera should be at each step: around everything shown over the next few steps, so it pulls
// back before new boxes arrive instead of chasing them.
const shown = [];
for (let i = 0; i < steps; i++) shown.push(await page.evaluate((i) => { window.__timelapse.seek(i); return window.__timelapse.frame(); }, i));
const union = (rs) => { const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y));
  return { x, y, w: Math.max(...rs.map((r) => r.x + r.w)) - x, h: Math.max(...rs.map((r) => r.y + r.h)) - y }; };
const ahead = shown.map((_, i) => union(shown.slice(i, i + 10)));
await page.evaluate(() => window.__timelapse.seek(0));
await page.evaluate((t) => window.__timelapse.camera(t, 1), ahead[0]);
await hold(fps * 2, ahead[0]);
for (let i = 1; i < steps; i++) {
  await page.evaluate((i) => window.__timelapse.seekAnimated(i), i);
  const n = (await page.evaluate((i) => window.__timelapse.changed(i), i)) ? per : Math.max(1, Math.round(per / 3));
  for (let k = 0; k < n; k++) await frame(ahead[i], 0.12);
  if (flows) for (const id of await page.evaluate((i) => window.__timelapse.born(i), i)) {
    const box = await page.evaluate((id) => window.__timelapse.cameoFrame(id), id);
    const count = await page.evaluate((id) => window.__timelapse.cameoSteps(id), id);
    await page.evaluate((id) => window.__timelapse.cameoStep(id, 0), id);
    for (let r = 0; r < Math.round(fps * 0.5); r++) await frame(box, 0.2);   // fly in
    for (let k = 1; k < count; k++) {
      await page.evaluate(({ id, k }) => window.__timelapse.cameoStep(id, k), { id, k });
      for (let r = 0; r < 2; r++) await frame(box, 0.3);
    }
    await hold(Math.round(fps * 0.6), box);
    await page.evaluate(() => window.__timelapse.cameoClear());
    for (let r = 0; r < Math.round(fps * 0.5); r++) await frame(ahead[i], 0.2);  // fly back out
  }
  if (i % 25 === 0) console.log(`step ${i} of ${steps - 1}, ${frames} frames`);
}
await hold(fps * 3, ahead[steps - 1]);
ffmpeg.stdin.end();
await done;
await browser.close();
console.log(`${out}: ${frames} frames, ${(frames / fps).toFixed(1)} s at ${fps} fps, ${W}x${H}${errors.length ? `; page errors: ${errors.slice(0, 2).join(" | ")}` : ""}`);
process.exit(errors.length ? 1 : 0);
