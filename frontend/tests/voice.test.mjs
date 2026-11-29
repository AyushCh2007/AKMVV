import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, rmdir, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { after, before, test } from "node:test";
import { chromium } from "playwright-core";

const origin = process.env.AKMVV_TEST_ORIGIN ?? "http://127.0.0.1:8083";
const target = new URL(origin);
const writes = process.env.AKMVV_VOICE_WRITES === "1" && target.hostname === "127.0.0.1" && target.port === "8083";
const evidence = resolve("test-results", "phase4");
const SALE = "Ramesh ko 2 kilo chawal aur 1 kilo chini diya, total 180 rupaye udhaar mein.";
const REPAYMENT = "Ramesh ne 100 rupaye cash diye.";
const config = {
  available: true, max_seconds: 30, max_bytes: 10485760, max_audio_retries: 2, max_correction_attempts: 2,
  min_seconds: 0.45, quiet_rms: 0.006, speech_rms: 0.015, clipping_ratio: 0.04, noise_ratio: 0.85,
};
let browser;
let fixtureDir;

function audioFixture() {
  const rate = 48_000;
  const samples = rate * 4;
  const wav = Buffer.alloc(44 + 2 * samples);
  wav.write("RIFF");
  wav.writeUInt32LE(wav.length - 8, 4);
  wav.write("WAVEfmt ", 8);
  wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20);
  wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(rate, 24);
  wav.writeUInt32LE(rate * 2, 28);
  wav.writeUInt16LE(2, 32);
  wav.writeUInt16LE(16, 34);
  wav.write("data", 36);
  wav.writeUInt32LE(samples * 2, 40);
  for (let index = 0; index < samples; index++) {
    const time = index / rate;
    const envelope = Math.max(0, Math.sin(time * 21));
    wav.writeInt16LE(Math.round(14000 * envelope * Math.sin(time * 2 * Math.PI * (230 + 40 * time))), 44 + index * 2);
  }
  return wav;
}

