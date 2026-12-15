import { expect, test } from "@playwright/test";

test.describe("FrameFlux E2E Verification", () => {
  test("overview renders live backend readiness and metrics without console errors", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));

    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Platform Overview" })).toBeVisible();
    await expect(page.getByText("Engine ready")).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText("Persisted Events")).toBeVisible();

    await page.screenshot({ path: "docs/screenshots/overview.png", fullPage: true });
    expect(errors).toEqual([]);
  });

  test("live monitor plays demo video, runs real inference, and renders active tracks", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));

    await page.goto("/monitor");
    await expect(page.getByRole("heading", { name: "Live Monitor" })).toBeVisible();

    // Ensure playback starts and real inference frames return detections
    const video = page.locator("video");
    await expect(video).toBeVisible();

    // Wait for Active Objects count or Inference FPS to update from real backend inference
    await page.waitForFunction(
      () => {
        const text = document.body.innerText;
        return !text.includes("No active tracks") && /\d+\s*ms/.test(text);
      },
      null,
      { timeout: 20_000 },
    );

    await page.screenshot({ path: "docs/screenshots/monitor.png", fullPage: true });
    await video.evaluate((element: HTMLVideoElement) => element.pause());
    await expect.poll(async () => (await (await page.request.get("/api/v1/metrics")).json()).active_sessions).toBe(0);
    expect(errors).toEqual([]);
  });

  test("all secondary routes render cleanly and mobile layout has no horizontal overflow", async ({ page }) => {
    for (const route of ["/streams", "/events", "/search", "/assistant", "/pipelines", "/settings"]) {
      await page.goto(route);
      await expect(page.locator("main")).toBeVisible();
    }

    // Mobile viewport check (390x844)
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/monitor");
    await expect(page.getByRole("heading", { name: "Live Monitor" })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 2,
    );
    expect(overflow).toBe(false);
    await expect(page.getByText(/Session .*File decoder/)).toBeVisible();
    await page.screenshot({ path: "docs/screenshots/mobile-monitor.png", fullPage: true });
    await page.locator("video").evaluate((element: HTMLVideoElement) => element.pause());
    await expect.poll(async () => (await (await page.request.get("/api/v1/metrics")).json()).active_sessions).toBe(0);
  });
});
