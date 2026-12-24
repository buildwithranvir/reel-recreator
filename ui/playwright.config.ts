import { defineConfig } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const root = path.resolve(__dirname, "..");
const work = path.join(root, ".scratch", "e2e");
const PORT = 8799;

// A home of its own: the app practises and makes videos by itself, and a test must never do that on the real videos.
// Only the downloaded models are shared.
const home = path.join(work, "home");
const models = path.join(process.env.LOCALAPPDATA ?? "", "reelforge", "models");
fs.mkdirSync(home, { recursive: true });
if (process.env.LOCALAPPDATA && fs.existsSync(models) && !fs.existsSync(path.join(home, "models"))) fs.symlinkSync(models, path.join(home, "models"), "junction");

export default defineConfig({
  testDir: "./tests",
  timeout: 20 * 60 * 1000, // first run loads models
  expect: { timeout: 15_000 },
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  globalSetup: "./tests/global-setup.ts",
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "retain-on-failure", viewport: { width: 1500, height: 950 } },
  webServer: [
    {
      command: `uv run --no-sync reelforge ui --no-browser --port ${PORT} --out "${path.join(work, "out")}"`,
      cwd: root,
      url: `http://127.0.0.1:${PORT}/api/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      // a fresh DB per run (the server already holds it open by the time globalSetup runs, so never delete it there)
      env: { REELFORGE_HOME: home, REELFORGE_DB: path.join(work, `jobs-${Date.now()}.sqlite3`), REELFORGE_LABELS: path.join(work, "labels"), REELFORGE_CAPCUT_INSTALL: "0" },
    },
    {
      // the hosted (Vercel) build, served from another origin: every engine call is cross-origin (CORS + CSRF header)
      command: "npm run build:hosted && npm run preview:hosted",
      cwd: __dirname,
      url: "http://127.0.0.1:4173",
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
