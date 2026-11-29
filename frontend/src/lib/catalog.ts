import { useEffect, useState } from "react";
import { allPages } from "./api";
import { useConnection } from "./connectivity";
import type { Customer, Product } from "./contracts";

function useOptions<Item>(kind: "products" | "customers") {
  const { online, revision: connectionRevision } = useConnection();
  const [revision, setRevision] = useState(0);
  const key = `${revision}|${connectionRevision}`;
  const [state, setState] = useState<{ key: string; data: Item[]; loading: boolean; error?: unknown }>({ key, data: [], loading: true });
  useEffect(() => {
    if (!online) return;
    const controller = new AbortController();
    allPages<Item>(`/${kind}`, controller.signal).then(
      (data) => setState({ key, data, loading: false }),
      (error: unknown) => { if (!controller.signal.aborted) setState({ key, data: [], loading: false, error }); },
    );
    return () => controller.abort();
  }, [kind, key, online]);
  return { ...(online && state.key === key ? state : { data: [], loading: online, error: undefined }),
    retry: () => setRevision((value) => value + 1) };
}

export function useProducts() {
  return useOptions<Product>("products");
}

export function useCustomers() {
  return useOptions<Customer>("customers");
}
