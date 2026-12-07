import { expect, test } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const reel = process.env.E2E_REEL ?? path.resolve(__dirname, "..", "..", ".scratch", "e2e", "synthetic_reel.mp4");

test("submit local file → progress → review → edit caption → regenerate", async ({ page }) => {
  await page.goto("/#/new");
  await expect(page.getByTestId("device")).toBeVisible();

  // 1. submit a local file in fast mode
  await page.getByTestId("file-input").setInputFiles(reel);
  await page.getByTestId("mode-fast").check();
  // painting the text out takes minutes: keep the end-to-end check quick
  if (await page.getByTestId("inpaint-off").isEnabled()) await page.getByTestId("inpaint-off").check();
  await page.getByTestId("submit").click();

  // 2. progress screen streams stages until done
  await expect(page).toHaveURL(/#\/job\//);
  await expect(page.getByTestId("stage-import")).toBeVisible();
  await expect(page.getByTestId("log")).not.toBeEmpty({ timeout: 60_000 });
  await expect(page.getByTestId("job-status")).toHaveText("done", { timeout: 15 * 60 * 1000 });
  for (const s of ["cuts", "stems", "beats", "speech", "ocr", "textstyle", "motion", "layers", "timeline"]) {
    await expect(page.getByTestId(`stage-${s}`)).toContainText(/s/);
  }
  await expect(page.getByTestId("result")).toBeVisible();
  // rebuilt layers: editable text / overlays / insets / effects
  await page.getByTestId("pane-layers").click();
  await expect(page.getByTestId("layers-panel")).toBeVisible();
  await page.getByTestId("layers-tab-effects").click();
  await page.getByTestId("layers-tab-text").click();
  await page.getByTestId("pane-log").click();
  await expect(page.getByTestId("log")).toBeVisible();

  // 3. open review
  await page.getByTestId("open-review").click();
  await expect(page.getByTestId("review")).toBeVisible();
  await expect(page.getByTestId("cut-item").first()).toBeVisible();
  await expect(page.getByTestId("stem-player")).toBeVisible();
  await expect(page.getByTestId("cut-beat-panel")).toContainText("cuts within 50 ms");

  // 4. edit a caption's text
  const caps = page.getByTestId("ocr-caption");
  await expect(caps.first()).toBeVisible();
  await caps.first().click();
  await page.getByTestId("caption-text").fill("EDITED BY PLAYWRIGHT");
  await page.getByTestId("caption-apply").click();
  await expect(caps.first()).toContainText("EDITED BY PLAYWRIGHT");

  // also exercise cut deletion
  await page.getByTestId("cut-item").first().click();
  await page.getByTestId("delete-cut").click();

  // 5. regenerate without re-running analyzers
  await page.getByTestId("regenerate").click();
  await expect(page.getByTestId("regen-ok")).toBeVisible({ timeout: 60_000 });

  // the regenerated captions.srt contains the edit
  const jobId = page.url().split("/review/")[1];
  const srt = await page.request.get(`/api/jobs/${jobId}/file/captions_srt`);
  expect(await srt.text()).toContain("EDITED BY PLAYWRIGHT");
});
