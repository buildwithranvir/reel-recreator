import { expect, test } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const reel = process.env.E2E_REEL ?? path.resolve(__dirname, "..", "..", ".scratch", "e2e", "synthetic_reel.mp4");

test("step by step: drop a reel, see it separated, learn which clips are needed", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(e.message));
  await page.goto("/#/recreate");
  await page.getByTestId("reel-input").setInputFiles(reel);

  await expect(page.getByTestId("next")).toBeVisible({ timeout: 5 * 60 * 1000 });
  await expect(page.getByTestId("piece").first()).toBeVisible();
  await page.getByTestId("next").click();
  await expect(page.getByTestId("need")).toContainText(/You need \d+ more clips?|You have every clip/);
  await expect(page.getByTestId("need-row").first()).toBeVisible();

  await page.getByTestId("step-edit").click();
  await expect(page.getByText("No edit yet")).toBeVisible();

  await page.getByRole("link", { name: "All recreated reels" }).click();
  await page.getByRole("link", { name: "Its training" }).click();
  await expect(page.getByTestId("train-status")).toContainText("Nothing to learn yet");

  await page.goto("/#/recreate");
  await expect(page.getByTestId("project")).toHaveCount(1);
  expect(problems).toEqual([]);
});
