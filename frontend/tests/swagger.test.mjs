import assert from "node:assert/strict";
import { test } from "node:test";
import { chromium } from "playwright-core";

const origin = process.env.AKMVV_TEST_ORIGIN ?? "http://127.0.0.1:8080";

test("Swagger loads its local schema and executes a same-origin API operation", async () => {
  const browser = await chromium.launch({ channel: process.env.AKMVV_BROWSER_CHANNEL ?? "msedge" });
  try {
    const page = await browser.newPage();
    const external = [];
    await page.route("**/*", async (route) => {
      if (new URL(route.request().url()).origin !== origin) {
        external.push(route.request().url());
        await route.abort();
      } else {
        await route.continue();
      }
    });

    const schemaResponse = page.waitForResponse(`${origin}/api/v1/openapi.json`);
    assert.equal((await page.goto(`${origin}/api/v1/docs`))?.status(), 200);
    const schema = await (await schemaResponse).json();
    assert.ok(schema.paths["/api/v1/drafts/{draft_id}/confirm"].post);
    const operation = page.locator(".opblock-get").filter({
      has: page.getByText("/api/v1/products", { exact: true }),
    });
    await operation.locator(".opblock-summary-control").click();
    await operation.getByRole("button", { name: "Try it out" }).click();
    const productResponse = page.waitForResponse((response) =>
      response.request().method() === "GET" && new URL(response.url()).pathname === "/api/v1/products"
    );
    await operation.getByRole("button", { name: "Execute" }).click();
    const response = await productResponse;
    assert.equal(response.status(), 200);
    assert.ok(Array.isArray((await response.json()).items));
    assert.equal((await page.goto(`${origin}/api/v1/redoc`))?.status(), 200);
    await page.getByRole("heading", { name: /AKMVV API/ }).waitFor();
    assert.equal((await page.request.get(`${origin}/api/v1/docs/oauth2-redirect`)).status(), 200);
    assert.deepEqual(external, []);
  } finally {
    await browser.close();
  }
});
