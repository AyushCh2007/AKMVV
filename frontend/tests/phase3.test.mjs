import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { after, before, test } from "node:test";
import { chromium } from "playwright-core";

const origin = process.env.AKMVV_TEST_ORIGIN ?? "http://127.0.0.1:8082";
const target = new URL(origin);
const allowWrites = process.env.AKMVV_PHASE3_WRITES === "1" && target.hostname === "127.0.0.1" && target.port === "8082";
const evidence = resolve("test-results", "phase3");
let browser;

before(async () => {
  await mkdir(evidence, { recursive: true });
  browser = await chromium.launch({ channel: process.env.AKMVV_BROWSER_CHANNEL ?? "msedge" });
});
after(async () => browser?.close());

async function json(page, path) {
  const response = await page.request.get(`${origin}/api/v1${path}`);
  assert.equal(response.status(), 200, await response.text());
  return response.json();
}

async function shot(page, name) {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: resolve(evidence, name), animations: "disabled" });
}

async function value(page, id, expected) {
  const node = page.getByTestId(id);
  await node.filter({ hasText: expected }).waitFor();
  assert.equal(await node.innerText(), expected);
}

async function open(page, path, heading) {
  await page.goto(origin + path);
  await page.getByRole("heading", { name: heading, exact: true }).waitFor();
}

async function review(page, title) {
  await page.getByRole("button", { name: "Review transaction" }).click();
  await page.getByRole("heading", { name: title, exact: true }).waitFor();
}

async function confirm(page) {
  await page.getByRole("button", { name: "Confirm and save" }).click();
  await page.getByRole("heading", { name: "Transaction saved" }).waitFor();
}

