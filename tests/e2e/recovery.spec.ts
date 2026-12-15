import { expect, test } from "@playwright/test";

test("backward seek creates a fresh epoch and resumes at the selected time", async ({ page }) => {
  const predictions: { session_id: string; source_us: number }[] = [];
  page.on("websocket", (socket) => {
    if (!socket.url().endsWith("/live")) return;
    socket.on("framereceived", ({ payload }) => {
      const msg = JSON.parse(payload.toString());
      if (msg.type === "prediction") predictions.push(msg);
    });
  });
  await page.goto("/monitor");
  const video = page.locator("video");
  await expect.poll(() => predictions.length, { timeout: 15000 }).toBeGreaterThan(2);
  await video.evaluate((v: HTMLVideoElement) => { v.currentTime = 30; });
  await expect.poll(() => predictions.at(-1)?.source_us).toBeGreaterThanOrEqual(30000000);
  const before = predictions.at(-1)!.session_id;
  await video.evaluate((v: HTMLVideoElement) => { v.currentTime = 2; });
  await expect.poll(() => predictions.at(-1)?.session_id).not.toBe(before);
  expect(predictions.at(-1)!.source_us).toBeLessThan(6000000);
  await video.evaluate((v: HTMLVideoElement) => v.pause());
  await expect(page.getByText("Standby", { exact: true }).first()).toBeVisible();
});

test("metadata interruption reconnects without reusing the session", async ({ page }) => {
  let sid = "";
  let disconnect = () => {};
  await page.routeWebSocket(/\/sessions\/.*\/live$/, (ws) => {
    const remote = ws.connectToServer();
    disconnect = () => { void remote.close(); void ws.close(); };
    remote.onMessage((payload) => {
      const msg = JSON.parse(payload.toString());
      if (msg.type === "prediction") sid = msg.session_id;
      ws.send(payload);
    });
  });
  await page.goto("/monitor");
  await expect.poll(() => sid, { timeout: 15000 }).not.toBe("");
  const trials = process.env.TEST_RECOVERY === "1" ? 10 : 1;
  test.setTimeout(trials * 20000 + 20000);
  for (let n = 0; n < trials; n++) {
    const first = sid;
    if (trials > 1) await page.route("**/sources/*/sessions", (route) => route.abort());
    disconnect();
    if (trials > 1) {
      await page.waitForTimeout(5000);
      await page.unroute("**/sources/*/sessions");
    }
    const restored = Date.now();
    await expect.poll(() => sid, { timeout: 10000 }).not.toBe(first);
    console.log("Metadata recovery ms", Date.now() - restored);
  }
  await page.locator("video").evaluate((v: HTMLVideoElement) => v.pause());
  await expect(page.getByText("Standby", { exact: true }).first()).toBeVisible();
});
