import { useSyncExternalStore } from "react";

const listeners = new Set<() => void>();
let connection = { online: navigator.onLine, revision: 0 };
let probe: AbortController | undefined;

function report(online: boolean) {
  if (online === connection.online) return;
  connection = { online, revision: connection.revision + 1 };
  for (const update of listeners) update();
}

async function check() {
  if (probe || !navigator.onLine) return;
  const current = new AbortController();
  probe = current;
  try {
    const response = await fetch("/api/v1/health/ready", {
      cache: "no-store",
      signal: AbortSignal.any([current.signal, AbortSignal.timeout(3000)]),
    });
    const status = response.ok ? await response.json() : null;
    if (!current.signal.aborted) report(navigator.onLine && status?.status === "ok");
  } catch {
    if (!current.signal.aborted) report(false);
  } finally {
    if (probe === current) probe = undefined;
  }
}

export function monitorConnectivity() {
  window.addEventListener("offline", () => {
    probe?.abort();
    probe = undefined;
    report(false);
  });
  window.addEventListener("online", () => { void check(); });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void check();
  });
  window.setInterval(() => { void check(); }, 5000);
  void check();
}

function subscribe(callback: () => void) {
  listeners.add(callback);
  return () => { listeners.delete(callback); };
}

export function useConnection() {
  return useSyncExternalStore(subscribe, () => connection);
}

export function shopConnected() {
  return navigator.onLine && connection.online;
}

export const offlineMessage = "Offline or shop unavailable. Reconnect to view current records or save changes.";
