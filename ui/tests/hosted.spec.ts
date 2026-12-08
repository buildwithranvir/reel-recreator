import { expect, test } from "@playwright/test";

const HOSTED = "http://127.0.0.1:4173"; // the Vercel build, served from a different origin than the engine
const ENGINE = "http://127.0.0.1:8799";

test("hosted web app: front page until the engine is found, then the app", async ({ page }) => {
  await page.goto(HOSTED);
  await page.evaluate(() => localStorage.setItem("reelforge.engine", "http://127.0.0.1:8798"));
  await page.reload();
  await expect(page.getByTestId("connect")).toBeVisible();
  await expect(page.getByTestId("engine-status")).toContainText("Not running");

  // pointed at the running engine, it connects without a reload
  await page.getByText("Engine address (advanced)").click();
  await page.getByTestId("engine-url").fill(ENGINE);
  await page.getByRole("button", { name: "Save & retry" }).click();
  await expect(page.getByTestId("engine-status")).toContainText("Ready");
  await expect(page.getByTestId("reel-drop")).toBeVisible();
  for (const [link, text] of [["My clips", "My clips"], ["Learning", "What it has learned"]]) {
    await page.getByRole("link", { name: link }).click();
    await expect(page.getByRole("heading", { name: text })).toBeVisible();
  }
});
