import { expect, test } from "@playwright/test";

test.use({ launchOptions: { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] } });

test("selected webcam track reaches isolated vision worker without JPEG requests", async ({ page }) => {
  test.skip(process.env.TEST_LIVEKIT !== "1", "Needs the local media profile");
  let uploads = 0;
  page.on("request", (req) => {
    if (new URL(req.url()).pathname.endsWith("/frame")) uploads++;
  });
  await page.goto("/monitor");
  await expect(page.getByText(/Session .*File decoder/)).toBeVisible({ timeout: 20000 });
  const grant = page.waitForResponse((res) => res.url().endsWith("/grant"));
  await page.getByRole("button", { name: "Webcam" }).click();
  const response = await grant;
  expect(response.ok()).toBeTruthy();
  const session = response.url().slice(0, -6);
  await expect(page.getByText(/Session .*LiveKit video/)).toBeVisible({ timeout: 20000 });
  await expect.poll(async () => (await (await page.request.get(session)).json()).completed_frames,
    { timeout: 10000 }).toBeGreaterThan(5);
  const stats = await (await page.request.get(session)).json();
  expect(stats.transport).toBe("live");
  expect(stats.received_frames).toBeGreaterThan(stats.completed_frames);
  await page.getByRole("button", { name: "Stop Camera" }).click();
  await expect(page.getByText(/Session .*File decoder/)).toBeVisible({ timeout: 10000 });
  await page.locator("video").evaluate((v: HTMLVideoElement) => v.pause());
  await expect(page.getByText("Standby", { exact: true }).first()).toBeVisible();
  expect(uploads).toBe(0);
});
