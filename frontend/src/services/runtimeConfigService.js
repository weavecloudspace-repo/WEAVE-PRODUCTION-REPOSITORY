import { api } from "./api";

const DEFAULT_CONFIG = {
  environment: "dev",
  production_like: false,
  features: {
    attendance: false,
    geofencing: false,
    ai_assistant: false,
    messaging: false,
    announcements: true,
    inbox: true,
  },
};

const CONFIG_CHANGED_EVENT = "weave:runtime-config-changed";
const CONFIG_READINESS_EVENT = "weave:runtime-config-readiness";
let cachedConfig = DEFAULT_CONFIG;
let loadPromise = null;
let configReadiness = "idle";

export const getRuntimeConfigReadiness = () => configReadiness;

function setConfigReadiness(next) {
  if (configReadiness === next) return;
  configReadiness = next;
  window.dispatchEvent(new CustomEvent(CONFIG_READINESS_EVENT));
}

export const getRuntimeConfigSnapshot = () => cachedConfig;

export const runtimeFeatureEnabled = (featureCode) =>
  cachedConfig?.features?.[featureCode] !== false;

export const loadRuntimeConfig = async () => {
  if (!loadPromise) {
    if (configReadiness !== "ready") setConfigReadiness("loading");
    loadPromise = api
      .get("/runtime-config", { auth: false, clearAuthOnUnauthorized: false })
      .then((response) => {
        cachedConfig = {
          ...DEFAULT_CONFIG,
          ...(response || {}),
          features: {
            ...DEFAULT_CONFIG.features,
            ...(response?.features || {}),
          },
        };
        window.dispatchEvent(new CustomEvent(CONFIG_CHANGED_EVENT));
        setConfigReadiness("ready");
        return cachedConfig;
      })
      .catch(() => {
        // Background failures do not invalidate a previously confirmed configuration.
        if (configReadiness !== "ready") setConfigReadiness("error");
        return cachedConfig;
      })
      .finally(() => {
        loadPromise = null;
      });
  }
  return loadPromise;
};

export const subscribeRuntimeConfig = (listener) => {
  window.addEventListener(CONFIG_CHANGED_EVENT, listener);
  return () => window.removeEventListener(CONFIG_CHANGED_EVENT, listener);
};

export const subscribeRuntimeConfigReadiness = (listener) => {
  window.addEventListener(CONFIG_READINESS_EVENT, listener);
  return () => window.removeEventListener(CONFIG_READINESS_EVENT, listener);
};
