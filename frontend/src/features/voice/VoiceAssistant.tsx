import { Mic, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { navigate } from "../../app/navigation";
import { Button, Dialog, ErrorNotice, Field, Notice } from "../../components/ui";
import { api, ApiError, message, useResource } from "../../lib/api";
import { type Draft, type Product, kinds, payments } from "../../lib/contracts";
import { money } from "../../lib/format";
import { restore, store } from "../../lib/replay";
import { microphoneProblem, poorAudio, recordAudio, say, stopFeedback, uploadRecording, type VoiceConfig, type VoiceLanguage } from "./audio";
import { activeVoiceDraft, saveVoicePreferences, voicePreferences, voiceReview } from "./preferences";
import { unusableTranscript, usableTranscript } from "./quality";

type RecordingState = "idle" | "permission" | "listening" | "finishing" | "uploading" | "processing" | "transcript" | "poor" | "failure";
type CorrectionResult = { draft: Draft; applied: boolean; message: string };

const fields: Record<string, string> = {
  customer_id: "customer name", payment_method: "payment method", amount: "amount",
  product_id: "product name", quantity: "quantity", unit: "unit", unit_price: "unit price",
};

function fieldName(field: string) {
  const [, index, part] = field.split(".");
  return part ? `${fields[part]} of item ${Number(index) + 1}` : fields[field] ?? field;
}

function availableFields(draft: Draft) {
  const result = ["amount"];
  if (draft.payload.type === "sale" || draft.payload.type === "repayment") result.push("payment_method");
  if (draft.payload.type === "repayment" || draft.payload.type === "credit" || draft.payload.payment_method === "credit") {
    result.push("customer_id");
  }
  draft.payload.items?.forEach((_, index) => {
    for (const part of ["product_id", "quantity", "unit", "unit_price"]) result.push(`items.${index}.${part}`);
  });
  const missing = [...(draft.voice_context?.issues.map((issue) => issue.field) ?? []), ...draft.missing_fields];
  return [...new Set([...missing.filter((field) => result.includes(field)), ...result])];
}

export function VoiceAssistant({ onClose }: { onClose: () => void }) {
  const config = useResource<VoiceConfig>("/voice/config");
  const [initialId, setInitialId] = useState(() => restore<string>(activeVoiceDraft));
  const previous = useResource<Draft>(initialId ? `/drafts/${initialId}` : "");
  const [localDraft, setLocalDraft] = useState<Draft>();
  const draft = localDraft ?? previous.data;
  const pending = draft?.status === "pending" ? draft : undefined;
  const [prefs, setPrefs] = useState(voicePreferences);
  const [stage, setStage] = useState<RecordingState>("idle");
  const [level, setLevel] = useState(0);
  const [duration, setDuration] = useState(0);
  const [progress, setProgress] = useState(0);
  const [transcript, setTranscript] = useState("");
  const [showTranscript, setShowTranscript] = useState(false);
  const [recorded, setRecorded] = useState("");
  const [answer, setAnswer] = useState("");
  const [field, setField] = useState("");
  const [poorAttempts, setPoorAttempts] = useState(0);
  const [error, setError] = useState<unknown>();
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const current = useRef<AbortController | null>(null);
  const recorder = useRef<Awaited<ReturnType<typeof recordAudio>>>(undefined);
  const mutating = useRef(false);
  const busyRecording = ["permission", "listening", "finishing", "uploading", "processing"].includes(stage);
  const options = pending ? availableFields(pending) : [];
  const correctionField = options.includes(field) ? field : options[0] ?? "";
  const itemIndex = Number(correctionField.split(".")[1]);
  const productId = pending?.payload.items?.[itemIndex]?.product_id;
  const product = useResource<Product>(productId ? `/products/${productId}` : "");
  const correctionLabel = product.data ? fieldName(correctionField).replace(/item \d+$/, product.data.name) : fieldName(correctionField);
  const maxAttempts = config.data?.max_correction_attempts ?? 2;
  const cannotCorrect = (pending?.correction_counts[correctionField] ?? 0) >= maxAttempts;
  const micProblem = microphoneProblem();
  const transcriptReady = usableTranscript(transcript);
  const canRecord = config.data?.available && !micProblem && !busy && !previous.loading && !previous.error
    && poorAttempts <= config.data.max_audio_retries && !cannotCorrect && (!draft || pending);

  useEffect(() => () => { current.current?.abort(); stopFeedback(); }, []);

  function stopRecording() {
    const active = recorder.current;
    if (active) {
      setStage("finishing");
      active.stop();
    }
  }

  function cancelRecording() {
    current.current?.abort();
    current.current = null;
    recorder.current = undefined;
    setStage("idle");
  }

  function recordingFailure(operation: AbortController, cause: unknown) {
    if (current.current !== operation) return;
    current.current = null;
    recorder.current = undefined;
    setError(cause);
    if (cause instanceof ApiError && poorAudio.has(cause.code)) {
      setPoorAttempts((count) => count + 1);
      setStage("poor");
      if (!pending) setShowTranscript(true);
      say("I couldn't hear you clearly. Please try again.", "रिकॉर्डिंग साफ़ नहीं थी। फिर से कोशिश करें।", prefs.language, prefs.feedback);
    } else setStage("failure");
  }

  async function beginRecording() {
    if (!canRecord || !config.data || current.current) return;
    const operation = new AbortController();
    current.current = operation;
    setStage("permission");
    setError(undefined);
    setFeedback("");
    setDuration(0);
    setLevel(0);
    setProgress(0);
    setAnswer("");
    try {
      const active = await recordAudio(config.data, prefs.processing, operation.signal, (seconds, amplitude) => {
        setDuration(seconds);
        setLevel(amplitude);
      }, (recording) => {
        if (current.current !== operation) return;
        recorder.current = undefined;
        setStage("uploading");
        void uploadRecording(recording, prefs.language, operation.signal, (percent) => {
          setProgress(percent);
          if (percent === 1) setStage("processing");
        }).then((text) => {
          if (current.current !== operation) return;
          if (!usableTranscript(text)) {
            recordingFailure(operation, new ApiError(unusableTranscript, 422, "poor_audio"));
            return;
          }
          current.current = null;
          setPoorAttempts(0);
          if (pending) setAnswer(text);
          else { setTranscript(text); setRecorded(text); setShowTranscript(true); }
          setStage("transcript");
        }, (cause: unknown) => recordingFailure(operation, cause));
      }, (cause) => recordingFailure(operation, cause));
      if (active && current.current === operation) {
        recorder.current = active;
        setStage("listening");
      }
    } catch (cause) { recordingFailure(operation, cause); }
  }

  async function action(work: () => Promise<void>) {
    if (mutating.current || current.current) return;
    mutating.current = true;
    setBusy(true);
    setError(undefined);
    setFeedback("");
    try { await work(); }
    catch (cause) { setError(cause); setStage("failure"); }
    finally { mutating.current = false; setBusy(false); }
  }

  function parseTranscript() {
    if (!transcriptReady || draft) return;
    void action(async () => {
      const result = await api<Draft>("/voice/parse", { method: "POST", body: { transcript } });
      store(activeVoiceDraft, result.draft_id);
      setLocalDraft(result);
      setStage("idle");
      if (result.can_confirm) {
        const text = "Review your transaction before confirming.";
        setFeedback(text);
        say(text, "पुष्टि करने से पहले लेन-देन की जाँच करें।", prefs.language, prefs.feedback);
      } else {
        const next = result.voice_context?.issues[0]?.field ?? result.missing_fields[0];
        const text = next && availableFields(result).includes(next)
          ? `Please tell me the correct ${fieldName(next)}.` : "Some details need your review.";
        setFeedback("Some details need your review.");
        say(text, "कुछ जानकारी की जाँच करें।", prefs.language, prefs.feedback);
      }
    });
  }

  function applyCorrection() {
    if (!pending || !usableTranscript(answer) || cannotCorrect) return;
    void action(async () => {
      const result = await api<CorrectionResult>(`/drafts/${pending.draft_id}/correct`, {
        method: "POST", body: { field: correctionField, transcript: answer, version: pending.version },
      });
      setLocalDraft(result.draft);
      setAnswer("");
      setStage("idle");
      if (result.applied || (result.draft.correction_counts[correctionField] ?? 0) < maxAttempts) setFeedback(result.message);
      say(result.message, result.applied ? "सुधार हो गया। जानकारी की जाँच करें।" : "कृपया फिर से कोशिश करें या जानकारी लिखें।",
        prefs.language, prefs.feedback);
    });
  }

  function goToEditor(editing: boolean) {
    const selected = pending ?? (draft?.status === "committed" ? draft : undefined);
    if (selected) {
      store(activeVoiceDraft, selected.draft_id);
      navigate(voiceReview(selected.draft_id, selected.payload.type, editing));
    } else navigate("/new/sale");
    onClose();
  }

  function discard() {
    if (!pending) return;
    void action(async () => {
      await api(`/drafts/${pending.draft_id}/cancel`, { method: "POST" });
      store(activeVoiceDraft, null);
      setInitialId(null);
      setLocalDraft(undefined);
      setRecorded("");
      setTranscript("");
      setShowTranscript(false);
      setAnswer("");
      setStage("idle");
      setFeedback("Draft cancelled.");
    });
  }

  const resumeError = previous.error instanceof ApiError && previous.error.status === 404;
  const terminal = draft?.status === "cancelled" || draft?.status === "expired" || resumeError;
  const incomingError = error instanceof ApiError && ["stale_draft", "network_error"].includes(error.code);
  const retriesLeft = config.data ? config.data.max_audio_retries - poorAttempts + 1 : 0;

  return <Dialog title="Voice assistant" onClose={onClose} busy={busy} className="voice-modal">
    <div className="stack voice-content">
      {(config.loading || previous.loading) && <p role="status">Checking voice and pending draft…</p>}
      <ErrorNotice error={config.error} retry={config.retry} />
      {previous.error != null && !resumeError && <ErrorNotice error={previous.error} retry={previous.retry} />}
      {config.data && !config.data.available && <Notice>Voice entry is unavailable. You can enter transactions manually.
        <div className="mt-2"><Button tone="secondary" onClick={config.retry}>Check voice again</Button></div>
      </Notice>}
      {micProblem && <Notice>{micProblem}</Notice>}
      {terminal && <Notice>This voice draft is no longer available.
        <div className="mt-2"><Button tone="secondary" onClick={() => {
          store(activeVoiceDraft, null); setInitialId(null); setLocalDraft(undefined);
        }}>Start a new command</Button></div>
      </Notice>}
      {draft?.status === "committed" && <Notice>A save was recorded for this draft. Open its review to recover the receipt.</Notice>}
      {!busyRecording && config.data?.available && <Field label="Recognition language">
        <select value={prefs.language} disabled={busy} onChange={(event) => {
          const next = { ...prefs, language: event.target.value as VoiceLanguage };
          setPrefs(next); saveVoicePreferences(next);
        }}>
          <option value="auto">Automatic / Hinglish</option><option value="en">English</option><option value="hi">Hindi</option>
        </select>
      </Field>}
      <div aria-live="polite">
        {stage === "permission" && <p>Waiting for microphone permission…</p>}
        {stage === "listening" && <p>Listening…</p>}
        {stage === "finishing" && <p>Preparing recording…</p>}
        {stage === "uploading" && <p>Uploading recording…</p>}
        {stage === "processing" && <p>Transcribing…</p>}
        {feedback && <p>{feedback}</p>}
      </div>
      {stage === "listening" && <div className="stack">
        <div className="flex justify-between"><span>Microphone level</span><span>{Math.floor(duration)} / {config.data?.max_seconds}s</span></div>
        <meter className="voice-meter" aria-label="Microphone level" min={0} max={1} value={Math.min(1, level * 5)} />
      </div>}
      {stage === "uploading" && <progress className="voice-meter" aria-label="Upload progress" max={1} value={progress} />}
      {error != null && <div role="alert"><Notice>{message(error)}</Notice></div>}
      {incomingError && pending && <Button tone="secondary" disabled={busy} onClick={() => void action(async () => {
        setLocalDraft(await api<Draft>(`/drafts/${pending.draft_id}`));
        setAnswer(""); setStage("idle");
      })}>Load latest draft</Button>}
      {poorAttempts > 0 && config.data && <Notice>{retriesLeft > 0
        ? `${retriesLeft} recording ${retriesLeft === 1 ? "retry" : "retries"} remaining.`
        : "Recording retries are exhausted. Continue with manual entry."}</Notice>}
      {!draft && showTranscript && <div className="stack">
        {recorded && <p>Whisper heard <strong dir="auto">{recorded}</strong></p>}
        <Field label="Review transcript"><textarea rows={3} maxLength={2000} disabled={busy || busyRecording}
          aria-invalid={Boolean(transcript.trim()) && !transcriptReady}
          aria-describedby={transcript.trim() && !transcriptReady ? "voice-transcript-quality" : undefined}
          value={transcript} onChange={(event) => setTranscript(event.target.value)} /></Field>
        {transcript.trim() && !transcriptReady &&
          <p id="voice-transcript-quality">Replace the transcript with readable English or Hindi before continuing.</p>}
        <Button disabled={busy || busyRecording || !transcriptReady} onClick={parseTranscript}>Create draft</Button>
      </div>}
      {pending && <div className="stack">
        {recorded && <p>Whisper heard <strong dir="auto">{recorded}</strong></p>}
        <p><strong>{kinds[pending.payload.type]}</strong>{pending.payload.payment_method && ` · ${payments[pending.payload.payment_method]}`}
          {pending.calculated_total && ` · ${money(pending.calculated_total)}`}</p>
        {pending.voice_context?.issues.map((issue) => <Notice key={issue.field}>
          {issue.message} {issue.candidates.length > 0 && `Candidates ${issue.candidates.map((one) => one.name).join(", ")}.`}
        </Notice>)}
        {pending.warnings.map((warning) => <Notice key={warning}>{warning}</Notice>)}
        {!pending.can_confirm && pending.missing_fields.length > 0 &&
          <p>Still needed · {pending.missing_fields.map(fieldName).join(", ")}</p>}
        {options.length > 0 && <Field label="Field to correct by voice">
          <select disabled={busy || busyRecording} value={correctionField} onChange={(event) => {
            setField(event.target.value); setAnswer(""); setFeedback(""); setStage("idle");
          }}>
            {options.map((one) => <option key={one} value={one}>{fieldName(one)}</option>)}
          </select>
        </Field>}
        {cannotCorrect && <Notice>Two spoken attempts have failed for this field. Edit it manually.</Notice>}
        {!cannotCorrect && correctionField && (field || !pending.can_confirm) && !busyRecording &&
          <p>Please tell me the correct {correctionLabel}.</p>}
        {answer && <p>Correction heard <strong dir="auto">{answer}</strong></p>}
        {answer && <Button tone="secondary" disabled={busy || busyRecording || cannotCorrect} onClick={applyCorrection}>Apply correction</Button>}
      </div>}
      <div className="actions">
        {!busyRecording && canRecord && <Button disabled={busy} onClick={() => void beginRecording()}>
          <Mic aria-hidden />{pending ? "Record correction" : "Start recording"}
        </Button>}
        {stage === "listening" && <Button onClick={stopRecording}><Square aria-hidden /> Stop recording</Button>}
        {busyRecording && <Button tone="secondary" onClick={cancelRecording}>Cancel recording</Button>}
        {pending && <Button tone="secondary" disabled={busy || busyRecording} onClick={() => goToEditor(false)}>Review transaction</Button>}
        {draft?.status === "committed" && <Button tone="secondary" onClick={() => goToEditor(false)}>Recover saved transaction</Button>}
        {draft?.status !== "committed" && <Button tone="secondary" disabled={busy || previous.loading} onClick={() => goToEditor(Boolean(pending))}>
          {pending ? "Edit manually" : "Enter manually"}
        </Button>}
        {pending && <Button tone="plain" disabled={busy || busyRecording} onClick={discard}>Cancel draft</Button>}
        <Button tone="plain" disabled={busy} onClick={onClose}>Close</Button>
      </div>
    </div>
  </Dialog>;
}