async function reverse(page, id, expectedFailure = false) {
  await open(page, `/history/${id}`, "Transaction details");
  await page.getByRole("button", { name: "Reverse transaction", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Reason").fill("Phase 3 verification");
  await dialog.getByRole("button", { name: "Review", exact: true }).click();
  await dialog.getByRole("button", { name: "Confirm reversal" }).click();
  if (expectedFailure) {
    await dialog.getByRole("alert").getByText(/outstanding balance negative/i).waitFor();
    await dialog.getByRole("button", { name: "Close dialog" }).click();
  } else {
    await page.getByText("Transaction reversed. The original record is preserved.").waitFor();
    await page.getByText("Reversed", { exact: true }).waitFor();
  }
}

test("CSV export downloads current filters, reports failure and is unavailable offline", { skip: !allowWrites }, async () => {
  const page = await browser.newPage({ acceptDownloads: true, viewport: { width: 390, height: 844 } });
  try {
    await open(page, "/history", "Transaction history");
    const button = page.getByRole("button", { name: "Export CSV", exact: true });
    await page.getByRole("button", { name: "Expense", exact: true }).click();
    await page.getByLabel("Search transactions").fill("CSV missing fixture");
    await page.getByText("No transactions match these filters.").waitFor();
    await page.route("**/api/v1/reports/transactions.csv?*", async (route) => {
      const url = new URL(route.request().url());
      assert.equal(url.searchParams.get("type"), "expense");
      assert.equal(url.searchParams.get("search"), "CSV missing fixture");
      assert.equal(url.searchParams.has("limit"), false);
      assert.equal(url.searchParams.has("offset"), false);
      await page.getByRole("button", { name: "Exporting CSV…" }).waitFor();
      assert.equal(await page.getByRole("button", { name: "Exporting CSV…" }).isDisabled(), true);
      await route.continue();
    }, { times: 1 });
    const [download] = await Promise.all([page.waitForEvent("download"), button.click()]);
    assert.match(download.suggestedFilename(), /^akmvv-transactions-\d{4}-\d{2}-\d{2}\.csv$/);
    const file = await readFile(await download.path(), "utf8");
    assert.match(file, /^\uFEFFtransaction_id,business_date,recorded_at_ist,/);
    assert.equal(file.trimEnd().split("\r\n").length, 1);
    await page.route("**/api/v1/reports/transactions.csv?*", (route) => route.fulfill({
      status: 422, json: { error: { message: "Narrow the filters to export CSV." } },
    }), { times: 1 });
    await button.click();
    await page.getByRole("alert").getByText("Narrow the filters to export CSV.").waitFor();
    await page.context().setOffline(true);
    await page.getByText(/Offline or shop unavailable/).first().waitFor();
    assert.ok(!await button.isVisible() || await button.isDisabled());
  } finally { await page.close(); }
});

test("low-stock alerts are editable, filterable and hidden offline", { skip: !allowWrites }, async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  try {
    const rice = (await json(page, "/products")).items.find((item) => item.name === "Rice");
    const history = (await json(page, "/transactions")).total;
    const path = `/inventory/${rice.id}`;
    await open(page, `${path}/edit`, "Edit product");
    await page.getByLabel("Low-stock threshold (kg)", { exact: true }).fill(rice.stock_qty);
    await page.getByRole("button", { name: "Save product" }).click();
    await page.getByText("Low stock", { exact: true }).waitFor();
    await open(page, "/", "Home");
    await value(page, "dashboard-low-stock", "1");
    await page.getByRole("link", { name: "View low-stock inventory" }).click();
    assert.equal(await page.getByRole("button", { name: "Low stock only" }).getAttribute("aria-pressed"), "true");
    await page.getByText("Low stock", { exact: true }).waitFor();
    assert.equal(await page.getByText("Sugar", { exact: true }).count(), 0);
    await page.context().setOffline(true);
    await page.getByText(/Offline or shop unavailable/).waitFor();
    assert.equal(await page.getByText("Low stock", { exact: true }).isVisible(), false);
    await page.context().setOffline(false);
    await page.getByText("Low stock", { exact: true }).waitFor();
    await open(page, `${path}/edit`, "Edit product");
    await page.getByLabel("Low-stock threshold (kg)", { exact: true }).fill("");
    await page.getByRole("button", { name: "Save product" }).click();
    await page.getByText("Disabled", { exact: true }).waitFor();
    const result = await json(page, `/products/${rice.id}`);
    assert.deepEqual([result.stock_qty, result.low_stock_threshold, result.low_stock], [rice.stock_qty, null, false]);
    assert.equal((await json(page, "/transactions")).total, history);
  } finally { await page.close(); }
});

test("mobile navigation, keyboard focus, unavailable voice, loading, retry and empty state", async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  page.setDefaultTimeout(10_000);
  try {
    let release;
    const gate = new Promise((done) => { release = done; });
    let failed = false;
    await page.route("**/api/v1/dashboard", async (route) => {
      if (!failed) {
        failed = true;
        await gate;
        await route.fulfill({ status: 503, json: { error: { message: "Dashboard temporarily unavailable." } } });
      } else await route.continue();
    });
    await page.goto(origin, { waitUntil: "domcontentloaded" });
    await page.getByRole("status", { name: "Loading shop data" }).waitFor();
    release();
    await page.getByRole("alert").getByText("Dashboard temporarily unavailable.").waitFor();
    await page.getByRole("button", { name: "Try again" }).click();
    await page.getByRole("heading", { name: "Sales overview" }).waitFor();
    await page.keyboard.press("Tab");
    await page.getByRole("button", { name: "Speak to AKMVV" }).focus();
    await page.keyboard.press("Enter");
    await page.getByRole("dialog", { name: "Voice assistant" }).getByText(/Voice entry is unavailable/).waitFor();
    await page.keyboard.press("Escape");
    assert.equal(await page.getByRole("dialog").count(), 0);
    assert.equal(await page.getByRole("button", { name: "Speak to AKMVV" }).evaluate((node) => node === document.activeElement), true);
    const nav = page.getByRole("navigation", { name: "Main navigation" });
    for (const [link, heading] of [["Inventory", "Inventory"], ["Khata", "Digital Khata"], ["History", "Transaction history"], ["More", "More"]]) {
      await nav.getByRole("link", { name: link, exact: true }).click();
      await page.getByRole("heading", { name: heading, exact: true }).waitFor();
      assert.equal(await nav.getByRole("link", { name: link, exact: true }).getAttribute("aria-current"), "page");
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    }
    await page.getByRole("link", { name: /Settings/ }).click();
    await page.getByRole("heading", { name: "Voice preferences" }).waitFor();
    assert.equal(await page.getByText("Reset unavailable", { exact: true }).count(), 1);
    await page.getByRole("button", { name: "Spoken feedback off" }).waitFor();
    const touch = await nav.getByRole("link", { name: "Inventory", exact: true }).boundingBox();
    assert.ok(touch.width >= 48 && touch.height >= 48);
    await nav.getByRole("link", { name: "Inventory", exact: true }).click();
    await page.getByLabel("Search products").fill("no-such-product-phase-3");
    await page.getByText("No products match your filters.").waitFor();
  } finally { await page.close(); }
});

