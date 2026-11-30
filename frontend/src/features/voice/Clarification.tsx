import { Button, Notice } from "../../components/ui";
import type { VoiceContext } from "../../lib/contracts";

export function Clarification({ issue, disabled, onSelect }: {
  issue: VoiceContext["issues"][number];
  disabled: boolean;
  onSelect: (field: string, candidateId: string) => void;
}) {
  const item = /^items\.(\d+)\.product_id$/.exec(issue.field);
  const label = item ? `Product suggestions for item ${Number(item[1]) + 1}`
    : issue.field === "product_id" ? "Product suggestions" : "Customer suggestions";
  const candidates = issue.candidates.slice(0, 5);
  return <div className="stack">
    <Notice>{item ? `Item ${Number(item[1]) + 1}. ` : ""}{issue.message}</Notice>
    {candidates.length > 0 && <div className="actions" role="group" aria-label={label}>
      {candidates.map((candidate) => <Button key={candidate.id} tone="secondary" disabled={disabled}
        onClick={() => onSelect(issue.field, candidate.id)}>
        <span dir="auto">{candidate.name}</span>
        {issue.candidates.some((other) => other.id !== candidate.id && other.name.trim().toLowerCase() === candidate.name.trim().toLowerCase())
          && <small>{candidate.id.slice(0, 8)}</small>}
      </Button>)}
    </div>}
  </div>;
}
