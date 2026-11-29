// Headed Edge capture for local diagnosis. Audio stays in memory and is sent only to the local stack.
import { execFileSync, spawn } from "node:child_process";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const origin = "http://127.0.0.1:8085";
const project = "akmvv_phase4_mic";
const script = fileURLToPath(new URL("../../scripts/compare_voice.py", import.meta.url));
const benchmarkScript = fileURLToPath(new URL("../../scripts/benchmark_voice.py", import.meta.url));
const captureSmoke = process.argv.includes("--check-benchmark-capture");
const benchmark = process.argv.includes("--benchmark") || captureSmoke;
const fixture = process.env.AKMVV_BROWSER_AUDIO;
if (captureSmoke && !fixture) throw new Error("Set AKMVV_BROWSER_AUDIO for the synthetic capture check.");
if (benchmark && !captureSmoke && fixture) throw new Error("Clear AKMVV_BROWSER_AUDIO before collecting physical microphone samples.");
const fixtureArgs = fixture ? ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
  `--use-file-for-fake-audio-capture=${resolve(fixture)}%noloop`] : [];
const browser = await chromium.launch({ channel: process.env.AKMVV_BROWSER_CHANNEL ?? "msedge", headless: !process.stdin.isTTY && Boolean(fixture),
  args: fixtureArgs });

async function runPython(args, input) {
  const processResult = spawn("python", ["-X", "utf8", ...args], { stdio: ["pipe", "inherit", "inherit"] });
  const completed = new Promise((resolveExit, reject) => {
    processResult.once("error", reject);
    processResult.stdin.once("error", reject);
    processResult.once("close", (code) => code === 0 ? resolveExit() : reject(new Error(`Diagnostic exited with status ${code}`)));
  });
  processResult.stdin.end(input);
  await completed;
}

function nextUpload(page) {
  return page.waitForRequest((request) =>
    request.method() === "POST" && request.url() === `${origin}/api/v1/voice/transcribe`, { timeout: 180_000 });
}

async function recordFixture(dialog, milliseconds) {
  await dialog.getByRole("button", { name: "Start recording" }).click();
  await dialog.getByText("Listening…").waitFor();
  await new Promise((done) => setTimeout(done, milliseconds));
  await dialog.getByRole("button", { name: "Stop recording", exact: true }).click();
}