test("frontend posts the mandatory sale and repayment, replays a lost response, and reconciles reversals", { skip: !allowWrites }, async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  page.setDefaultTimeout(12_000);
  try {
    const [products, customers] = await Promise.all([json(page, "/products"), json(page, "/customers")]);
    const rice = products.items.find((item) => item.name === "Rice");
    const sugar = products.items.find((item) => item.name === "Sugar");
    const tea = products.items.find((item) => item.name === "Assam Tea");
    const ramesh = customers.items.find((item) => item.name === "Ramesh");
    const meera = customers.items.find((item) => item.name === "Meera Joshi");
    assert.deepEqual([rice.stock_qty, sugar.stock_qty, tea.stock_qty, ramesh.balance, meera.balance], ["25.000", "15.000", "12.000", "0.00", "250.00"]);
    const initialLedger = (await json(page, `/customers/${ramesh.id}/ledger`)).total;
    const initialSales = (await json(page, "/transactions?type=sale")).total;
    await open(page, "/", "Home");
    await value(page, "dashboard-dues", "₹250");
    await page.getByRole("link", { name: "Sale", exact: true }).click();
    await page.getByLabel("Product 1", { exact: true }).selectOption({ label: "Rice (kg)" });
    await page.getByLabel("Quantity 1", { exact: true }).fill("2");
    await page.getByRole("button", { name: "Add product" }).click();
    await page.getByLabel("Product 2", { exact: true }).selectOption({ label: "Sugar (kg)" });
    await page.getByLabel("Quantity 2", { exact: true }).fill("1");
    await page.getByLabel("Payment method").selectOption("credit");
    await page.getByLabel("Customer", { exact: true }).selectOption({ label: "Ramesh" });
    await review(page, "Review sale");
    const beforeSale = await Promise.all([json(page, `/products/${rice.id}`), json(page, `/products/${sugar.id}`),
      json(page, `/customers/${ramesh.id}/ledger`), json(page, "/dashboard")]);
    assert.deepEqual([beforeSale[0].stock_qty, beforeSale[1].stock_qty, beforeSale[2].balance, beforeSale[3].sales_revenue],
      ["25.000", "15.000", "0.00", "0.00"]);
    await shot(page, "sale-review-mobile.png");

    const keys = [];
    let saleId;
    let releaseResponse;
    const holdResponse = new Promise((done) => { releaseResponse = done; });
    const confirmation = "**/api/v1/drafts/*/confirm";
    await page.route(confirmation, async (route) => {
      keys.push(route.request().headers()["idempotency-key"]);
      if (keys.length === 1) {
        const response = await route.fetch();
        saleId = (await response.json()).transaction_id;
        await holdResponse;
        await route.abort("failed");
      } else await route.continue();
    });
    await page.getByRole("button", { name: "Confirm and save" }).click();
    const saving = page.getByRole("button", { name: "Saving…" });
    await saving.waitFor();
    assert.equal(await saving.isDisabled(), true);
    releaseResponse();
    await page.getByText(/save outcome is unknown/).waitFor();
    assert.ok(saleId);
    await page.reload();
    await page.getByRole("button", { name: "Retry same confirmation" }).click();
    await page.getByRole("heading", { name: "Transaction saved" }).waitFor();
    assert.equal(keys.length, 2);
    assert.ok(keys[0]);
    assert.equal(keys[0], keys[1]);
    await page.unroute(confirmation);
    assert.equal((await json(page, "/transactions?type=sale")).total, initialSales + 1);
    await open(page, "/", "Home");
    await value(page, "dashboard-sales", "₹180");
    await value(page, "dashboard-dues", "₹430");
    await page.getByText("Sales and profit breakdown", { exact: true }).click();
    await value(page, "dashboard-cogs", "₹124");
    await value(page, "dashboard-gross", "₹56");
    await value(page, "cash-received", "₹0");
    await page.getByText("Sales and profit breakdown", { exact: true }).click();
    await shot(page, "home-mobile.png");
    await page.setViewportSize({ width: 1440, height: 900 });
    await shot(page, "home-desktop.png");
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, "/inventory", "Inventory");
    await page.getByRole("link", { name: /Rice.*23 kg in stock/ }).waitFor();
    await shot(page, "inventory-mobile.png");
    await open(page, `/khata/${ramesh.id}`, "Ramesh");
    await value(page, "customer-balance", "₹180");
    await page.getByRole("link", { name: "Record repayment" }).click();
    await page.getByLabel("Amount (₹)").fill("100");
    await review(page, "Review repayment");
    await confirm(page);
    const repaymentPath = await page.getByRole("link", { name: "View transaction" }).getAttribute("href");
    const repaymentId = repaymentPath.split("/").at(-1);
    await open(page, `/khata/${ramesh.id}`, "Ramesh");
    await value(page, "customer-balance", "₹80");
    await shot(page, "khata-mobile.png");
    await open(page, "/", "Home");
    await value(page, "dashboard-sales", "₹180");
    await value(page, "dashboard-dues", "₹330");
    await page.getByText("Sales and profit breakdown", { exact: true }).click();
    await value(page, "dashboard-gross", "₹56");
    await value(page, "cash-received", "₹100");
    const stocks = await Promise.all([rice.id, sugar.id, tea.id].map((id) => json(page, `/products/${id}`)));
    assert.deepEqual(stocks.map((item) => item.stock_qty), ["23.000", "14.000", "12.000"]);

    await reverse(page, saleId, true);
    assert.equal((await json(page, `/transactions/${saleId}`)).status, "posted");
    assert.equal((await json(page, `/customers/${ramesh.id}/ledger`)).balance, "80.00");
    await reverse(page, repaymentId);
    await reverse(page, saleId);
    await open(page, "/", "Home");
    await value(page, "dashboard-sales", "₹0");
    await value(page, "dashboard-dues", "₹250");
    await page.getByText("Sales and profit breakdown", { exact: true }).click();
    await value(page, "dashboard-cogs", "₹0");
    await value(page, "cash-received", "₹0");
    const [ledger, other, restoredRice, restoredSugar, originalSale, originalPayment] = await Promise.all([
      json(page, `/customers/${ramesh.id}/ledger`), json(page, `/customers/${meera.id}/ledger`),
      json(page, `/products/${rice.id}`), json(page, `/products/${sugar.id}`),
      json(page, `/transactions/${saleId}`), json(page, `/transactions/${repaymentId}`),
    ]);
    assert.equal(ledger.total, initialLedger + 4);
    assert.deepEqual(ledger.items.slice(0, 4).map((item) => item.amount_delta), ["-180.00", "100.00", "-100.00", "180.00"]);
    assert.deepEqual([ledger.balance, other.balance, restoredRice.stock_qty, restoredSugar.stock_qty], ["0.00", "250.00", "25.000", "15.000"]);
    assert.deepEqual([originalSale.status, originalPayment.status, originalSale.cogs], ["reversed", "reversed", "124.00"]);
    await page.setViewportSize({ width: 1440, height: 900 });
    await open(page, `/history/${saleId}`, "Transaction details");
    await page.getByRole("table", { name: "Transaction line items" }).getByRole("rowheader", { name: "Rice" }).waitFor();
    await open(page, "/history", "Transaction history");
    await page.locator(".entry-row .badge").filter({ hasText: /^Reversed$/ }).first().waitFor();
    await shot(page, "history-desktop.png");
  } finally { await page.close(); }
});

