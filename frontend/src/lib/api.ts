import { useEffect, useState } from "react";
import { offlineMessage, shopConnected, useConnection } from "./connectivity";

export class ApiError extends Error {
  constructor(message: string, readonly status = 0, readonly code = "network_error", readonly field?: string) {
    super(message);
  }
  get uncertain() { return this.status === 0 || this.status >= 500; }
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

let inFlightWrites = 0;
export const hasInFlightWrite = () => inFlightWrites > 0;

export async function api<T>(path: string, options: {
  method?: "GET" | "POST" | "PATCH"; body?: unknown; key?: string; signal?: AbortSignal;
} = {}): Promise<T> {
  if (!shopConnected()) throw new ApiError(offlineMessage);
  const headers = new Headers({ Accept: "application/json" });
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (options.key) headers.set("Idempotency-Key", options.key);
  const timeout = AbortSignal.timeout(15_000);
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
  const writes = options.method === "POST" || options.method === "PATCH";
  if (writes) inFlightWrites++;
  try {
    const response = await fetch(`/api/v1${path}`, {
      method: options.method, body: options.body === undefined ? undefined : JSON.stringify(options.body),
      headers, signal, credentials: "same-origin", cache: "no-store",
    });
    const decoded = await response.json().catch(() => null);
    if (!response.ok) {
      throw new ApiError(decoded?.error?.message ?? "The shop service could not complete the request.",
        response.status, decoded?.error?.code, decoded?.error?.field);
    }
    if (decoded === null) throw new ApiError("The shop service returned an unreadable response.");
    return decoded as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (options.signal?.aborted) throw error;
    throw new ApiError(timeout.aborted ? "The request timed out." : "Could not connect to the shop service.");
  } finally {
    if (writes) inFlightWrites--;
  }
}

export function query(values: Record<string, string | number | undefined>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return params.size ? `?${params}` : "";
}

type LoadState<T> = { key: string; data?: T; error?: unknown; loading: boolean };

export function useResource<T>(path: string) {
  const { online, revision: connectionRevision } = useConnection();
  const [revision, setRevision] = useState(0);
  const key = `${path}|${revision}|${connectionRevision}`;
  const [state, setState] = useState<LoadState<T>>({ key, loading: Boolean(path) });
  useEffect(() => {
    if (!path || !online) return;
    const controller = new AbortController();
    api<T>(path, { signal: controller.signal }).then(
      (data) => setState({ key, data, loading: false }),
      (error: unknown) => { if (!controller.signal.aborted) setState({ key, error, loading: false }); },
    );
    return () => controller.abort();
  }, [key, path, online]);
  return {
    ...(online && state.key === key ? state : { key, loading: Boolean(path && online) }),
    retry: () => setRevision((current) => current + 1),
  };
}

export async function allPages<T>(path: string, signal: AbortSignal): Promise<T[]> {
  const results: T[] = [];
  while (true) {
    const page = await api<{ items: T[]; total: number }>(
      path + query({ limit: 100, offset: results.length }), { signal },
    );
    results.push(...page.items);
    if (!page.items.length || results.length >= page.total) return results;
  }
}
