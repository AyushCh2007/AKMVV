import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { chromium } from "playwright-core";

const origin = process.env.AKMVV_TEST_ORIGIN ?? "http://127.0.0.1:8080";
let browser;

before(async () => {
  browser = await chromium.launch({ channel: process.env.AKMVV_BROWSER_CHANNEL ?? "msedge" });
});

after(async () => {
  await browser?.close();
});

for (const [width, height, columns] of [[360, 844, 2], [1440, 900, 3]]) {
  test(`Home renders at ${width}px without horizontal overflow`, async () => {
    const page = await browser.newPage({ viewport: { width, height } });
    try {
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      const response = await page.goto(origin);
      assert.equal(response?.status(), 200);
      await page.getByRole("heading", { name: "Home", exact: true }).waitFor();
      await page.getByRole("heading", { name: "Sales overview" }).waitFor();
      await page.getByRole("heading", { name: "Recent transactions" }).waitFor();
      await page.getByTestId("dashboard-sales").waitFor();
      assert.match(await page.getByTestId("dashboard-sales").innerText(), /^₹/);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
      const metrics = page.locator('dl[aria-label="Shop metrics"]');
      assert.equal(
        await metrics.evaluate((node) => getComputedStyle(node).gridTemplateColumns.split(" ").length),
        columns,
      );
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  });
}
