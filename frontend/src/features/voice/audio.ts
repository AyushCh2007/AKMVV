import { ApiError } from "../../lib/api";
import { offlineMessage, shopConnected } from "../../lib/connectivity";

export type VoiceLanguage = "auto" | "en" | "hi";
export type AudioProcessing = "processed" | "raw";
export type VoiceConfig = {
  available: boolean;
  model?: string | null;
  max_seconds: number;
  max_bytes: number;
  max_audio_retries: number;
  max_correction_attempts: number;
  min_seconds: number;
  quiet_rms: number;
  speech_rms: number;
  clipping_ratio: number;
  noise_ratio: number;
};

const formats = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];

export const poorAudio = new Set(["empty_audio", "poor_audio", "audio_too_long", "invalid_audio", "audio_interrupted"]);

export function microphoneProblem() {
  if (!window.isSecureContext) return "Microphone access needs localhost or an HTTPS connection.";
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder || !window.AudioContext ||
      !formats.some((format) => MediaRecorder.isTypeSupported(format))) {
    return "This browser does not support recording in a usable audio format.";
  }
  return "";
}

type Recorder = { stop(): void; cancel(): void };

export async function recordAudio(
  config: VoiceConfig,
  processing: AudioProcessing,
  signal: AbortSignal,
  onLevel: (seconds: number, level: number) => void,
  onDone: (recording: Blob) => void,
  onError: (error: ApiError) => void,
): Promise<Recorder | undefined> {
  const unsupported = microphoneProblem();
  if (unsupported) throw new ApiError(unsupported, 0, "microphone_unavailable");
  stopFeedback();
  let stream: MediaStream;
  try {
    const enabled = processing === "processed";
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, noiseSuppression: enabled, echoCancellation: enabled, autoGainControl: enabled },
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "NotAllowedError") {
      throw new ApiError("Microphone permission was denied. Allow access in your browser or enter manually.", 0, "microphone_denied");
    }
    throw new ApiError("The microphone is unavailable. Check the device or enter manually.", 0, "microphone_unavailable");
  }

  let context: AudioContext | undefined;
  let interval: number | undefined;
  let deadline: number | undefined;
  const closeInput = () => {
    window.clearInterval(interval);
    window.clearTimeout(deadline);
    stream.getTracks().forEach((track) => track.stop());
    if (context && context.state !== "closed") void context.close().catch(() => undefined);
  };
  if (signal.aborted) { closeInput(); return undefined; }

  try {
    const audio = new AudioContext();
    context = audio;
    const analyser = audio.createAnalyser();
    analyser.fftSize = 1024;
    audio.createMediaStreamSource(stream).connect(analyser);
    const recorder = new MediaRecorder(stream, { mimeType: formats.find((format) => MediaRecorder.isTypeSupported(format)) });
    const chunks: Blob[] = [];
    const samples = new Float32Array(analyser.fftSize);
    let recordedBytes = 0;
    let heardFrames = 0;
    let frames = 0;
    let sampleCount = 0;
    let clipped = 0;
    let peak = 0;
    let minRms = 1;
    let maxRms = 0;
    let duration = 0;
    let ignore = false;
    let inactive = false;
    const started = performance.now();

    const cleanup = () => { closeInput(); signal.removeEventListener("abort", cancel); };
    const stop = () => {
      if (inactive) return;
      inactive = true;
      duration = (performance.now() - started) / 1000;
      if (recorder.state !== "inactive") recorder.stop();
      cleanup();
    };
    const cancel = () => { ignore = true; stop(); };
    const fail = (error: ApiError) => { if (!ignore) { cancel(); onError(error); } };
    signal.addEventListener("abort", cancel, { once: true });
    stream.getAudioTracks().forEach((track) => track.addEventListener("ended", () => {
      if (!inactive) fail(new ApiError("Recording was interrupted. Reconnect your microphone and try again.", 0, "audio_interrupted"));
    }, { once: true }));
    recorder.addEventListener("error", () => fail(new ApiError("Recording was interrupted. Please try again.", 0, "audio_interrupted")));
    recorder.addEventListener("dataavailable", ({ data }) => {
      if (ignore) return;
      recordedBytes += data.size;
      if (recordedBytes > config.max_bytes) {
        fail(new ApiError("This recording exceeds the upload limit.", 413, "audio_too_large"));
      } else if (data.size) chunks.push(data);
    });
    recorder.addEventListener("stop", () => {
      cleanup();
      if (ignore) return;
      const recording = new Blob(chunks, { type: recorder.mimeType });
      let reason = "";
      if (!recording.size || duration < config.min_seconds) reason = "The recording was too short. Please try again.";
      else if (audio.state !== "suspended" && frames > 4) {
        if (peak < 0.02 || maxRms < config.quiet_rms || heardFrames < 2) reason = "Your recording is too quiet. Speak closer to the microphone.";
        else if (clipped / sampleCount > config.clipping_ratio) reason = "Your recording is too loud. Move a little farther from the microphone.";
        else if (heardFrames / frames > config.noise_ratio && minRms > config.speech_rms && maxRms / minRms < 3) {
          reason = "There may be too much background noise. Please try again somewhere quieter.";
        }
      }
      if (reason) onError(new ApiError(reason, 422, "poor_audio"));
      else onDone(recording);
    }, { once: true });

    void audio.resume().catch(() => undefined);
    recorder.start(250);
    interval = window.setInterval(() => {
      const seconds = (performance.now() - started) / 1000;
      let rms = 0;
      if (audio.state === "running") {
        analyser.getFloatTimeDomainData(samples);
        for (const amplitude of samples) {
          const absolute = Math.abs(amplitude);
          rms += amplitude * amplitude;
          peak = Math.max(peak, absolute);
          if (absolute > 0.98) clipped++;
        }
        rms = Math.sqrt(rms / samples.length);
        sampleCount += samples.length;
        frames++;
        if (rms >= config.speech_rms) heardFrames++;
        minRms = Math.min(minRms, rms);
        maxRms = Math.max(maxRms, rms);
      }
      onLevel(seconds, rms);
    }, 80);
    deadline = window.setTimeout(stop, config.max_seconds * 1000);
    return { stop, cancel };
  } catch (cause) {
    closeInput();
    throw cause;
  }
}

