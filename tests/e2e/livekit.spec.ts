import { expect, test } from "@playwright/test";

test("LiveKit carries sampled frames and predictions without fallback", async ({ page }) => {
  test.skip(process.env.TEST_LIVEKIT !== "1", "Needs the local media profile");
  const fallback: string[] = [];
  page.on("request", (req) => {
    if (new URL(req.url()).pathname.endsWith("/frame")) fallback.push("HTTP");
  });
  page.on("websocket", (ws) => {
    if (new URL(ws.url()).pathname.endsWith("/live")) fallback.push("WS");
  });
  const grant = page.waitForResponse((res) => res.url().endsWith("/grant"));
  await page.goto("/monitor");
  const response = await grant;
  expect(response.ok()).toBeTruthy();
  const session = response.url().slice(0, -6);
  await expect(page.getByText(/Session .*LiveKit/)).toBeVisible({ timeout: 25000 });
  await expect.poll(async () => {
    const status = await page.request.get(session);
    return (await status.json()).completed_frames;
  }, { timeout: 10000 }).toBeGreaterThan(4);
  await page.locator("video").first().evaluate((video: HTMLVideoElement) => video.pause());
  await expect(page.getByText("Standby", { exact: true }).first()).toBeVisible();
  expect(fallback).toEqual([]);
});
