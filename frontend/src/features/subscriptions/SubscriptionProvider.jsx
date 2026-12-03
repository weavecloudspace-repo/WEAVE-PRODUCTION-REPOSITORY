import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
} from "react";
import { useLocation } from "react-router-dom";
import { authSession, getErrorMessage } from "../../services/api";
import { subscriptionService } from "../../services/subscriptionService";
import { getTokenPayload } from "../../utils/auth";
import { createSubscriptionRefresh, getSubscriptionScope } from "./subscriptionRefresh";
import {
  getSubscriptionStatusMeta,
  isAttentionStatus,
} from "./subscriptionConfig";
import { SubscriptionContext } from "./subscriptionContext";

export function SubscriptionProvider({ children }) {
  const location = useLocation();
  const token = useSyncExternalStore(authSession.subscribeToken, authSession.getToken);
  const scope = getSubscriptionScope(getTokenPayload(token));
  const isTenantAdmin = Boolean(scope);
  const [snapshot, setSnapshot] = useState(null);
  const [controller] = useState(() =>
    createSubscriptionRefresh({
      getScope: () => getSubscriptionScope(getTokenPayload(authSession.getToken())),
      getToken: authSession.getToken,
      getCurrent: subscriptionService.getCurrentSubscription,
      getEntitlements: subscriptionService.getSubscriptionEntitlements,
      getErrorMessage,
      update: setSnapshot,
    }),
  );

  const refreshSubscriptionState = useCallback(
    (options) => controller.refresh(options),
    [controller],
  );

  // Route changes no longer cancel the initial subscription read.
  // A recently completed read is reused when only the access token rotates.
  useEffect(() => {
    if (scope) refreshSubscriptionState({ silent: true, maxAgeMs: 120_000 });
    else controller.clear();
  }, [controller, scope, token, refreshSubscriptionState]);

  useEffect(() => () => controller.clear(), [controller]);

  useEffect(() => {
    if (isTenantAdmin && location.pathname === "/billing/subscription/verify") {
      refreshSubscriptionState();
    }
  }, [isTenantAdmin, location.pathname, refreshSubscriptionState]);

  useEffect(() => {
    if (!isTenantAdmin) return undefined;
    const resume = () => refreshSubscriptionState({ silent: true, maxAgeMs: 120_000 });
    const onVisible = () => {
      if (!document.hidden) resume();
    };
    const handlePullRefresh = () => refreshSubscriptionState({ silent: true });
    window.addEventListener("pageshow", resume);
    window.addEventListener("online", resume);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("weave:pull-refresh", handlePullRefresh);
    return () => {
      window.removeEventListener("pageshow", resume);
      window.removeEventListener("online", resume);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("weave:pull-refresh", handlePullRefresh);
    };
  }, [isTenantAdmin, refreshSubscriptionState]);

  const visibleSnapshot = snapshot?.scope === scope ? snapshot : null;
  const visibleCurrentSubscription = visibleSnapshot?.currentSubscription || null;
  const visibleEntitlements = visibleSnapshot?.entitlements || null;
  const visibleErrors = useMemo(
    () => visibleSnapshot?.errors || { currentSubscription: null, entitlements: null },
    [visibleSnapshot?.errors],
  );
  const isLoading = Boolean(visibleSnapshot?.loading);
  const isRefreshing = Boolean(visibleSnapshot?.refreshing);
  const planCode = visibleSnapshot?.planCode || null;
  const statusCode =
    visibleEntitlements?.subscription_status || visibleCurrentSubscription?.status || null;
  const statusMeta = getSubscriptionStatusMeta(statusCode);

  const getFeatureGuard = useCallback(
    (featureCode) => {
      if (!isTenantAdmin) {
        return { allowed: true, pending: false, reason: null };
      }

      if (isLoading || isRefreshing) {
        return { allowed: true, pending: true, reason: null };
      }

      const features = visibleEntitlements?.features;
      if (!features) {
        if (visibleErrors.entitlements) {
          return {
            allowed: false,
            pending: false,
            reason:
              "We couldn't confirm access for this feature. Refresh and try again.",
          };
        }
        return { allowed: true, pending: true, reason: null };
      }

      if (features[featureCode] === false) {
        return {
          allowed: false,
          pending: false,
          reason: null,
        };
      }

      return { allowed: true, pending: false, reason: null };
    },
    [
      isLoading,
      isRefreshing,
      isTenantAdmin,
      visibleEntitlements,
      visibleErrors.entitlements,
    ],
  );

  const getResourceGuard = useCallback(
    (resourceCode, { featureCode } = {}) => {
      const featureGuard = featureCode
        ? getFeatureGuard(featureCode)
        : { allowed: true, pending: false, reason: null };

      if (!featureGuard.allowed || featureGuard.pending) {
        return {
          allowed: featureGuard.allowed,
          pending: featureGuard.pending,
          reason: featureGuard.reason,
          usage: visibleEntitlements?.usage?.[resourceCode] || null,
        };
      }

      if (isTenantAdmin && !visibleEntitlements) {
        if (visibleErrors.entitlements) {
          return {
            allowed: false,
            pending: false,
            reason:
              "We couldn't confirm your plan limits. Refresh and try again.",
            usage: null,
          };
        }
        return {
          allowed: true,
          pending: true,
          reason: null,
          usage: null,
        };
      }

      const usage = visibleEntitlements?.usage?.[resourceCode];

      if (usage?.limit_reached) {
        return {
          allowed: false,
          pending: false,
          reason: "You have reached the limit for your current plan.",
          usage,
        };
      }

      return {
        allowed: true,
        pending: false,
        reason: null,
        usage: usage || null,
      };
    },
    [
      getFeatureGuard,
      isTenantAdmin,
      visibleEntitlements,
      visibleErrors.entitlements,
    ],
  );

  const value = useMemo(
    () => ({
      isTenantAdmin,
      currentSubscription: visibleCurrentSubscription,
      entitlements: visibleEntitlements,
      planCode,
      statusCode,
      statusMeta,
      isAttentionRequired: isAttentionStatus(statusCode),
      isLoading: isTenantAdmin ? isLoading : false,
      isRefreshing: isTenantAdmin ? isRefreshing : false,
      errors: visibleErrors,
      refreshSubscriptionState,
      getFeatureGuard,
      getResourceGuard,
    }),
    [
      getFeatureGuard,
      getResourceGuard,
      isLoading,
      isRefreshing,
      isTenantAdmin,
      planCode,
      refreshSubscriptionState,
      statusCode,
      statusMeta,
      visibleCurrentSubscription,
      visibleEntitlements,
      visibleErrors,
    ],
  );

  return (
    <SubscriptionContext.Provider value={value}>
      {children}
    </SubscriptionContext.Provider>
  );
}

export default SubscriptionProvider;
