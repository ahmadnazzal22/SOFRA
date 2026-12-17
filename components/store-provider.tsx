"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { listStores } from "@/lib/partner";
import type { StoreSummary } from "@/lib/types";
import { useAuth } from "./auth-provider";

const STORAGE_KEY = "sofra.partner.store";

interface StoreContextValue {
  stores: StoreSummary[];
  loading: boolean;
  error: unknown;
  selectedStore: StoreSummary | null;
  selectedStoreId: string | null;
  permissions: string[];
  selectStore: (storeId: string) => void;
  reload: () => void;
}

const StoreContext = createContext<StoreContextValue | null>(null);

function readStoredStoreId(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function persistStoreId(storeId: string | null): void {
  try {
    if (storeId) window.localStorage.setItem(STORAGE_KEY, storeId);
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* storage unavailable */
  }
}

interface FetchedStores {
  /** Which session/attempt the payload belongs to. */
  key: string;
  stores: StoreSummary[];
  error: unknown;
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const [nonce, setNonce] = useState(0);
  const [fetched, setFetched] = useState<FetchedStores | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);

  const requestKey = `${status}:${user?.id ?? ""}:${nonce}`;

  // State is written only from the promise callbacks; `loading`, `stores` and
  // `error` are derived below, so the effect cannot queue a cascading render.
  useEffect(() => {
    if (status !== "authenticated") return;
    let active = true;
    listStores()
      .then((result) => {
        if (!active) return;
        const stored = readStoredStoreId();
        const candidate =
          result.find((store) => store.id === stored)?.id ?? result[0]?.id ?? null;
        persistStoreId(candidate);
        setChosen(candidate);
        setFetched({ key: requestKey, stores: result, error: null });
      })
      .catch((caught) => {
        if (!active) return;
        setFetched({ key: requestKey, stores: [], error: caught });
      });
    return () => {
      active = false;
    };
  }, [status, requestKey]);

  const active =
    status === "authenticated" && fetched?.key === requestKey ? fetched : null;

  const stores = useMemo(() => active?.stores ?? [], [active]);
  const loading = status === "authenticated" && active === null;
  const error = active?.error ?? null;

  const selectedStoreId =
    chosen !== null && stores.some((store) => store.id === chosen)
      ? chosen
      : (stores[0]?.id ?? null);

  const selectStore = useCallback((storeId: string) => {
    setChosen(storeId);
    persistStoreId(storeId);
  }, []);

  const reload = useCallback(() => setNonce((value) => value + 1), []);

  const selectedStore = useMemo(
    () => stores.find((store) => store.id === selectedStoreId) ?? null,
    [stores, selectedStoreId],
  );

  const value = useMemo<StoreContextValue>(
    () => ({
      stores,
      loading,
      error,
      selectedStore,
      selectedStoreId,
      permissions: selectedStore?.permissions ?? [],
      selectStore,
      reload,
    }),
    [stores, loading, error, selectedStore, selectedStoreId, selectStore, reload],
  );

  return <StoreContext.Provider value={value}>{children}</StoreContext.Provider>;
}

export function useStore(): StoreContextValue {
  const value = useContext(StoreContext);
  if (!value) throw new Error("useStore must be used within a StoreProvider");
  return value;
}