before(async () => {
  await mkdir(evidence, { recursive: true });
  fixtureDir = await mkdtemp(join(tmpdir(), "akmvv-browser-"));
  const fixture = process.env.AKMVV_BROWSER_AUDIO ?? join(fixtureDir, "microphone.wav");
  if (!process.env.AKMVV_BROWSER_AUDIO) await writeFile(fixture, audioFixture());
  browser = await chromium.launch({ channel: process.env.AKMVV_BROWSER_CHANNEL ?? "msedge",
    args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-audio-capture=${fixture}`] });
});
after(async () => {
  await browser?.close();
  if (fixtureDir) await rm(join(fixtureDir, "microphone.wav"), { force: true });
  if (fixtureDir) await rmdir(fixtureDir);
});

async function setup(viewport, responses) {
  const page = await browser.newPage({ viewport, permissions: ["microphone"] });
  page.setDefaultTimeout(12_000);
  await page.route("**/api/v1/voice/config", (route) => route.fulfill({ json: config }));
  await page.route("**/api/v1/voice/transcribe", async (route) => {
    const next = responses.shift();
    assert.ok(next, "unexpected duplicate recording upload");
    assert.match(route.request().headers()["content-type"], /^multipart\/form-data;/);
    await route.fulfill(typeof next === "string" ? { json: { text: next, language: "auto" } } : next);
  });
  return page;
}

async function json(page, path) {
  const response = await page.request.get(`${origin}/api/v1${path}`);
  assert.equal(response.status(), 200, await response.text());
  return response.json();
}

async function openVoice(page, desktop = false) {
  await page.getByRole("button", { name: desktop ? "Open voice assistant" : "Speak to AKMVV", exact: true }).click();
  return page.getByRole("dialog", { name: "Voice assistant" });
}

async function record(dialog, correction = false, milliseconds = 1400) {
  await dialog.getByRole("button", { name: correction ? "Record correction" : "Start recording", exact: true }).click();
  await dialog.getByText("Listening…", { exact: true }).waitFor();
  await dialog.getByRole("meter", { name: "Microphone level" }).waitFor();
  await new Promise((done) => setTimeout(done, milliseconds));
  await dialog.getByRole("button", { name: "Stop recording", exact: true }).click();
}

test("mobile browser recording, draft-only parsing, posting and lost-response recovery with mocked recognition",
  { skip: !writes }, async () => {
    const page = await setup({ width: 390, height: 844 }, [SALE, REPAYMENT]);
    try {
      const [products, customers, baseline] = await Promise.all([json(page, "/products"), json(page, "/customers"), json(page, "/transactions")]);
      const find = (items, name) => items.find((item) => item.name === name);
      const rice = find(products.items, "Rice");
      const sugar = find(products.items, "Sugar");
      const tea = find(products.items, "Assam Tea");
      const ramesh = find(customers.items, "Ramesh");
      const meera = find(customers.items, "Meera Joshi");
      assert.deepEqual([rice.stock_qty, sugar.stock_qty, tea.stock_qty, ramesh.balance, meera.balance],
        ["25.000", "15.000", "12.000", "0.00", "250.00"]);
      await page.goto(origin);
      let dialog = await openVoice(page);
      await record(dialog);
      await dialog.getByLabel("Review transcript").waitFor();
      assert.equal(await dialog.getByLabel("Review transcript").inputValue(), SALE);
      await dialog.getByRole("button", { name: "Create draft" }).click();
      await dialog.getByRole("button", { name: "Review transaction" }).click();
      await page.getByRole("heading", { name: "Review sale" }).waitFor();
      assert.equal(await page.getByText("Catalog price", { exact: true }).count(), 2);
      assert.equal((await json(page, "/transactions")).total, baseline.total);
      assert.equal((await json(page, `/products/${rice.id}`)).stock_qty, "25.000");
      assert.equal((await json(page, `/customers/${ramesh.id}`)).balance, "0.00");
      await page.screenshot({ path: join(evidence, "mobile-voice-review.png") });
      let key;
      await page.route("**/api/v1/drafts/*/confirm", async (route) => {
        const current = route.request().headers()["idempotency-key"];
        if (!key) {
          key = current;
          const response = await route.fetch();
          assert.equal(response.status(), 200);
          await route.abort("failed");
        } else {
          assert.equal(current, key);
          await route.continue();
        }
      });
      await page.getByRole("button", { name: "Confirm and save" }).click();
      await page.getByRole("button", { name: "Retry same confirmation" }).waitFor();
      await page.reload();
      await page.getByRole("button", { name: "Retry same confirmation" }).click();
      await page.getByRole("heading", { name: "Transaction saved" }).waitFor();
      await page.unroute("**/api/v1/drafts/*/confirm");
      let result = await json(page, "/dashboard");
      assert.deepEqual([result.outstanding_dues, result.sales_revenue, result.credit_sales, result.cash_received, result.cogs, result.gross_profit],
        ["430.00", "180.00", "180.00", "0.00", "124.00", "56.00"]);
      await page.getByRole("button", { name: "Done" }).click();
      dialog = await openVoice(page);
      await record(dialog);
      await dialog.getByRole("button", { name: "Create draft" }).click();
      await dialog.getByRole("button", { name: "Review transaction" }).click();
      await page.getByRole("heading", { name: "Review repayment" }).waitFor();
      assert.equal((await json(page, "/transactions")).total, baseline.total + 1);
      await page.getByRole("button", { name: "Confirm and save" }).click();
      await page.getByRole("heading", { name: "Transaction saved" }).waitFor();
      result = await json(page, "/dashboard");
      assert.deepEqual([result.outstanding_dues, result.cash_received, result.repayments, result.sales_revenue],
        ["330.00", "100.00", "100.00", "180.00"]);
      const ledger = await json(page, `/customers/${ramesh.id}/ledger`);
      assert.deepEqual([ledger.balance, ledger.total], ["80.00", 2]);
      assert.equal((await json(page, `/customers/${meera.id}`)).balance, "250.00");
      const remaining = await json(page, "/products");
      assert.deepEqual([find(remaining.items, "Rice").stock_qty, find(remaining.items, "Sugar").stock_qty,
        find(remaining.items, "Assam Tea").stock_qty], ["23.000", "14.000", "12.000"]);
      assert.equal((await json(page, "/transactions")).total, baseline.total + 2);
    } finally { await page.close(); }
  });

test("desktop records a field correction, preserves the draft on an audio failure, and cancels from manual fallback",
  { skip: !writes }, async () => {
    const page = await setup({ width: 1440, height: 900 }, [
      "Ramesh ko 2 kilo chawal 120 rupaye udhaar diya.", "3 kilo",
      { status: 422, json: { error: { code: "poor_audio", message: "I couldn't hear you clearly. Please try again." } } },
      "yes or no", "maybe",
    ]);
    try {
      const baseline = (await json(page, "/transactions")).total;
      await page.goto(origin);
      const dialog = await openVoice(page, true);
      await record(dialog);
      await dialog.getByRole("button", { name: "Create draft" }).click();
      await dialog.getByLabel("Field to correct by voice").selectOption("items.0.quantity");
      await record(dialog, true);
      await dialog.getByRole("button", { name: "Apply correction" }).click();
      await dialog.getByText(/submitted total differs/).waitFor();
      await dialog.getByLabel("Field to correct by voice").selectOption("amount");
      await record(dialog, true);
      await dialog.getByText(/couldn't hear you clearly/).waitFor();
      await dialog.getByText(/submitted total differs/).waitFor();
      for (let attempt = 0; attempt < 2; attempt++) {
        await record(dialog, true);
        await dialog.getByRole("button", { name: "Apply correction" }).click();
        await dialog.getByRole("button", { name: "Apply correction" }).waitFor({ state: "hidden" });
      }
      await dialog.getByText("Two spoken attempts have failed for this field. Edit it manually.", { exact: true }).waitFor();
      await page.screenshot({ path: join(evidence, "desktop-voice-fallback.png") });
      await dialog.getByRole("button", { name: "Edit manually" }).click();
      assert.equal(await page.getByLabel("Quantity 1", { exact: true }).inputValue(), "3.000");
      assert.equal(await page.getByLabel("Stated total (₹)", { exact: true }).inputValue(), "120.00");
      await page.getByLabel("Stated total (₹)", { exact: true }).fill("180");
      await page.getByRole("button", { name: "Review transaction" }).click();
      await page.getByRole("heading", { name: "Review sale" }).waitFor();
      assert.equal(await page.getByRole("button", { name: "Confirm and save" }).isEnabled(), true);
      await page.getByRole("button", { name: "Cancel draft" }).click();
      await page.getByRole("heading", { name: "Home", exact: true }).waitFor();
      assert.equal((await json(page, "/transactions")).total, baseline);
    } finally { await page.close(); }
  });

test("microphone permission denial keeps manual entry available", async () => {
  const page = await setup({ width: 390, height: 844 }, []);
  try {
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = async () => { throw new DOMException("Blocked", "NotAllowedError"); };
    });
    await page.goto(origin);
    const dialog = await openVoice(page);
    await dialog.getByRole("button", { name: "Start recording" }).click();
    await dialog.getByRole("alert").getByText(/Microphone permission was denied/).waitFor();
    await dialog.getByRole("button", { name: "Enter manually" }).click();
    await page.getByRole("heading", { name: "New sale" }).waitFor();
  } finally { await page.close(); }
});

test("raw microphone preference persists and disables each browser processing constraint", async () => {
  const page = await setup({ width: 390, height: 844 }, [SALE]);
  try {
    await page.addInitScript(() => {
      const getUserMedia = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = async (constraints) => {
        window.captureRequest = constraints.audio;
        const stream = await getUserMedia(constraints);
        window.captureSettings = stream.getAudioTracks()[0].getSettings();
        return stream;
      };
    });
    await page.goto(origin + "/settings");
    await page.getByLabel("Microphone processing").selectOption("raw");
    await page.reload();
    assert.equal(await page.getByLabel("Microphone processing").inputValue(), "raw");
    const dialog = await openVoice(page);
    await dialog.getByLabel("Recognition language").selectOption("en");
    await record(dialog);
    await dialog.getByLabel("Review transcript").waitFor();
    for (const source of ["captureRequest", "captureSettings"]) {
      const actual = await page.evaluate((key) => window[key], source);
      assert.deepEqual([actual.noiseSuppression, actual.echoCancellation, actual.autoGainControl],
        [false, false, false]);
    }
  } finally { await page.close(); }
});

test("cancel stops recording and poor audio offers exactly two more attempts", async () => {
  const failure = { status: 422, json: { error: { code: "poor_audio", message: "Recording is too quiet." } } };
  const page = await setup({ width: 390, height: 844 }, [failure, failure, failure]);
  try {
    await page.goto(origin);
    const dialog = await openVoice(page);
    await dialog.getByRole("button", { name: "Start recording" }).click();
    await dialog.getByText("Listening…", { exact: true }).waitFor();
    await dialog.getByRole("button", { name: "Cancel recording" }).click();
    for (const expected of ["2 recording retries remaining.", "1 recording retry remaining.",
      "Recording retries are exhausted. Continue with manual entry."]) {
      await record(dialog);
      await dialog.getByText(expected, { exact: true }).waitFor();
    }
    assert.equal(await dialog.getByRole("button", { name: "Start recording" }).count(), 0);
    await dialog.getByRole("button", { name: "Enter manually" }).click();
    await page.getByRole("heading", { name: "New sale" }).waitFor();
  } finally { await page.close(); }
});

test("unusable successful ASR responses cannot create a draft and count toward audio retries", async () => {
  const page = await setup({ width: 390, height: 844 }, ["ॐ".repeat(100), "رامیش کو دو کلو چاول", "ab".repeat(100)]);
  try {
    let parseCalls = 0;
    await page.route("**/api/v1/voice/parse", (route) => {
      parseCalls++;
      return route.fulfill({ status: 422, json: { error: { message: "Expected valid merchant input." } } });
    });
    await page.goto(origin);
    const dialog = await openVoice(page);
    const create = dialog.getByRole("button", { name: "Create draft" });
    for (const expected of ["2 recording retries remaining.", "1 recording retry remaining.",
      "Recording retries are exhausted. Continue with manual entry."]) {
      await record(dialog);
      await dialog.getByRole("alert").getByText(/didn't produce usable text/).waitFor();
      await dialog.getByText(expected, { exact: true }).waitFor();
      assert.equal(await create.isEnabled(), false);
    }
    const transcript = dialog.getByRole("textbox", { name: "Review transcript" });
    await transcript.fill("ॐ".repeat(500));
    assert.equal(await create.isEnabled(), false);
    assert.equal(await transcript.getAttribute("aria-invalid"), "true");
    assert.equal(parseCalls, 0);
    await transcript.fill(SALE);
    assert.equal(await create.isEnabled(), true);
    await create.click();
    await dialog.getByText("Expected valid merchant input.").waitFor();
    assert.equal(parseCalls, 1);
  } finally { await page.close(); }
});

for (const viewport of [{ width: 360, height: 640 }, { width: 390, height: 844 }, { width: 412, height: 915 }, { width: 1440, height: 820 }]) {
  test(`a long unbroken transcript wraps inside the ${viewport.width}px voice dialog`, async () => {
    const longText = "रमेशको180RiceऔरSugar".repeat(70);
    const page = await setup(viewport, [longText]);
    try {
      await page.goto(origin);
      const dialog = await openVoice(page, viewport.width === 1440);
      await record(dialog);
      const transcript = dialog.getByRole("textbox", { name: "Review transcript" });
      await transcript.waitFor();
      assert.equal(await transcript.inputValue(), longText);
      const sizes = await dialog.evaluate((node) => {
        const content = node.querySelector(".voice-content");
        return {
          scrollWidth: node.scrollWidth, clientWidth: node.clientWidth,
          contentScrollWidth: content.scrollWidth, contentClientWidth: content.clientWidth,
          scrollHeight: node.scrollHeight, clientHeight: node.clientHeight,
        };
      });
      assert.equal(sizes.scrollWidth, sizes.clientWidth);
      assert.equal(sizes.contentScrollWidth, sizes.contentClientWidth);
      if (viewport.width === 360) assert.ok(sizes.scrollHeight > sizes.clientHeight, "long text should scroll vertically");
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), viewport.width);
      await dialog.getByRole("button", { name: "Close", exact: true }).click();
    } finally { await page.close(); }
  });
}