async function collectBenchmark(page) {
  const cases = JSON.parse(execFileSync("python", ["-X", "utf8", benchmarkScript, "--cases"], { encoding: "utf8" }));
  const samples = [];
  // Capture the Blob at send(), but keep the application and its live ASR service out of the benchmark.
  await page.route("**/api/v1/**", (route) => route.request().method() === "GET" ? route.fallback() :
    route.fulfill({ status: 403, json: { error: { message: "The benchmark does not create or update drafts." } } }));
  await page.route("**/api/v1/voice/config", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), available: true } });
  });
  await page.route("**/api/v1/voice/transcribe", (route) =>
    route.fulfill({ json: { text: "Recording captured.", language: "auto" } }));
  for (const [id, spec] of Object.entries(cases)) {
    await page.goto(origin);
    await page.evaluate((disabled) => { window.voiceBenchmarkDisableProcessing = disabled; }, !spec.processing);
    await page.getByRole("button", { name: "Speak to AKMVV", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Voice assistant" });
    await dialog.getByLabel("Recognition language").selectOption(spec.modes[0]);
    await dialog.evaluate((element, instruction) => {
      const prompt = document.createElement("p");
      prompt.textContent = instruction;
      element.querySelector(".modal-heading").after(prompt);
    }, `Benchmark ${samples.length + 1}/${Object.keys(cases).length} · ${id}. Record this once: ${spec.prompt}`);
    console.error(`Record and stop ${id} (browser processing ${spec.processing ? "on" : "off"}). Read the command shown in Edge.`);
    const submitted = nextUpload(page);
    if (captureSmoke) await recordFixture(dialog, 2500);
    const request = await submitted;
    const audio = await page.evaluate(() => window.voiceDiagnosticUpload);
    const track = await page.evaluate(() => window.voiceDiagnostic);
    if (!audio?.data) throw new Error(`Could not capture ${id}.`);
    await request.response();
    samples.push({ case: id, mime: audio.mime.split(";")[0], data: audio.data, track });
  }
  return samples;
}

try {
  const page = await browser.newPage();
  if (!benchmark && process.argv.includes("--raw")) {
    await page.addInitScript(() => localStorage.setItem("akmvv:voice-preferences", JSON.stringify({ processing: "raw" })));
  }
  await page.addInitScript(() => {
    if (!navigator.mediaDevices?.getUserMedia) return;
    const request = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (...args) => {
      if (window.voiceBenchmarkDisableProcessing) {
        args[0] = { ...args[0], audio: {
          ...args[0].audio, noiseSuppression: false, echoCancellation: false, autoGainControl: false,
        } };
      }
      const stream = await request(...args);
      const { sampleRate, channelCount, noiseSuppression, echoCancellation, autoGainControl } = stream.getAudioTracks()[0]?.getSettings() ?? {};
      window.voiceDiagnostic = { sampleRate, channelCount, noiseSuppression, echoCancellation, autoGainControl };
      return stream;
    };
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (body) {
      // Capture the same Blob reference before serialization. CDP omits file parts of multipart uploads.
      const audio = body instanceof FormData ? body.get("file") : null;
      if (audio instanceof Blob && typeof body.get("language") === "string") {
        window.voiceDiagnosticUpload = new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve({ mime: audio.type, language: body.get("language"), data: reader.result.split(",")[1] });
          reader.onerror = () => reject(reader.error);
          reader.readAsDataURL(audio);
        });
      }
      return send.call(this, body);
    };
  });
  if (benchmark) {
    const samples = await collectBenchmark(page);
    await browser.close();
    if (captureSmoke) {
      const metadata = samples.map(({ case: id, mime, track }) => ({ id, mime, track }));
      const raw = metadata.find(({ id }) => id === "english_raw").track;
      if (raw.noiseSuppression !== false || raw.echoCancellation !== false || raw.autoGainControl !== false) {
        throw new Error("The synthetic capture check did not disable browser audio processing.");
      }
      console.log(JSON.stringify({ source: "synthetic browser capture check", metadata }));
    } else {
      await runPython([benchmarkScript, "--stdin"], JSON.stringify(samples));
    }
  } else {
    const submitted = nextUpload(page);
    await page.goto(origin);
    if (fixture) {
      await page.getByRole("button", { name: "Speak to AKMVV", exact: true }).click();
      const dialog = page.getByRole("dialog", { name: "Voice assistant" });
      await dialog.getByLabel("Recognition language").selectOption(process.env.AKMVV_DIAG_LANGUAGE ?? "en");
      await recordFixture(dialog, Number(process.env.AKMVV_DIAG_MS ?? 6300));
    } else {
      console.log("In the Edge window, open Speak to AKMVV, choose the language, record one fictional command and stop. Do not create a draft.");
    }
    const request = await submitted;
    const recording = await page.evaluate(() => window.voiceDiagnosticUpload);
    if (!recording?.data) throw new Error("The browser did not capture the upload Blob.");
    const result = await request.response();
    const payload = await result.json();
    console.log(JSON.stringify({ track: await page.evaluate(() => window.voiceDiagnostic),
      mime: recording.mime, mode: recording.language }));
    console.log(JSON.stringify({ path: "AKMVV (browser capture)", status: result.status(),
      text: payload.text?.slice(0, 250), error: payload.error?.code, message: payload.error?.message }));
    const command = [script, "-", "--mime", recording.mime.split(";")[0],
      "--language", recording.language, "--project", project, "--port", "8085", "--direct-only"];
    if (process.argv.includes("--experiment")) command.push("--experiment");
    await runPython(command, Buffer.from(recording.data, "base64"));
  }
} finally {
  await browser.close();
}
