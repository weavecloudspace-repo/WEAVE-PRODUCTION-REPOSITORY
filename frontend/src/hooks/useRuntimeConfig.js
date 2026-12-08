import { useEffect, useState } from "react";

import {
  getRuntimeConfigReadiness,
  getRuntimeConfigSnapshot,
  loadRuntimeConfig,
  subscribeRuntimeConfig,
  subscribeRuntimeConfigReadiness,
} from "../services/runtimeConfigService";

export function useRuntimeConfig() {
  const [config, setConfig] = useState(getRuntimeConfigSnapshot);

  useEffect(() => {
    const sync = () => setConfig(getRuntimeConfigSnapshot());
    const unsubscribe = subscribeRuntimeConfig(sync);
    loadRuntimeConfig().then(sync);
    return unsubscribe;
  }, []);

  return config;
}

// Use the existing shared request; the default snapshot is not an access decision.
export function useRuntimeFeatureConfig() {
  const config = useRuntimeConfig();
  const [readiness, setReadiness] = useState(getRuntimeConfigReadiness);

  useEffect(() => {
    const sync = () => {
      const next = getRuntimeConfigReadiness();
      setReadiness(next);
      if (next === "ready") unsubscribe();
    };
    const unsubscribe = subscribeRuntimeConfigReadiness(sync);
    sync();
    return unsubscribe;
  }, []);

  return { config, readiness, retry: loadRuntimeConfig };
}
