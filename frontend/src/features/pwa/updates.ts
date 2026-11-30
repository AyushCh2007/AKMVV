import { useSyncExternalStore } from "react";
import { hasInFlightWrite } from "../../lib/api";
import { shopConnected } from "../../lib/connectivity";
import { hasUnresolvedReplay } from "../../lib/replay";

const listeners = new Set<() => void>();
let registration: ServiceWorkerRegistration;
let waiting: ServiceWorker | null = null;
let deferredFor: ServiceWorker | null = null;
let controller: ServiceWorker | null;
let reloadRequired = false;
let activation: { worker: ServiceWorker; timer: number; channel: MessageChannel } | undefined;
let reloading = false;
let error = "";
let snapshot = { ready: false, deferred: false, activating: false, error };

function publish() {
  snapshot = {
    ready: Boolean(waiting || reloadRequired),
    deferred: Boolean(waiting && deferredFor === waiting),
    activating: Boolean(activation || reloading),
    error,
  };
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function usePwaUpdate() {
  return useSyncExternalStore(subscribe, () => snapshot);
}

function updateBlock() {
  if (!shopConnected()) return "Reconnect to the shop before updating.";
  if (hasInFlightWrite()) return "A shop request is still in progress. Wait for it to finish before updating.";
  if (hasUnresolvedReplay()) return "Recover the pending save before updating.";
  if (document.querySelector("dialog[open]")) return "Finish your recording, draft or dialog before updating.";
  const path = window.location.pathname;
  if ((path.startsWith("/new/") && !document.querySelector("[data-reloadable-receipt]")) ||
    path === "/shop" || /^\/(?:inventory|khata)\/new$/.test(path) || path.endsWith("/edit")) {
    return "Finish or leave this form before updating.";
  }
  return "";
}

function stopActivation() {
  if (!activation) return;
  clearTimeout(activation.timer);
  activation.channel.port1.close();
  activation = undefined;
}

function reloadIfSafe() {
  error = updateBlock();
  if (error) { publish(); return; }
  reloading = true;
  publish();
  window.location.reload();
}

export function trackUpdates(value: ServiceWorkerRegistration) {
  registration = value;
  const serviceWorker = navigator.serviceWorker;
  controller = serviceWorker.controller;
  const checkWaiting = () => {
    const next = registration.waiting;
    if (next && next !== waiting) error = "";
    waiting = next;
    publish();
  };
  const watchInstalling = () => registration.installing?.addEventListener("statechange", checkWaiting);
  checkWaiting();
  watchInstalling();
  registration.addEventListener("updatefound", watchInstalling);
  serviceWorker.addEventListener("controllerchange", () => {
    const next = serviceWorker.controller;
    const previous = controller;
    controller = next;
    if (!next || next === previous || reloading) return;
    waiting = registration.waiting;
    const requested = activation?.worker === next;
    stopActivation();
    reloadRequired = Boolean(previous);
    if (requested) reloadIfSafe();
    else publish();
  });

  const checkForUpdate = () => void registration.update().then(checkWaiting).catch(() => undefined);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") checkForUpdate();
  });
  window.addEventListener("online", checkForUpdate);
}

export function deferUpdate() {
  deferredFor = waiting;
  error = "";
  publish();
}

export function activateUpdate() {
  if (activation || reloading) return;
  error = updateBlock();
  if (error) { publish(); return; }
  const worker = registration.waiting;
  if (!worker) {
    if (reloadRequired) reloadIfSafe();
    else {
      waiting = null;
      publish();
    }
    return;
  }
  const channel = new MessageChannel();
  const fail = (message: string) => {
    stopActivation();
    error = message;
    publish();
  };
  activation = { worker, channel, timer: window.setTimeout(() => fail("The update did not finish. Try again."), 10_000) };
  channel.port1.onmessage = ({ data }: MessageEvent<{ error: string }>) => fail(data.error);
  publish();
  try { worker.postMessage({ type: "AKMVV_ACTIVATE_UPDATE" }, [channel.port2]); }
  catch { fail("The update could not be started. Try again."); }
}
