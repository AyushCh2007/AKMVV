import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { chromium } from "playwright-core";

const origin = process.env.AKMVV_TEST_ORIGIN ?? "http://127.0.0.1:8080";
let browser;
before(async () => { browser = await chromium.launch({ channel: process.env.AKMVV_BROWSER_CHANNEL ?? "msedge" }); });
after(async () => browser?.close());

for (const width of [360, 390, 768, 1024, 1440]) {
  test(`shop routes and History filters fit at ${width}px`, async () => {
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    try {
      const fits = async () => assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
      for (const [path, title, ready] of [
        ["/", "Home", "[data-testid=dashboard-sales]"],
        ["/inventory", "Inventory", ".entry-row"],
        ["/inventory/new", "Add product", "form"],
        ["/khata", "Digital Khata", ".entry-row"],
        ["/khata/new", "Add customer", "form"],
        ["/purchases", "Purchases", ".empty, .entry-row"],
        ["/expenses", "Expenses", ".empty, .entry-row"],
        ["/history", "Transaction history", ".entry-row"],
        ["/new/sale", "New sale", "form"],
        ["/new/purchase", "New purchase", "form"],
        ["/new/expense", "New expense", "form"],
        ["/new/credit", "Add credit", "form"],
        ["/new/repayment", "Record repayment", "form"],
        ["/more", "More", ".entry-row"],
        ["/settings", "Settings", ".card"],
        ["/shop", "Shop profile", "form"],
      ]) {
        await page.goto(origin + path);
        await page.getByRole("heading", { name: title, exact: true }).waitFor();
        await page.locator(ready).first().waitFor();
        await fits();
      }
      await page.goto(origin + "/history");
      const filters = page.getByRole("group", { name: "Transaction type" });
      assert.equal(await filters.evaluate((node) => node.scrollWidth), await filters.evaluate((node) => node.clientWidth));
      for (const button of await filters.getByRole("button").all()) {
        const box = await button.boundingBox();
        assert.ok(box && box.x >= 0 && box.x + box.width <= width && box.width >= 48 && box.height >= 48);
      }
      await page.getByText("Date and status filters").click();
      await page.getByLabel("From date").focus();
      assert.equal(await page.getByLabel("From date").evaluate((node) => node.matches(":focus-visible")), true);
      await fits();
      await page.locator("a.entry-row").first().click();
      await page.getByRole("heading", { name: "Transaction details", exact: true }).waitFor();
      await fits();
    } finally {
      await page.context().close();
    }
  });
}

test("dialog and button motion follow the platform preference without delaying dismissal", async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  try {
    await page.goto(origin);
    const mic = page.getByRole("button", { name: "Speak to AKMVV", exact: true });
    const dialog = page.getByRole("dialog", { name: "Voice assistant" });
    for (const [preference, motion] of [["no-preference", true], ["reduce", false]]) {
      await page.emulateMedia({ reducedMotion: preference });
      await mic.click();
      await dialog.waitFor();
      assert.equal(await dialog.evaluate((node) => getComputedStyle(node).animationName), motion ? "reveal" : "none");
      assert.equal(await mic.evaluate((node) => getComputedStyle(node).transitionDuration !== "0s"), motion);
      await page.keyboard.press("Escape");
      await dialog.waitFor({ state: "detached" });
      assert.equal(await mic.evaluate((node) => node === document.activeElement), true);
    }
  } finally {
    await page.context().close();
  }
});
