import assert from "node:assert/strict";
import { createServer } from "node:http";
import { after, before, test } from "node:test";
import { chromium } from "playwright-core";

const origin = process.env.AKMVV_TEST_ORIGIN ?? "http://127.0.0.1:8087";
const writes = process.env.AKMVV_PWA_WRITES === "1" && origin === "http://127.0.0.1:8087";
const offline = /Offline or shop unavailable/;
let browser;

before(async () => {
  browser = await chromium.launch({ channel: process.env.AKMVV_BROWSER_CHANNEL ?? "msedge",
    args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"] });
});
after(async () => browser?.close());

async function controlled(page, address = origin) {
  page.setDefaultTimeout(12000);
  await page.goto(address);
  await page.waitForFunction(() => Boolean(navigator.serviceWorker.controller));
}

async function cacheUrls(page) {
  return page.evaluate(async () => {
    const names = await caches.keys();
    return (await Promise.all(names.map(async (name) => (await (await caches.open(name)).keys())
      .map((request) => new URL(request.url).pathname)))).flat().sort();
  });
}

test("production manifest, PNG icons, install guidance and supported installation states", async () => {
  const context = await browser.newContext();
  const page = await context.newPage();
  try {
    await controlled(page, origin + "/settings");
    const manifestReply = await page.request.get(origin + "/manifest.webmanifest");
    assert.match(manifestReply.headers()["content-type"], /^application\/manifest\+json/);
    const manifest = await manifestReply.json();
    assert.deepEqual([manifest.name, manifest.short_name, manifest.id, manifest.start_url,
      manifest.scope, manifest.display, manifest.theme_color, manifest.background_color],
    ["AKMVV", "AKMVV", "/", "/", "/", "standalone", "#984b58", "#fff9f5"]);
    assert.deepEqual(manifest.icons.map(({ purpose, sizes }) => [purpose, sizes]),
      [["any", "192x192"], ["any", "512x512"], ["maskable", "512x512"]]);
    for (const icon of manifest.icons) {
      const response = await page.request.get(origin + icon.src);
      assert.match(response.headers()["content-type"], /^image\/png/);
      const bytes = await response.body();
      assert.equal(bytes.toString("ascii", 1, 4), "PNG");
      assert.equal(`${bytes.readUInt32BE(16)}x${bytes.readUInt32BE(20)}`, icon.sizes);
    }
    assert.match((await page.request.get(origin + "/sw.js")).headers()["cache-control"], /no-cache/);
    assert.equal((await page.request.get(origin + "/assets/not-in-build.js")).status(), 404);
    await page.getByText(/In Android Chrome, open the browser menu/).waitFor();
    await page.evaluate(() => {
      const event = new Event("beforeinstallprompt", { cancelable: true });
      event.prompt = async () => { window.dispatchEvent(new Event("appinstalled")); return { outcome: "accepted" }; };
      window.dispatchEvent(event);
    });
    await page.getByRole("button", { name: "Install app", exact: true }).click();
    await page.getByText("AKMVV is installed.", { exact: true }).waitFor();

    const standalone = await context.newPage();
    await standalone.addInitScript(() => {
      const match = window.matchMedia.bind(window);
      window.matchMedia = (query) => query === "(display-mode: standalone)"
        ? Object.assign(new EventTarget(), { matches: true }) : match(query);
    });
    await standalone.goto(origin + "/settings");
    await standalone.getByText("AKMVV is installed.", { exact: true }).waitFor();
  } finally { await context.close(); }
});

test("offline launch hides financial data, bypasses API/cache, and re-reads on reconnection", async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const ctx = page.context();
  try {
    await controlled(page);
    await page.getByTestId("dashboard-sales").waitFor();
    const dashboard = await page.request.get(origin + "/api/v1/dashboard");
    assert.match(dashboard.headers()["cache-control"], /no-store/);
    const cached = await cacheUrls(page);
    for (const path of ["/index.html", "/manifest.webmanifest", "/icons/akmvv-512.png"]) assert.ok(cached.includes(path));
    assert.ok(cached.some((url) => url.startsWith("/assets/") && url.endsWith(".woff2")));
    assert.ok(cached.every((url) => /^\/(?:index\.html|manifest\.webmanifest|icons\/|assets\/)/.test(url)));

    await ctx.setOffline(true);
    await page.getByRole("status").getByText(offline).waitFor();
    assert.equal(await page.getByTestId("dashboard-sales").isVisible(), false);
    assert.ok(await page.getByRole("button", { name: "Speak to AKMVV", exact: true }).isDisabled());
    await page.reload();
    await page.getByRole("status").getByText(offline).waitFor();
    await page.goto(origin + "/inventory");
    await page.getByRole("status").getByText(offline).waitFor();
    assert.equal(await page.getByText("Rice", { exact: true }).isVisible(), false);
    assert.deepEqual(await page.evaluate(async () => {
      const results = await Promise.allSettled([
        fetch("/api/v1/dashboard"), fetch("/api/v1/voice/transcribe", { method: "POST" }),
        fetch("/api/v1/drafts/00000000-0000-0000-0000-000000000000/confirm", { method: "POST" }),
      ]);
      return results.map(({ status }) => status);
    }), ["rejected", "rejected", "rejected"]);
    const fresh = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/v1/products" && response.ok());
    await ctx.setOffline(false);
    await fresh;
    await page.getByText("Rice", { exact: true }).waitFor();
    assert.equal(await page.getByText(offline).isVisible(), false);
    assert.deepEqual(await cacheUrls(page), cached);
  } finally { await ctx.close(); }
});

test("an unreachable same-origin shop is detected even when the browser is online", async () => {
  const page = await browser.newPage();
  try {
    await controlled(page);
    await page.getByTestId("dashboard-sales").waitFor();
    const probe = "**/api/v1/health/ready";
    await page.route(probe, (route) => route.fulfill({ status: 503, json: { status: "unavailable" } }));
    await page.getByText(offline).waitFor({ timeout: 16000 });
    assert.equal(await page.evaluate(() => navigator.onLine), true);
    assert.equal(await page.getByTestId("dashboard-sales").isVisible(), false);
    await page.unroute(probe);
    await page.getByTestId("dashboard-sales").waitFor({ timeout: 16000 });
  } finally { await page.context().close(); }
});

test("pending confirmation survives offline reload and requires a new explicit click", { skip: !writes }, async () => {
  const page = await browser.newPage({ viewport: { width: 412, height: 915 } });
  const ctx = page.context();
  const total = async () => (await (await page.request.get(origin + "/api/v1/transactions?type=expense")).json()).total;
  try {
    await controlled(page, origin + "/new/expense");
    const baseline = await total();
    await page.getByLabel("Expense category").fill("Transport");
    await page.getByLabel("Amount (₹)").fill("13");
    await page.getByLabel("Description", { exact: true }).fill("Fictional cart service");
    await page.getByRole("button", { name: "Review transaction" }).click();
    await page.getByRole("heading", { name: "Review expense" }).waitFor();
    let confirmations = 0;
    page.on("request", (request) => { if (request.url().endsWith("/confirm")) confirmations++; });
    await ctx.setOffline(true);
    await page.reload();
    await page.getByText(offline).waitFor();
    const confirm = page.getByRole("button", { name: "Confirm and save", exact: true });
    assert.equal(await confirm.isVisible(), false);
    await ctx.setOffline(false);
    await confirm.waitFor();
    assert.equal(await total(), baseline);
    assert.equal(confirmations, 0);
    await confirm.click();
    await page.getByRole("heading", { name: "Transaction saved" }).waitFor();
    assert.equal(confirmations, 1);
    assert.equal(await total(), baseline + 1);
  } finally { await ctx.close(); }
});

for (const width of [360, 390, 412, 1440]) {
  test(`${width}px navigation, touch targets, keyboard, catalog and manual form`, async () => {
    const page = await browser.newPage({ viewport: { width, height: width === 360 ? 640 : 844 },
      isMobile: width < 500, hasTouch: width < 500 });
    page.setDefaultTimeout(12000);
    try {
      await page.goto(origin);
      await page.getByTestId("dashboard-sales").waitFor();
      const fits = async () => assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
      const target = async (locator) => {
        const box = await locator.boundingBox();
        assert.ok(box && box.width >= 48 && box.height >= 48, JSON.stringify(box));
      };
      const nav = page.getByRole("navigation", { name: "Main navigation" });
      for (const label of ["Home", "Inventory", "Khata", "History", "More"]) await target(nav.getByRole("link", { name: label, exact: true }));
      const mic = page.getByRole("button", { name: "Speak to AKMVV", exact: true });
      await target(mic);
      await mic.focus();
      await page.keyboard.press("Enter");
      const voice = page.getByRole("dialog", { name: "Voice assistant" });
      await voice.getByText(/Voice entry is unavailable/).waitFor();
      await target(voice.getByRole("button", { name: "Close dialog" }));
      await fits();
      await page.keyboard.press("Escape");
      assert.equal(await mic.evaluate((node) => node === document.activeElement), true);
      for (const [label, content] of [["Inventory", "Rice"], ["Khata", "Ramesh"]]) {
        await nav.getByRole("link", { name: label, exact: true }).click();
        await page.getByText(content, { exact: true }).waitFor();
        await fits();
      }
      await page.goto(origin + "/new/sale");
      const quantity = page.getByLabel("Quantity 1", { exact: true });
      await page.getByLabel("Product 1", { exact: true }).selectOption({ label: "Rice (kg)" });
      await target(quantity);
      await quantity.fill("2");
      const review = page.getByRole("button", { name: "Review transaction" });
      await target(review);
      await fits();
      if (width < 500) assert.equal(await page.locator(".mobile-nav").evaluate((node) => getComputedStyle(node).position), "fixed");
      await page.route("**/api/v1/drafts", async (route) => {
        assert.equal(route.request().method(), "POST");
        await route.fulfill({ status: 201, json: {
          draft_id: "2b2b4985-1891-4f00-ae93-284d18d7858c", version: 1, status: "pending",
          payload: route.request().postDataJSON(), calculated_total: "120.00",
          missing_fields: [], warnings: [], can_confirm: true, correction_counts: {},
        } });
      });
      await review.click();
      await page.getByRole("heading", { name: "Review sale", exact: true }).waitFor();
      await target(page.getByRole("button", { name: "Confirm and save", exact: true }));
      await fits();
    } finally { await page.context().close(); }
  });
}

test("new shell waits for every existing client without interrupting an active microphone", async () => {
  let changed = false;
  const proxy = createServer(async (request, response) => {
    if (request.method !== "GET") { response.writeHead(405).end(); return; }
    try {
      const upstream = await fetch(new URL(request.url, origin));
      const body = Buffer.from(await upstream.arrayBuffer());
      response.writeHead(upstream.status, { "Content-Type": upstream.headers.get("content-type") ?? "text/plain", "Cache-Control": "no-store" });
      if (request.url === "/sw.js" && changed) {
        response.end(body.toString().replace(/(const cacheName = prefix \+ ")[a-f0-9]+/, "$1phase5-update-test"));
      } else response.end(body);
    } catch { response.writeHead(502).end(); }
  });
  await new Promise((resolve) => proxy.listen(0, "127.0.0.1", resolve));
  const address = `http://127.0.0.1:${proxy.address().port}`;
  const ctx = await browser.newContext({ permissions: ["microphone"] });
  try {
    await ctx.route("**/api/v1/voice/config", async (route) => {
      const upstream = await route.fetch();
      await route.fulfill({ json: { ...await upstream.json(), available: true } });
    });
    const page = await ctx.newPage();
    await controlled(page, address + "/settings");
    const oldCache = await page.evaluate(() => caches.keys());
    const recording = await ctx.newPage();
    await controlled(recording, address + "/settings");
    await recording.getByRole("button", { name: "Speak to AKMVV", exact: true }).click();
    const dialog = recording.getByRole("dialog", { name: "Voice assistant" });
    await dialog.getByRole("button", { name: "Start recording" }).click();
    await dialog.getByText("Listening…", { exact: true }).waitFor();
    changed = true;
    await page.evaluate(async () => (await navigator.serviceWorker.ready).update());
    await page.getByText("An AKMVV update is ready.").waitFor();
    assert.equal(await dialog.getByText("Listening…", { exact: true }).isVisible(), true);
    await page.close();
    assert.ok(await recording.evaluate(async () => Boolean((await navigator.serviceWorker.ready).waiting)));
    await dialog.getByRole("button", { name: "Cancel recording" }).click();
    await recording.close();
    const reopened = await ctx.newPage();
    await controlled(reopened, address);
    await reopened.waitForFunction(async () => (await caches.keys()).join() === "akmvv-static-phase5-update-test");
    assert.notDeepEqual(await reopened.evaluate(() => caches.keys()), oldCache);
  } finally {
    await ctx.close();
    await new Promise((resolve) => proxy.close(resolve));
  }
});

async function updateProxy() {
  let version = "";
  const proxy = createServer(async (request, response) => {
    try {
      const upstream = await fetch(new URL(request.url, origin));
      const body = Buffer.from(await upstream.arrayBuffer());
      response.writeHead(upstream.status, { "Content-Type": upstream.headers.get("content-type") ?? "text/plain", "Cache-Control": "no-store" });
      if (request.url === "/sw.js" && version) {
        response.end(body.toString().replace(/(const cacheName = prefix \+ ")[a-f0-9]+/, `$1${version}`));
      } else if (request.url === "/index.html" && version) {
        response.end(body.toString().replace("</head>", `<meta name="test-build" content="${version}"></head>`));
      } else response.end(body);
    } catch { response.writeHead(502).end(); }
  });
  await new Promise((resolve) => proxy.listen(0, "127.0.0.1", resolve));
  return {
    address: `http://127.0.0.1:${proxy.address().port}`,
    async update(page, value) {
      version = value;
      await page.evaluate(async () => (await navigator.serviceWorker.ready).update());
      await page.getByText("An AKMVV update is ready.").first().waitFor();
    },
    close: () => new Promise((resolve) => proxy.close(resolve)),
  };
}

test("waiting update can be deferred and activated explicitly with a single reload and cache cleanup", async () => {
  const proxy = await updateProxy();
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  try {
    await page.addInitScript(() => {
      sessionStorage.setItem("test-loads", String(Number(sessionStorage.getItem("test-loads")) + 1));
    });
    await controlled(page, proxy.address);
    const update = page.getByRole("button", { name: "Update and reload" });
    assert.equal(await update.count(), 0);
    await proxy.update(page, "phase7-explicit");
    await page.getByRole("button", { name: "Later", exact: true }).click();
    await update.waitFor({ state: "hidden" });
    await page.getByRole("link", { name: "More", exact: true }).click();
    assert.equal(await update.count(), 0);
    await page.getByRole("link", { name: /^Settings/ }).click();
    await update.waitFor();
    assert.equal(await page.evaluate(() => sessionStorage.getItem("test-loads")), "1");
    await Promise.all([page.waitForEvent("load"), update.click()]);
    await page.getByRole("heading", { name: "Settings", exact: true }).waitFor();
    assert.equal(await page.locator('meta[name="test-build"]').getAttribute("content"), "phase7-explicit");
    assert.equal(await page.evaluate(() => sessionStorage.getItem("test-loads")), "2");
    assert.equal(await update.count(), 0);
    await page.waitForFunction(async () => (await caches.keys()).join() === "akmvv-static-phase7-explicit");
    await page.evaluate(async () => (await navigator.serviceWorker.ready).update());
    assert.equal(await page.evaluate(() => sessionStorage.getItem("test-loads")), "2");
  } finally {
    await page.context().close();
    await proxy.close();
  }
});

test("update preserves unsaved form entry, review, in-flight confirmation and uncertain recovery", async () => {
  const proxy = await updateProxy();
  const page = await browser.newPage();
  let finishSave;
  const saveGate = new Promise((resolve) => { finishSave = resolve; });
  try {
    await page.route("**/api/v1/drafts", (route) => route.fulfill({ status: 201, json: {
      draft_id: "2b2b4985-1891-4f00-ae93-284d18d7858c", version: 1, status: "pending",
      payload: route.request().postDataJSON(), calculated_total: "13.00",
      missing_fields: [], warnings: [], can_confirm: true, correction_counts: {},
    } }));
    let confirmations = 0;
    await page.route("**/api/v1/drafts/*/confirm", async (route) => {
      confirmations++;
      await saveGate;
      await route.abort("failed");
    });
    await controlled(page, proxy.address + "/new/expense");
    const update = page.getByRole("button", { name: "Update and reload" });
    await page.getByLabel("Expense category").fill("Transport");
    await page.getByLabel("Amount (₹)").fill("13");
    await page.getByLabel("Description", { exact: true }).fill("Fictional cart service");
    await proxy.update(page, "phase7-form");
    await update.click();
    await page.getByText("Finish or leave this form before updating.").waitFor();
    assert.equal(await page.getByLabel("Amount (₹)").inputValue(), "13");
    await page.getByRole("button", { name: "Review transaction" }).click();
    await page.getByRole("heading", { name: "Review expense" }).waitFor();
    await update.click();
    await page.getByText("Finish or leave this form before updating.").waitFor();
    await page.getByRole("button", { name: "Confirm and save" }).click();
    await page.getByRole("button", { name: "Saving…" }).waitFor();
    await update.click();
    await page.getByText(/request is still in progress/).waitFor();
    finishSave();
    await page.getByRole("button", { name: "Retry same confirmation" }).waitFor();
    await page.getByRole("link", { name: "Home", exact: true }).click();
    await update.click();
    await page.getByText("Recover the pending save before updating.").waitFor();
    assert.equal(confirmations, 1);
    assert.equal(await page.locator('meta[name="test-build"]').count(), 0);
  } finally {
    finishSave();
    await page.context().close();
    await proxy.close();
  }
});

test("recording blocks update in its own dialog and in another tab until closed", async () => {
  const proxy = await updateProxy();
  const ctx = await browser.newContext({ permissions: ["microphone"] });
  try {
    const page = await ctx.newPage();
    const recording = await ctx.newPage();
    await ctx.route("**/api/v1/voice/config", async (route) => {
      const upstream = await route.fetch();
      await route.fulfill({ json: { ...await upstream.json(), available: true } });
    });
    await controlled(page, proxy.address);
    await controlled(recording, proxy.address);
    await recording.getByRole("button", { name: "Speak to AKMVV", exact: true }).click();
    const dialog = recording.getByRole("dialog");
    await dialog.getByRole("button", { name: "Start recording" }).click();
    await dialog.getByText("Listening…", { exact: true }).waitFor();
    await proxy.update(recording, "phase7-tabs");
    await dialog.getByRole("button", { name: "Update and reload" }).click();
    await dialog.getByText(/Finish your recording/).waitFor();
    const update = page.getByRole("button", { name: "Update and reload" });
    await update.click();
    await page.getByText(/Close the other AKMVV tabs/).waitFor();
    assert.equal(await dialog.getByText("Listening…", { exact: true }).isVisible(), true);
    await dialog.getByRole("button", { name: "Cancel recording" }).click();
    await recording.close();
    await ctx.setOffline(true);
    await page.getByText(offline).waitFor();
    await update.click();
    await page.getByText("Reconnect to the shop before updating.").waitFor();
    await ctx.setOffline(false);
    await page.getByTestId("dashboard-sales").waitFor();
    await Promise.all([page.waitForEvent("load"), update.click()]);
    assert.equal(await page.locator('meta[name="test-build"]').getAttribute("content"), "phase7-tabs");
  } finally {
    await ctx.close();
    await proxy.close();
  }
});
