import { expect, test } from "@playwright/test";

const HOSTED = "http://127.0.0.1:4173"; // the Vercel build, served from a different origin than the engine
const ENGINE = "http://127.0.0.1:8799";

test("hosted web app: says how to start ReelForge, then connects by itself", async ({ page }) => {
  await page.goto(HOSTED);
  await page.evaluate(() => localStorage.setItem("reelforge.engine", "http://127.0.0.1:8798"));
  await page.reload();
  await expect(page.getByTestId("connect")).toBeVisible();

  await page.getByText("Trouble connecting?").click();
  await page.getByTestId("engine-url").fill(ENGINE);
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("heading", { name: "Recreate a reel" })).toBeVisible({ timeout: 10_000 });
});
