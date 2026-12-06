import { expect, test } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const reel = process.env.E2E_REEL ?? path.resolve(__dirname, "..", "..", ".scratch", "e2e", "synthetic_reel.mp4");

const HOSTED = "http://127.0.0.1:4173"; // the Vercel build, served from a different origin than the engine
const ENGINE = "http://127.0.0.1:8799";

test("hosted web app: offline screen, connect to engine, submit by path, review media cross-origin", async ({ page }) => {
  // 1. no engine at the configured address -> connect screen
  await page.goto(HOSTED);
  await page.evaluate(() => localStorage.setItem("reelforge.engine", "http://127.0.0.1:8798"));
  await page.reload();
  await expect(page.getByTestId("connect")).toBeVisible();
  await expect(page.getByTestId("engine-status")).toContainText("offline");

  // 2. point it at the running engine -> connects without a reload
  await page.getByText("Engine address (advanced)").click();
  await page.getByTestId("engine-url").fill(ENGINE);
  await page.getByRole("button", { name: "Save & retry" }).click();
  await expect(page.getByTestId("engine-status")).toContainText("connected");
  await expect(page.getByTestId("device")).toBeVisible();

  // 3. submit by file path (no upload), fast mode
  await page.getByTestId("path-input").fill(`"${reel}"`);
  await page.getByTestId("mode-fast").check();
  await page.getByTestId("submit").click();
  await expect(page).toHaveURL(/#\/job\//);
  await expect(page.getByTestId("job-status")).toHaveText("done", { timeout: 15 * 60 * 1000 });

  // 4. review: the video and a stem load from the engine (cross-origin media)
  await page.getByTestId("open-review").click();
  await expect(page.getByTestId("review")).toBeVisible();
  await expect
    .poll(() => page.evaluate(() => (document.querySelector("video") as HTMLVideoElement | null)?.readyState ?? 0), {
      timeout: 30_000,
    })
    .toBeGreaterThanOrEqual(1);
  await expect(page.getByTestId("cut-item").first()).toBeVisible();
});
