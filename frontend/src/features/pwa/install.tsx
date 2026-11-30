import { useSyncExternalStore } from "react";
import { Button, Card } from "../../components/ui";
import { trackUpdates } from "./updates";

type InstallPrompt = Event & {
  prompt(): Promise<{ outcome: "accepted" | "dismissed" }>;
};

const standalone = window.matchMedia("(display-mode: standalone)");
const listeners = new Set<() => void>();
let prompt: InstallPrompt | undefined;
let installedHere = false;
let state = { installed: false, canPrompt: false };

function update() {
  state = {
    installed: installedHere || standalone.matches || (navigator as Navigator & { standalone?: boolean }).standalone === true,
    canPrompt: Boolean(prompt),
  };
  for (const listener of listeners) listener();
}

export function setupPwa() {
  update();
  standalone.addEventListener("change", () => update());
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    prompt = event as InstallPrompt;
    update();
  });
  window.addEventListener("appinstalled", () => { installedHere = true; prompt = undefined; update(); });

  if (!import.meta.env.PROD || !window.isSecureContext || !("serviceWorker" in navigator)) return;
  void navigator.serviceWorker.register("/sw.js").then(trackUpdates).catch(() => undefined);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function InstallationSettings() {
  const { installed, canPrompt } = useSyncExternalStore(subscribe, () => state);
  return <Card className="stack">
    <h2>Install AKMVV</h2>
    {installed ? <p>AKMVV is installed.</p> : <>
      <p>Open AKMVV from your home screen. Shop records and transactions require a connection.</p>
      {canPrompt ? <div><Button tone="secondary" onClick={() => {
        const event = prompt;
        if (!event) return;
        prompt = undefined;
        update();
        void event.prompt().catch(() => undefined);
      }}>Install app</Button></div> : <p className="text-secondary">
        In Android Chrome, open the browser menu and choose Install app or Add to Home screen when available.
      </p>}
    </>}
  </Card>;
}
