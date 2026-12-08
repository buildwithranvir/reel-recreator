import { expect, test } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const reel = process.env.E2E_REEL ?? path.resolve(__dirname, "..", "..", ".scratch", "e2e", "synthetic_reel.mp4");

test("one project: drop a reel → shot list → layers → correct a caption", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("device")).toHaveText("Ready");

  // 1. the reel is taken apart
  await page.getByTestId("reel-input").setInputFiles(reel);
  await expect(page).toHaveURL(/#\/project\//);
  await expect(page.getByTestId("shot-list")).toBeVisible({ timeout: 5 * 60 * 1000 });
  await expect(page.getByTestId("need-row").first()).toBeVisible();

  // 2. no edit yet: the Edit tab says what to do
  await page.getByTestId("tab-edit").click();
  await expect(page.getByText("No edit yet")).toBeVisible();

  // 3. the same project's layers
  await page.getByTestId("tab-layers").click();
  await page.getByTestId("start-layers").click();
  await expect(page.getByTestId("layers")).toBeVisible({ timeout: 18 * 60 * 1000 });
  await expect(page.getByRole("heading", { name: "Sound" })).toBeVisible();

  // 4. review: edit a caption, write the projects again
  await page.getByTestId("open-review").click();
  await expect(page.getByTestId("review")).toBeVisible();
  const caps = page.getByTestId("ocr-caption");
  await caps.first().click();
  await page.getByTestId("caption-text").fill("EDITED BY PLAYWRIGHT");
  await page.getByTestId("caption-apply").click();
  await page.getByTestId("regenerate").click();
  await expect(page.getByTestId("regen-ok")).toBeVisible({ timeout: 60_000 });
  const id = page.url().split("/review/")[1];
  expect(await (await page.request.get(`/api/jobs/${id}/file/captions_srt`)).text()).toContain("EDITED BY PLAYWRIGHT");

  // 5. one project on the home page, not two
  await page.goto("/#/");
  await expect(page.getByTestId("project")).toHaveCount(1);
});
