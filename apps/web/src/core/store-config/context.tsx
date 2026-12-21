"use client";

import { cacheStoreSnapshot, loadCachedStoreSnapshot } from "@/core/offline/offline-cache";
import { isOfflineNetworkFailure } from "@/core/offline/sync-worker";

import { useRouter } from "next/navigation";
import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import {
  ActiveStoreDetailsResponse,
  ApiError,
  AuthTokenResponse,
  ModuleFlags,
  StoreConfigPayload,
  StoreMembershipSummary,
  apiFetch,
  getAccessToken,
  refreshAccessToken,
  setAccessToken,
} from "@/core/auth/client";

interface StoreConfigContextValue {
  store: ActiveStoreDetailsResponse | null;
  stores: StoreMembershipSummary[];
  config: StoreConfigPayload | null;
  loading: boolean;
  error: string | null;
  isModuleEnabled: (flag: keyof ModuleFlags) => boolean;
  refreshStore: () => Promise<void>;
  switchStore: (storeId: string) => Promise<void>;
  logout: () => Promise<void>;
}

const StoreConfigContext = createContext<StoreConfigContextValue | null>(null);

async function fetchStoreSnapshot(): Promise<
  | { redirectTo: "/login" | "/onboarding" }
  | { store: ActiveStoreDetailsResponse; stores: StoreMembershipSummary[] }
> {
  const tryOfflineStoreFallback = async (): Promise<
    { store: ActiveStoreDetailsResponse; stores: StoreMembershipSummary[] } | null
  > => {
    const cached = await loadCachedStoreSnapshot();
    if (!cached) return null;
    const stores: StoreMembershipSummary[] = cached.allStores.map((s) => ({
      store_id: s.store_id,
      store_name: s.name,
      registration_type: s.registration_type,
      role: s.role,
      layout: s.config.layout,
    }));
    return { store: cached.store, stores };
  };

  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    const cached = await tryOfflineStoreFallback();
    if (cached) return cached;
  }

  try {
    if (!getAccessToken()) {
      const refreshed = await refreshAccessToken();
      if (!refreshed) {
        if (typeof navigator !== "undefined" && navigator.onLine === false) {
          const cached = await tryOfflineStoreFallback();
          if (cached) return cached;
        }
        return { redirectTo: "/login" };
      }
    }
    const myStores = await apiFetch<StoreMembershipSummary[]>("/api/v1/stores");
    if (myStores.length === 0) {
      return { redirectTo: "/onboarding" };
    }
    const current = await apiFetch<ActiveStoreDetailsResponse>("/api/v1/stores/current");
    await cacheStoreSnapshot(current);
    return { store: current, stores: myStores };
  } catch (err) {
    if (isOfflineNetworkFailure(err)) {
      const cached = await tryOfflineStoreFallback();
      if (cached) return cached;
    }
    throw err;
  }
}

export function StoreConfigProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [store, setStore] = useState<ActiveStoreDetailsResponse | null>(null);
  const [stores, setStores] = useState<StoreMembershipSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refreshStore = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await fetchStoreSnapshot();
      if ("redirectTo" in result) {
        router.replace(result.redirectTo);
        return;
      }
      setStores(result.stores);
      setStore(result.store);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Unable to load store configuration.");
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    let active = true;
    void fetchStoreSnapshot()
      .then((result) => {
        if (!active) return;
        if ("redirectTo" in result) {
          router.replace(result.redirectTo);
          return;
        }
        setStores(result.stores);
        setStore(result.store);
        setLoading(false);
      })
      .catch((err) => {
        if (!active) return;
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/login");
          return;
        }
        setError(err instanceof Error ? err.message : "Unable to load store configuration.");
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  useEffect(() => {
    const onAuthChanged = () => {
      if (!getAccessToken()) return;
      void fetchStoreSnapshot()
        .then((result) => {
          if ("redirectTo" in result) return;
          setStores(result.stores);
          setStore(result.store);
          setError(null);
        })
        .catch(() => {
          // Ignore background Activity-hidden errors; visible view refresh handles them
        });
    };
    window.addEventListener("px-auth-changed", onAuthChanged);
    return () => {
      window.removeEventListener("px-auth-changed", onAuthChanged);
    };
  }, []);

  const switchStore = useCallback(
    async (storeId: string) => {
      const res = await apiFetch<AuthTokenResponse>("/api/v1/auth/select-store", {
        method: "POST",
        body: JSON.stringify({ store_id: storeId }),
      });
      setAccessToken(res.access_token);
      await refreshStore();
    },
    [refreshStore]
  );

  const logout = useCallback(async () => {
    await fetch("/api/v1/auth/logout", { method: "POST", credentials: "include" });
    setAccessToken(null);
    router.push("/login");
  }, [router]);

  const isModuleEnabled = useCallback(
    (flag: keyof ModuleFlags) => Boolean(store?.config.modules[flag]),
    [store]
  );

  const value = useMemo<StoreConfigContextValue>(
    () => ({
      store,
      stores,
      config: store?.config ?? null,
      loading,
      error,
      isModuleEnabled,
      refreshStore,
      switchStore,
      logout,
    }),
    [store, stores, loading, error, isModuleEnabled, refreshStore, switchStore, logout]
  );

  return <StoreConfigContext.Provider value={value}>{children}</StoreConfigContext.Provider>;
}

export function useStoreConfig(): StoreConfigContextValue {
  const ctx = useContext(StoreConfigContext);
  if (!ctx) {
    throw new Error("useStoreConfig must be used inside <StoreConfigProvider />.");
  }
  return ctx;
}
