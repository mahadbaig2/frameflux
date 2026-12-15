import { expect, test } from "@playwright/test";

test("saved demo events open video at the confirmation offset", async ({ page }) => {
  await page.goto("/monitor");
  await expect(page.getByRole("heading", { name: "Diagnostics" })).toBeVisible();
  await expect(page.getByText("Input / effective FPS")).toBeVisible();
  await expect.poll(async () => {
    const response = await page.request.get("/api/v1/events?limit=20");
    return (await response.json()).some((event: {playback?: {url?: string}}) => event.playback?.url === "/demo.mp4");
  }, { timeout: 15000 }).toBeTruthy();
  await page.locator("video").evaluate((video: HTMLVideoElement) => video.pause());
  await page.goto("/events");
  const button = page.getByRole("button", { name: /Review video/ }).first();
  const offset = Number((await button.innerText()).match(/[\d.]+(?=s)/)?.[0]);
  await button.click();
  const dialog = page.getByRole("dialog");
  const video = dialog.getByLabel("Event playback");
  await expect.poll(async () => video.evaluate((element: HTMLVideoElement, expected) =>
    Math.abs(element.currentTime - expected), offset)).toBeLessThan(0.06);
  await expect(dialog.getByText("Settings revision")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
});