export function uploadRecording(
  recording: Blob,
  language: VoiceLanguage,
  signal: AbortSignal,
  onProgress: (progress: number) => void,
) {
  if (!shopConnected()) return Promise.reject(new ApiError(offlineMessage));
  return new Promise<string>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const abort = () => xhr.abort();
    const body = new FormData();
    body.append("file", recording, "recording");
    body.append("language", language);
    xhr.open("POST", "/api/v1/voice/transcribe");
    xhr.responseType = "json";
    xhr.timeout = 100_000;
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    });
    xhr.upload.addEventListener("load", () => onProgress(1));
    xhr.addEventListener("load", () => {
      if (xhr.status === 200 && typeof xhr.response?.text === "string") resolve(xhr.response.text);
      else reject(new ApiError(xhr.response?.error?.message ?? "Voice recognition could not complete this recording.",
        xhr.status, xhr.response?.error?.code));
    });
    xhr.addEventListener("error", () => reject(new ApiError("Could not reach voice recognition.")));
    xhr.addEventListener("timeout", () => reject(new ApiError("Voice recognition timed out.", 504, "speech_timeout")));
    xhr.addEventListener("abort", () => reject(new DOMException("Recording cancelled", "AbortError")));
    xhr.addEventListener("loadend", () => signal.removeEventListener("abort", abort));
    if (signal.aborted) { reject(new DOMException("Recording cancelled", "AbortError")); return; }
    signal.addEventListener("abort", abort, { once: true });
    xhr.send(body);
  });
}

export function stopFeedback() { window.speechSynthesis?.cancel(); }

export function say(english: string, hindi: string, language: VoiceLanguage, enabled: boolean) {
  if (!enabled || !shopConnected() || !window.speechSynthesis || !window.SpeechSynthesisUtterance) return;
  try {
    const voices = window.speechSynthesis.getVoices().filter((voice) => voice.localService);
    const local = (prefix: string) => voices.find((voice) => voice.lang.toLowerCase().startsWith(prefix));
    const englishVoice = voices.find((voice) => voice.lang.toLowerCase() === "en-in") ?? local("en");
    const voice = language === "hi" ? local("hi") ?? englishVoice : englishVoice;
    if (!voice) return;
    const utterance = new SpeechSynthesisUtterance(voice.lang.toLowerCase().startsWith("hi") ? hindi : english);
    utterance.voice = voice;
    utterance.lang = voice.lang;
    stopFeedback();
    window.speechSynthesis.speak(utterance);
  } catch { /* Visible feedback remains available if the browser voice fails. */ }
}
