import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useApiResource, type Resource } from "./api";
import type { ConfigurationResponse } from "./types";

export type Config = ConfigurationResponse & {
  settings: Record<string, Record<string,unknown>>;
  strategy_params: Record<string, Record<string,unknown>>;
};

const Context = createContext<{
  resource: Resource<Config>;
  subscribe: () => () => void;
} | null>(null);

// One route owns the request. No account data or config survives a navigation.
export function ConfigurationScope({children, refreshKey = 0}: {children: ReactNode; refreshKey?: number}) {
  const [readers, setReaders] = useState(0);
  const subscribe = useCallback(() => {
    setReaders(count => count + 1);
    return () => setReaders(count => count - 1);
  }, []);
  const resource = useApiResource<Config>(readers ? "/api/v1/config" : null, refreshKey);
  const value = useMemo(() => ({resource, subscribe}), [resource, subscribe]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useConfiguration(enabled = true) {
  const context = useContext(Context);
  if (!context) throw new Error("Missing dashboard configuration scope");
  const {subscribe, resource} = context;
  useEffect(() => enabled ? subscribe() : undefined, [enabled, subscribe]);
  return enabled && !resource.data && !resource.error ? {...resource, loading: true} : resource;
}
