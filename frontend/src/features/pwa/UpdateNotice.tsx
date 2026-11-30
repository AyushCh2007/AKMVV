import { Button } from "../../components/ui";
import { activateUpdate, deferUpdate, usePwaUpdate } from "./updates";

export function UpdateNotice({ settings = false }: { settings?: boolean }) {
  const { ready, deferred, activating, error } = usePwaUpdate();
  if (!ready || (deferred && !settings)) return null;
  return <section aria-label="App update" className="card stack mb-3">
    <p role="status">{activating ? "Applying the update…" : "An AKMVV update is ready."}</p>
    <div className="actions">
      <Button tone="secondary" disabled={activating} onClick={activateUpdate}>Update and reload</Button>
      {!deferred && <Button tone="plain" disabled={activating} onClick={deferUpdate}>Later</Button>}
    </div>
    {error && <p role="status" className="text-sm text-warning">{error}</p>}
  </section>;
}
