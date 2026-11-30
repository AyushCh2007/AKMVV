import { Mic, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { navigate } from "../../app/navigation";
import { Button, Dialog, ErrorNotice, Field, Notice } from "../../components/ui";
import { UpdateNotice } from "../pwa/UpdateNotice";
import { api, ApiError, message, useResource } from "../../lib/api";
import { type CorrectionResult, type Draft, type Product, type RepaymentContext, type VoiceQueryResult, kinds, payments } from "../../lib/contracts";
import { money, quantity } from "../../lib/format";
import { restore, store } from "../../lib/replay";
import { microphoneProblem, poorAudio, recordAudio, say, stopFeedback, uploadRecording, type VoiceConfig, type VoiceLanguage } from "./audio";
import { activeVoiceDraft, saveVoicePreferences, voicePreferences, voiceReview } from "./preferences";
import { unusableTranscript, usableTranscript } from "./quality";
import { Clarification } from "./Clarification";
import { errorFeedback, feedbackMode, feedbackText, fieldFeedback, queryFeedback, speakFeedback } from "./feedback";

type RecordingState = "idle" | "permission" | "listening" | "finishing" | "uploading" | "processing" | "transcript" | "poor" | "failure";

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

export function VoiceAssistant({ context, onClose }: { context?: RepaymentContext; onClose: () => void }) {
  const config = useResource<VoiceConfig>("/voice/config");
  const [initialId, setInitialId] = useState(() => restore<string>(activeVoiceDraft));
  const previous = useResource<Draft>(initialId ? `/drafts/${initialId}` : "");
  const [localDraft, setLocalDraft] = useState<Draft>();
  const [repaymentContext, setRepaymentContext] = useState(context);
  const [query, setQuery] = useState<{ transcript: string; result: VoiceQueryResult }>();
  const [questionOnly, setQuestionOnly] = useState(false);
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
  const status = useRef<HTMLDivElement>(null);
  const queryHeading = useRef<HTMLHeadingElement>(null);
  const busyRecording = ["permission", "listening", "finishing", "uploading", "processing"].includes(stage);
  const options = pending ? availableFields(pending) : [];
  const correctionField = options.includes(field) ? field : options[0] ?? "";
  const itemIndex = Number(correctionField.split(".")[1]);
  const productId = pending?.payload.items?.[itemIndex]?.product_id;
  const product = useResource<Product>(productId ? `/products/${productId}` : "");
  const correctionLabel = product.data ? fieldName(correctionField).replace(/item \d+$/, product.data.name) : fieldName(correctionField);
  const maxAttempts = config.data?.max_correction_attempts ?? 2;
  const cannotCorrect = (pending?.correction_counts[correctionField] ?? 0) >= maxAttempts;
  const correctionSuggestions = pending?.voice_context?.issues.some((issue) =>
    issue.field === correctionField && issue.candidates.length > 0);
  const micProblem = microphoneProblem();
  const transcriptReady = usableTranscript(transcript);
  const canRecord = config.data?.available && !micProblem && !busy && !previous.loading && !previous.error
    && poorAttempts <= config.data.max_audio_retries && !cannotCorrect && !query && (!draft || pending);

  useEffect(() => () => { current.current?.abort(); stopFeedback(); }, []);
  useEffect(() => { if (query) queryHeading.current?.focus(); }, [query]);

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
    stopFeedback();
    setBusy(true);
    setError(undefined);
    setFeedback("");
    try { await work(); }
    catch (cause) {
      setError(cause);
      setStage("failure");
      if (cause instanceof ApiError && cause.code === "voice_question_requires_query") setQuestionOnly(true);
      const response = errorFeedback(cause);
      if (response) speakFeedback(response, feedbackMode(prefs.language, transcript), prefs.feedback);
    }
    finally { mutating.current = false; setBusy(false); }
  }

  function parseTranscript() {
    if (!transcriptReady || draft || query || questionOnly) return;
    void action(async () => {
      const result = await api<Draft>("/voice/parse", {
        method: "POST", body: { transcript, source_draft_id: repaymentContext?.source_draft_id },
      });
      store(activeVoiceDraft, result.draft_id);
      const mode = feedbackMode(prefs.language, transcript);
      store(`${activeVoiceDraft}:feedback:${result.draft_id}`, mode);
      setLocalDraft(result);
      setRepaymentContext(undefined);
      setStage("idle");
      if (result.can_confirm) {
        const text = "Review your transaction before confirming.";
        setFeedback(text);
        say(text, "पुष्टि करने से पहले लेन-देन की जाँच करें।", prefs.language, prefs.feedback);
      } else {
        const issue = result.voice_context?.issues[0];
        const next = issue?.field ?? result.missing_fields[0];
        if (next) {
          const text = fieldFeedback(next, Boolean(issue?.candidates.length || next === "amount" && issue));
          setFeedback(feedbackText(text, mode));
          speakFeedback(text, mode, prefs.feedback);
        }
      }
    });
  }

  function askQuestion(candidateId?: string) {
    const question = query?.transcript ?? transcript;
    if (draft || repaymentContext || !usableTranscript(question)) return;
    void action(async () => {
      setQuestionOnly(true);
      const result = await api<VoiceQueryResult>("/voice/query", {
        method: "POST", body: { transcript: question, candidate_id: candidateId },
      });
      setQuery({ transcript: question, result });
      setStage("idle");
      if (result.status === "answered") speakFeedback(queryFeedback(result), feedbackMode(prefs.language, question), prefs.feedback);
      else speakFeedback(fieldFeedback(result.issue.field, true), feedbackMode(prefs.language, question), prefs.feedback);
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

  function selectCandidate(selectionField: string, candidateId: string) {
    if (!pending) return;
    void action(async () => {
      const result = await api<CorrectionResult>(`/drafts/${pending.draft_id}/correct`, {
        method: "POST", body: { field: selectionField, candidate_id: candidateId, version: pending.version },
      });
      setLocalDraft(result.draft);
      setAnswer("");
      setStage("idle");
      setFeedback(result.message);
      status.current?.focus();
    });
  }

  function goToEditor(editing: boolean) {
    const selected = pending ?? (draft?.status === "committed" ? draft : undefined);
    if (selected) {
      store(activeVoiceDraft, selected.draft_id);
      navigate(voiceReview(selected.draft_id, selected.payload.type, editing));
    } else navigate(repaymentContext ? "/new/repayment" : "/new/sale");
    onClose();
  }

  function resetTranscript() {
    stopFeedback();
    setQuestionOnly(false);
    setTranscript("");
    setRecorded("");
    setError(undefined);
    setFeedback("");
    setShowTranscript(false);
    setPoorAttempts(0);
    setStage("idle");
  }

  function clearContext() {
    setRepaymentContext(undefined);
    resetTranscript();
  }

  function discard() {
    if (!pending) return;
    void action(async () => {
      await api(`/drafts/${pending.draft_id}/cancel`, { method: "POST" });
      store(activeVoiceDraft, null);
      setInitialId(null);
      setLocalDraft(undefined);
      setRepaymentContext(undefined);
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
      {repaymentContext && <Notice>
        <p>Repayment follow-up for <strong dir="auto">{repaymentContext.customer_name}</strong>.</p>
        {draft && <p>Finish the open voice draft first.</p>}
        <div className="mt-2"><Button tone="secondary" disabled={busy || busyRecording} onClick={clearContext}>
          Clear follow-up context
        </Button></div>
      </Notice>}
      {terminal && <Notice>This voice draft is no longer available.
        <div className="mt-2"><Button tone="secondary" onClick={() => {
          store(activeVoiceDraft, null); setInitialId(null); setLocalDraft(undefined);
        }}>Start a new command</Button></div>
      </Notice>}
      {draft?.status === "committed" && <Notice>A save was recorded for this draft. Open its review to recover the receipt.</Notice>}
      {!query && !busyRecording && config.data?.available && <Field label="Recognition language">
        <select value={prefs.language} disabled={busy} onChange={(event) => {
          const next = { ...prefs, language: event.target.value as VoiceLanguage };
          setPrefs(next); saveVoicePreferences(next);
        }}>
          <option value="auto">Automatic / Hinglish</option><option value="en">English</option><option value="hi">Hindi</option>
        </select>
      </Field>}
      <div aria-live="polite" ref={status} tabIndex={-1}>
        {stage === "permission" && <p className="voice-working">Waiting for microphone permission…</p>}
        {stage === "listening" && <p className="voice-recording">Listening…</p>}
        {stage === "finishing" && <p className="voice-working">Preparing recording…</p>}
        {stage === "uploading" && <p className="voice-working">Uploading recording…</p>}
        {stage === "processing" && <p className="voice-working">Transcribing…</p>}
        {feedback && <p>{feedback}</p>}
      </div>
      {stage === "listening" && <div className="stack voice-signal">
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
      {!draft && !query && showTranscript && <div className="stack transcript-panel">
        {recorded && <p>Whisper heard <strong dir="auto">{recorded}</strong></p>}
        <Field label="Review transcript"><textarea rows={3} maxLength={2000} disabled={busy || busyRecording}
          aria-invalid={Boolean(transcript.trim()) && !transcriptReady}
          aria-describedby={transcript.trim() && !transcriptReady ? "voice-transcript-quality" : undefined}
          value={transcript} onChange={(event) => setTranscript(event.target.value)} /></Field>
        {transcript.trim() && !transcriptReady &&
          <p id="voice-transcript-quality">Replace the transcript with readable English or Hindi before continuing.</p>}
        <div className="actions">
          {!questionOnly && <Button disabled={busy || busyRecording || !transcriptReady} onClick={parseTranscript}>Create draft</Button>}
          {!repaymentContext && <Button tone="secondary" disabled={busy || busyRecording || !transcriptReady}
            onClick={() => askQuestion()}>Ask a question</Button>}
        </div>
      </div>}
      {query && <section className="card stack motion-appear" aria-label="Voice query result">
        <h3 ref={queryHeading} tabIndex={-1}>{query.result.kind === "stock" ? "Current stock" : "Outstanding balance"}</h3>
        {query.result.status === "clarification"
          ? <Clarification issue={query.result.issue} disabled={busy} onSelect={(_, id) => askQuestion(id)} />
          : <>
            <p><strong dir="auto">{query.result.entity.name}</strong></p>
            <p className="metric-value">{query.result.kind === "stock"
              ? `${quantity(query.result.quantity)} ${query.result.unit}` : money(query.result.balance)}</p>
            <p role="status">{feedbackText(queryFeedback(query.result), feedbackMode(prefs.language, query.transcript))}</p>
          </>}
        <div><Button tone="secondary" disabled={busy} onClick={() => {
          setQuery(undefined);
          resetTranscript();
          setQuestionOnly(true);
        }}>Ask another question</Button></div>
      </section>}
      {pending && <div className="stack">
        {recorded && <p>Whisper heard <strong dir="auto">{recorded}</strong></p>}
        <p><strong>{kinds[pending.payload.type]}</strong>{pending.payload.payment_method && ` · ${payments[pending.payload.payment_method]}`}
          {pending.calculated_total && ` · ${money(pending.calculated_total)}`}</p>
        {pending.voice_context?.issues.map((issue) => <Clarification key={issue.field} issue={issue}
          onSelect={selectCandidate} disabled={busy || busyRecording} />)}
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
        {cannotCorrect && <Notice>Two spoken attempts have failed for this field. {correctionSuggestions
          ? "Choose a suggestion or edit it manually." : "Edit it manually."}</Notice>}
        {!cannotCorrect && correctionField && (field || !pending.can_confirm) && !busyRecording &&
          <p>Please tell me the correct {correctionLabel}.</p>}
        {answer && <p>Correction heard <strong dir="auto">{answer}</strong></p>}
        {answer && <Button tone="secondary" disabled={busy || busyRecording || cannotCorrect} onClick={applyCorrection}>Apply correction</Button>}
      </div>}
      <div className="actions">
        {!busyRecording && canRecord && <Button className="record-button" disabled={busy} onClick={() => void beginRecording()}>
          <Mic aria-hidden />{pending ? "Record correction" : "Start recording"}
        </Button>}
        {stage === "listening" && <Button onClick={stopRecording}><Square aria-hidden /> Stop recording</Button>}
        {busyRecording && <Button tone="secondary" onClick={cancelRecording}>Cancel recording</Button>}
        {pending && <Button tone="secondary" disabled={busy || busyRecording} onClick={() => goToEditor(false)}>Review transaction</Button>}
        {draft?.status === "committed" && <Button tone="secondary" onClick={() => goToEditor(false)}>Recover saved transaction</Button>}
        {!draft && !query && !showTranscript && !repaymentContext && !busyRecording &&
          <Button tone="secondary" disabled={busy || previous.loading} onClick={() => {
            setQuestionOnly(true);
            setShowTranscript(true);
          }}>Type a question</Button>}
        {!query && !questionOnly && draft?.status !== "committed" &&
          <Button tone="secondary" disabled={busy || previous.loading} onClick={() => goToEditor(Boolean(pending))}>
          {pending ? "Edit manually" : "Enter manually"}
        </Button>}
        {pending && <Button tone="plain" disabled={busy || busyRecording} onClick={discard}>Cancel draft</Button>}
        <Button tone="plain" disabled={busy} onClick={onClose}>Close</Button>
      </div>
      <UpdateNotice />
    </div>
  </Dialog>;
}
