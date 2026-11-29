import { useState } from "react";
import { Button, Dialog, ErrorNotice, Field, Notice } from "./ui";
import { useReplay } from "../lib/replay";
import type { Posted } from "../lib/contracts";

export function ReviewAction({ title, explanation, endpoint, onSaved, unit }: {
  title: string; explanation: string; endpoint: string; unit?: string; onSaved: (receipt: Posted) => void;
}) {
  type Body = { confirmed: true; reason: string; quantity_delta?: string };
  const request = useReplay<Body>(`akmvv:write:${endpoint}`);
  const [open, setOpen] = useState(false);
  const [review, setReview] = useState(false);
  const [reason, setReason] = useState("");
  const [delta, setDelta] = useState("");
  const attempted = request.attempt?.body;
  const visible = open || Boolean(attempted);
  const reviewing = review || Boolean(attempted);

  function close() {
    if (request.attempt || request.busy) return;
    setOpen(false);
    setReview(false);
  }

  async function confirm() {
    const result = await request.send<Posted>(endpoint, {
      confirmed: true, reason: reason.trim(), ...(unit ? { quantity_delta: delta.trim() } : {}),
    });
    if (result) {
      setOpen(false);
      setReview(false);
      setReason("");
      setDelta("");
      onSaved(result);
    }
  }

  return <>
    <Button tone="secondary" onClick={() => setOpen(true)}>{title}</Button>
    {visible && <Dialog title={reviewing ? `Confirm ${title.toLowerCase()}` : title} onClose={close} busy={request.busy || Boolean(attempted)}>
      <div className="stack">
        <p>{explanation}</p>
        <ErrorNotice error={request.error} />
        {attempted && !request.busy && <Notice>The save outcome is unknown. Retry this request to recover its receipt.</Notice>}
        {reviewing ? <>
          {unit && <p><strong>Stock change</strong> {attempted?.quantity_delta ?? delta} {unit}</p>}
          <p><strong>Reason</strong> {attempted?.reason ?? reason}</p>
          <div className="actions">
            {!attempted && <Button tone="secondary" onClick={() => setReview(false)}>Edit details</Button>}
            <Button disabled={request.busy} onClick={() => void confirm()}>
              {request.busy ? "Saving…" : attempted ? "Retry same request" : unit ? "Confirm adjustment" : "Confirm reversal"}
            </Button>
          </div>
        </> : <form className="stack" onSubmit={(event) => { event.preventDefault(); setReview(true); }}>
          {unit && <Field label={`Quantity change (${unit})`} hint="Use a minus sign to reduce stock.">
            <input required inputMode="decimal" pattern="-?[0-9]+(\.[0-9]{1,3})?" value={delta} onChange={(event) => setDelta(event.target.value)} />
          </Field>}
          <Field label="Reason"><textarea required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} /></Field>
          <div className="actions"><Button tone="secondary" onClick={close}>Cancel</Button><Button type="submit" disabled={!reason.trim()}>Review</Button></div>
        </form>}
      </div>
    </Dialog>}
  </>;
}
