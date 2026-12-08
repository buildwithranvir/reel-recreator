import { expect, test } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const reel = process.env.E2E_REEL ?? path.resolve(__dirname, "..", "..", ".scratch", "e2e", "synthetic_reel.mp4");

test("one page: add a reel, see its cuts, get a list of clips, move through it, separate its layers", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(e.message));
  await page.goto("/");
  await page.getByTestId("reel-input").setInputFiles(reel);

  // the cuts and the list of clips
  await expect(page.getByTestId("shot").first()).toBeVisible({ timeout: 5 * 60 * 1000 });
  await expect(page.getByTestId("need")).toBeVisible();
  await expect(page.getByTestId("need-row").first()).toBeVisible();

  // moving through it: the playhead and the video go together
  const box = (await page.getByTestId("timeline").boundingBox())!;
  await page.mouse.move(box.x + 10, box.y + 5);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2, box.y + 5, { steps: 20 });
  await page.mouse.up();
  await expect
    .poll(() => page.getByTestId("video").evaluate((v: HTMLVideoElement) => Math.abs(v.currentTime / v.duration - 0.5)))
    .toBeLessThan(0.05);

  // nothing to change yet, and it says why
  await page.getByTestId("tab-change").click();
  await expect(page.getByText("Nothing to change yet")).toBeVisible();

  // the layers of the original
  await page.getByTestId("tab-export").click();
  await page.getByTestId("start-layers").click();
  await expect(page.getByTestId("layers-status")).toBeVisible();
  await expect(page.getByTestId("layers")).toBeVisible({ timeout: 18 * 60 * 1000 });

  // one project, not two
  await page.goto("/#/");
  await expect(page.getByTestId("project")).toHaveCount(1);
  expect(problems).toEqual([]);
});
