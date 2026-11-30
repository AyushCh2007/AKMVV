import { useRef, useState } from "react";
import { api, ApiError } from "./api";

export type Attempt<T> = { key: string; body: T };

const pendingInMemory = new Set<string>();

export function hasUnresolvedReplay() {
  if (pendingInMemory.size) return true;
  try {
    return Object.keys(sessionStorage).some((slot) => slot === "akmvv:opening-stock" ||
      slot.startsWith("akmvv:write:") || (slot.startsWith("akmvv:draft:") && slot.endsWith(":confirmation")));
  } catch { return false; }
}

export function restore<T>(slot: string): T | null {
  try { return JSON.parse(sessionStorage.getItem(slot) ?? "null") as T | null; }
  catch { return null; }
}

export function store<T>(slot: string, value: T | null) {
  try {
    if (value === null) sessionStorage.removeItem(slot);
    else sessionStorage.setItem(slot, JSON.stringify(value));
  } catch { /* The active view still retains the request in memory. */ }
}

export function useReplay<T>(slot: string) {
  const [attempt, setAttempt] = useState(() => restore<Attempt<T>>(slot));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const running = useRef(false);
  async function send<R>(path: string, body: T) {
    if (running.current) return;
    running.current = true;
    const pending = attempt ?? { key: crypto.randomUUID(), body };
    setAttempt(pending);
    pendingInMemory.add(slot);
    store(slot, pending);
    setBusy(true);
    setError(undefined);
    try {
      const result = await api<R>(path, { method: "POST", key: pending.key, body: pending.body });
      setAttempt(null);
      store(slot, null);
      pendingInMemory.delete(slot);
      return result;
    } catch (cause) {
      setError(cause);
      if (cause instanceof ApiError && !cause.uncertain) {
        setAttempt(null);
        store(slot, null);
        pendingInMemory.delete(slot);
      }
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  return { attempt, busy, error, send, clearError: () => setError(undefined) };
}