test("desktop catalog edits and reviewed stock adjustment persist", { skip: !allowWrites }, async () => {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(10_000);
  const name = `Lentils ${Date.now()}`;
  try {
    await open(page, "/inventory", "Inventory");
    await page.getByRole("link", { name: "Add product", exact: true }).click();
    await page.getByLabel("Product name").fill(name);
    await page.getByLabel("Category").fill("Staples");
    await page.getByLabel("Opening stock").fill("3");
    await page.getByLabel("Cost price (₹)").fill("42");
    await page.getByLabel("Selling price (₹)").fill("55");
    await page.getByRole("button", { name: "Save product" }).click();
    await page.getByRole("heading", { name, exact: true }).waitFor();
    await value(page, "product-stock", "3 kg");
    await page.getByRole("link", { name: "Edit product", exact: true }).click();
    await page.getByLabel("Current stock", { exact: false }).waitFor();
    assert.equal(await page.getByLabel("Current stock", { exact: false }).getAttribute("readonly"), "");
    await page.getByLabel("Selling price (₹)").fill("57");
    await page.getByRole("button", { name: "Save product" }).click();
    await page.getByText("₹57 / kg").waitFor();
    await page.getByRole("button", { name: "Adjust stock", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(/Quantity change/).fill("-1");
    await dialog.getByLabel("Reason", { exact: true }).fill("Recount");
    await dialog.getByRole("button", { name: "Review", exact: true }).click();
    await dialog.getByRole("button", { name: "Confirm adjustment" }).click();
    await value(page, "product-stock", "2 kg");
    await page.getByRole("link", { name: /Recount/ }).waitFor();
    await open(page, "/khata", "Digital Khata");
    await page.getByRole("link", { name: "Add customer" }).click();
    await page.getByLabel("Customer name").fill(name);
    await page.getByRole("button", { name: "Save customer" }).click();
    await page.getByRole("heading", { name, exact: true }).waitFor();
    await page.getByRole("link", { name: "Edit customer" }).click();
    await page.getByLabel("Phone (optional)").fill("012345");
    await page.getByRole("button", { name: "Save customer" }).click();
    await page.getByText("012345").waitFor();
    await open(page, "/shop", "Shop profile");
    const shopName = (await json(page, "/shop")).name;
    await page.getByLabel("Shop name").fill("Ayush Kirana verification");
    await page.getByRole("button", { name: "Save shop profile" }).click();
    await page.getByText("Shop profile saved.").waitFor();
    assert.equal((await json(page, "/shop")).name, "Ayush Kirana verification");
    await page.getByLabel("Shop name").fill(shopName);
    await page.getByRole("button", { name: "Save shop profile" }).click();
    await page.getByText("Shop profile saved.").waitFor();
    assert.equal((await json(page, "/shop")).name, shopName);
  } finally { await page.close(); }
});

test("purchase, expense and standalone credit forms use explicit confirmation and can cancel", { skip: !allowWrites }, async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  page.setDefaultTimeout(10_000);
  try {
    await open(page, "/purchases", "Purchases");
    await page.getByRole("link", { name: "New purchase", exact: true }).click();
    await page.getByLabel("Product 1").selectOption({ label: "Sugar (kg)" });
    await page.getByLabel("Quantity 1").fill("1");
    await page.getByLabel("Supplier (optional)").fill("Test supplier");
    await review(page, "Review purchase");
    await confirm(page);
    await open(page, "/expenses", "Expenses");
    await page.getByRole("link", { name: "New expense" }).click();
    await page.getByLabel("Expense category").fill("Transport");
    await page.getByLabel("Amount (₹)").fill("10");
    await page.getByLabel("Description", { exact: true }).fill("Test cart service");
    await review(page, "Review expense");
    await confirm(page);
    await open(page, "/new/credit", "Add credit");
    await page.getByLabel("Customer", { exact: true }).selectOption({ label: "Ramesh" });
    await page.getByLabel("Amount (₹)").fill("42");
    await review(page, "Review credit");
    await page.getByRole("button", { name: "Cancel draft" }).click();
    await page.getByRole("heading", { name: "Digital Khata" }).waitFor();
    const customers = (await json(page, "/customers")).items;
    const customer = customers.find((item) => item.name === "Ramesh");
    assert.equal(customer.balance, "0.00");
    await open(page, "/new/credit", "Add credit");
    await page.getByLabel("Customer", { exact: true }).selectOption({ label: "Ramesh" });
    await page.getByLabel("Amount (₹)").fill("12");
    await review(page, "Review credit");
    await confirm(page);
    assert.equal((await json(page, `/customers/${customer.id}/ledger`)).balance, "12.00");
  } finally { await page.close(); }
});
