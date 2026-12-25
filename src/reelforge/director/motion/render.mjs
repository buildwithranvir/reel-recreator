// node render.mjs jobs.json : draws every job to a video, in one browser. Prints one JSON line per job.
// job: {id, scene, props, theme, w, h, dur, fps, clear, place, out, shots?: [t, ...]}  shots: only these moments, as PNGs <out>.<n>.png
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { readFile, writeFile } from "node:fs/promises";
import { extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const here = fileURLToPath(new URL(".", import.meta.url));
const { jobs, files = {}, browser: root, pages = 4 } = JSON.parse(await readFile(process.argv[2], "utf8"));
const { chromium } = createRequire(resolve(root, "package.json"))("playwright-core");

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".ttf": "font/ttf", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".svg": "image/svg+xml" };
// only this folder, and the files a job names (as /f/<key>)
const server = createServer(async (q, a) => {
  const p = decodeURIComponent(new URL(q.url, "http://x").pathname);
  const f = p.startsWith("/f/") ? files[p.slice(3)] : normalize(join(here, p));
  try {
    if (!f || (!p.startsWith("/f/") && !f.startsWith(normalize(here)))) throw 0;
    const d = await readFile(f);
    a.writeHead(200, { "content-type": TYPES[extname(f).toLowerCase()] || "application/octet-stream" }).end(d);
  } catch {
    a.writeHead(404).end();
  }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;

const args = ["--force-color-profile=srgb", "--font-render-hinting=none", "--disable-lcd-text"];
let b;
for (const o of [{}, { channel: "msedge" }, { channel: "chrome" }])
  try {
    b = await chromium.launch({ args, ...o });
    break;
  } catch (e) {
    if (o.channel === "chrome") throw e;
  }
const ctx = await b.newContext({ viewport: { width: 1920, height: 1080 } });
await ctx.route("**/*", (r) => (r.request().url().startsWith(base) || r.request().url().startsWith("data:") ? r.continue() : r.abort())); // nothing from outside

async function open(job) {
  const p = await ctx.newPage();
  const errs = [];
  p.on("pageerror", (e) => errs.push(e.message));
  await p.setViewportSize({ width: job.w, height: job.h });
  await p.goto(base + "/stage.html");
  await p.waitForFunction(() => window.setup);
  await p.evaluate((j) => window.setup(j), job);
  const c = await ctx.newCDPSession(p);
  await c.send("Emulation.setDefaultBackgroundColorOverride", { color: { r: 0, g: 0, b: 0, a: 0 } });
  let was = null, last = null;
  const shot = async (t) => {
    // subtitles and cards stand still most of the time: a picture in which nothing moved is not taken again
    const now = await p.evaluate(([x, calm]) => (window.seek(x), calm ? [...document.querySelectorAll("[style]")].map((e) => e.style.cssText).join("|") : null), [t, job.scene === "placed"]);
    if (errs.length) throw new Error(errs[0]);
    if (now !== null && now === was) return last;
    const r = await c.send("Page.captureScreenshot", { format: "png", optimizeForSpeed: true });
    was = now;
    return (last = Buffer.from(r.data, "base64"));
  };
  return { p, shot };
}

function encoder(job) {
  const enc = job.clear && job.scene === "placed"
    ? ["-c:v", "qtrle", "-pix_fmt", "argb"] // only what changes is written: much quicker for things that stand still
    : job.clear
    ? ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-vendor", "apl0"]
    : ["-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"];
  const f = spawn("ffmpeg", ["-v", "error", "-y", "-f", "image2pipe", "-framerate", String(job.fps), "-i", "-", ...enc, job.out], { stdio: ["pipe", "ignore", "pipe"], windowsHide: true });
  let err = "";
  f.stderr.on("data", (d) => (err += d));
  f.stdin.on("error", () => 0);
  let ended = false, wake = () => 0;
  f.stdin.on("drain", () => wake());
  f.on("close", () => ((ended = true), wake()));
  const room = () => (ended ? null : new Promise((r) => (wake = r)));
  return { f, room, done: new Promise((r, x) => f.on("close", (k) => (k ? x(new Error(err.slice(-300))) : r()))) };
}

async function run(job) {
  const t0 = Date.now();
  const open_ = [];
  try {
    const say = { id: job.id, faults: [] };
    if (job.shots) {
      const v = await open(job);
      open_.push(v);
      for (const [n, t] of job.shots.entries()) {
        await writeFile(`${job.out}.${n}.png`, await v.shot(t));
        say.faults.push(...(await v.p.evaluate(() => window.faults())).map((x) => [t, ...x]));
        say.faults.push(...(await v.p.evaluate((x) => (window.look ? window.look(x) : []), t)).map((x) => [t, "look", x]));
      }
    } else {
      const N = Math.round(job.dur * job.fps), K = Math.min(pages, N), done = new Map();
      for (let k = 0; k < K; k++) open_.push(await open(job));
      const e = encoder(job);
      let next = 0, sent = 0;
      const flush = async () => {
        while (done.has(sent)) {
          const d = done.get(sent);
          done.delete(sent++);
          if (!e.f.stdin.write(d)) await e.room();
        }
      };
      let line = Promise.resolve();
      await Promise.all(open_.map(async (v) => {
        while (next < N) {
          const i = next++;
          while (i - sent > 40) await new Promise((r) => setTimeout(r, 4)); // never many pictures in memory
          done.set(i, await v.shot(i / job.fps));
          line = line.then(flush);
          if (i % 15 === 0 || i === N - 1) console.log(JSON.stringify({ job: job.id, frame: i + 1, of: N }));
        }
      }));
      await line;
      e.f.stdin.end();
      await e.done;
    }
    say.ms = Date.now() - t0;
    console.log(JSON.stringify(say));
  } catch (e) {
    console.log(JSON.stringify({ id: job.id, error: String(e.message || e).slice(0, 400) }));
  }
  for (const v of open_) await v.p.close().catch(() => 0);
}
const stills = jobs.filter((j) => j.shots), films = jobs.filter((j) => !j.shots);
await Promise.all([...Array(pages)].map(async () => { while (stills.length) await run(stills.shift()); }));
for (const j of films) await run(j);
await b.close();
server.close();
