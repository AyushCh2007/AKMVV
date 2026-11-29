import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { test } from "node:test";
import { chromium } from "playwright-core";

const origin = process.env.AKMVV_TEST_ORIGIN ?? "http://127.0.0.1:8084";
const files = [process.env.AKMVV_SALE_WAV, process.env.AKMVV_REPAYMENT_WAV];
const correctTranscript = process.env.AKMVV_VOICE_FIX_RECOGNITION === "1";
const allowed = origin === "http://127.0.0.1:8084" && process.env.AKMVV_VOICE_LIVE_WRITES === "1" && files.every(Boolean);
const commands = [
  "Ramesh ko 2 kilo chawal aur 1 kilo chini diya, total 180 rupaye udhaar mein.",
  "Ramesh ne 100 rupaye cash diye.",
];

function wavDuration(buffer) {
  assert.equal(buffer.toString("ascii", 0, 4), "RIFF");
  assert.equal(buffer.toString("ascii", 8, 12), "WAVE");
  let bytesPerSecond = 0;
  let bytes = 0;
  for (let index = 12; index + 8 < buffer.length;) {
    const kind = buffer.toString("ascii", index, index + 4);
    const size = buffer.readUInt32LE(index + 4);
    if (kind === "fmt ") bytesPerSecond = buffer.readUInt32LE(index + 16);
    if (kind === "data") bytes = size;
    index += 8 + size + size % 2;
  }
  assert.ok(bytes && bytesPerSecond, "Expected a readable PCM WAV file");
  return bytes / bytesPerSecond * 1000;
}

async function read(page, path) {
  const response = await page.request.get(`${origin}/api/v1${path}`);
  assert.equal(response.status(), 200, await response.text());
  return response.json();
}

test("two WAV fixtures through browser recording, configured Whisper, review, and PostgreSQL", { skip: !allowed }, async (context) => {
  let seedCount;
  let rice;
  let sugar;
  let tea;
  let ramesh;
  let meera;
  let model;
  for (let index = 0; index < files.length; index++) {
    const file = resolve(files[index]);
    const duration = wavDuration(await readFile(file));
    assert.ok(duration >= 1000 && duration < 28_000, "Fixture should be between 1 and 28 seconds");
    const browser = await chromium.launch({ channel: process.env.AKMVV_BROWSER_CHANNEL ?? "msedge",
      args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-audio-capture=${file}%noloop`] });
    try {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] });
      page.setDefaultTimeout(12_000);
      if (index === 0) {
        const config = await read(page, "/voice/config");
        assert.equal(config.available, true);
        model = config.model;
        assert.equal(model, process.env.SPEACHES_MODEL ?? "Systran/faster-whisper-medium");
        const products = (await read(page, "/products")).items;
        const customers = (await read(page, "/customers")).items;
        [rice, sugar, tea] = ["Rice", "Sugar", "Assam Tea"].map((name) => products.find((row) => row.name === name));
        [ramesh, meera] = ["Ramesh", "Meera Joshi"].map((name) => customers.find((row) => row.name === name));
        assert.deepEqual([rice.stock_qty, sugar.stock_qty, tea.stock_qty, ramesh.balance, meera.balance],
          ["25.000", "15.000", "12.000", "0.00", "250.00"]);
        const dashboard = await read(page, "/dashboard");
        assert.equal(dashboard.sales_revenue, "0.00");
        seedCount = (await read(page, "/transactions")).total;
      }
      await page.goto(origin);
      await page.getByRole("button", { name: "Speak to AKMVV", exact: true }).click();
      const dialog = page.getByRole("dialog", { name: "Voice assistant" });
      await dialog.getByRole("button", { name: "Start recording" }).click();
      await dialog.getByText("Listening…", { exact: true }).waitFor();
      await new Promise((done) => setTimeout(done, duration + 350));
      const upstream = page.waitForResponse((response) =>
        response.url().endsWith("/api/v1/voice/transcribe") && response.request().method() === "POST", { timeout: 100_000 });
      await dialog.getByRole("button", { name: "Stop recording" }).click();
      const transcription = await upstream;
      assert.equal(transcription.status(), 200, await transcription.text());
      const input = dialog.getByLabel("Review transcript");
      await input.waitFor();
      const heard = await input.inputValue();
      context.diagnostic(`${model} auto ${index === 0 ? "sale" : "repayment"} · ${heard}`);
      if (correctTranscript && heard !== commands[index]) {
        await input.fill(commands[index]);
        context.diagnostic("Applied explicit merchant correction to the real recognition result.");
      }
      await dialog.getByRole("button", { name: "Create draft" }).click();
      await dialog.getByRole("button", { name: "Review transaction" }).click();
      await page.getByRole("heading", { name: index === 0 ? "Review sale" : "Review repayment", exact: true }).waitFor();
      assert.equal((await read(page, "/transactions")).total, seedCount + index);
      assert.equal((await read(page, `/products/${rice.id}`)).stock_qty, index ? "23.000" : "25.000");
      assert.equal((await read(page, `/customers/${ramesh.id}`)).balance, index ? "180.00" : "0.00");
      await page.getByRole("button", { name: "Confirm and save" }).click();
      await page.getByRole("heading", { name: "Transaction saved" }).waitFor();
      const dashboard = await read(page, "/dashboard");
      assert.deepEqual([dashboard.sales_revenue, dashboard.credit_sales, dashboard.cogs, dashboard.gross_profit],
        ["180.00", "180.00", "124.00", "56.00"]);
      assert.deepEqual([dashboard.outstanding_dues, dashboard.cash_received, dashboard.repayments],
        index ? ["330.00", "100.00", "100.00"] : ["430.00", "0.00", "0.00"]);
      const products = (await read(page, "/products")).items;
      assert.deepEqual([rice, sugar, tea].map(({ id }) => products.find((item) => item.id === id).stock_qty),
        ["23.000", "14.000", "12.000"]);
      const ledger = await read(page, `/customers/${ramesh.id}/ledger`);
      assert.equal(ledger.balance, index ? "80.00" : "180.00");
      assert.deepEqual(ledger.items.map((row) => row.amount_delta), index ? ["-100.00", "180.00"] : ["180.00"]);
      assert.equal((await read(page, `/customers/${meera.id}`)).balance, "250.00");
      const history = (await read(page, "/transactions")).items.filter((row) => row.customer_id === ramesh.id);
      assert.deepEqual(history.map((row) => row.type), index ? ["repayment", "sale"] : ["sale"]);
    } finally { await browser.close(); }
  }
});
