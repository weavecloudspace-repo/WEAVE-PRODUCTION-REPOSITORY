const emptySnapshot = () => ({
  scope: null,
  currentSubscription: null,
  entitlements: null,
  planCode: null,
  errors: { currentSubscription: null, entitlements: null },
  loading: false,
  refreshing: false,
});

export const getSubscriptionScope = (claims) =>
  claims?.actor_type === "tenant_admin" && claims.sub && claims.tenant_id
    ? JSON.stringify([claims.sub, claims.tenant_id])
    : null;

// Scope cached data and writes to the actor and school, not to one rotation of
// their access token. Replacing a request invalidates its result even when an
// underlying transport ignores abort.
export function createSubscriptionRefresh({
  getScope,
  getToken,
  getCurrent,
  getEntitlements,
  getErrorMessage,
  update,
  now = Date.now,
}) {
  let snapshot = emptySnapshot();
  let inFlight = null;
  let lastCompleteAt = null;

  function publish(next) {
    snapshot = next;
    update(next);
  }

  return {
    clear() {
      const previous = inFlight;
      inFlight = null;
      previous?.controller.abort();
      lastCompleteAt = null;
      if (snapshot.scope !== null) publish(emptySnapshot());
    },

    // A successful mutation must not await a read started before it committed.
    refresh({ silent = false, maxAgeMs = 0, force = false } = {}) {
      const scope = getScope();
      const token = getToken();
      if (!scope || !token) return Promise.resolve(null);
      if (!force && inFlight?.scope === scope && inFlight.token === token) {
        return inFlight.promise;
      }

      if (
        !force && maxAgeMs > 0 && snapshot.scope === scope && lastCompleteAt !== null &&
        now() - lastCompleteAt < maxAgeMs
      ) {
        return Promise.resolve(snapshot);
      }

      if (snapshot.scope !== scope) {
        snapshot = { ...emptySnapshot(), scope };
        lastCompleteAt = null;
      }
      inFlight?.controller.abort();
      lastCompleteAt = null;
      const controller = new AbortController();
      const request = { scope, token, controller, promise: null };
      inFlight = request;
      publish({ ...snapshot, loading: !silent || !snapshot.planCode, refreshing: silent });

      const read = (fetch) => Promise.resolve().then(() => fetch({ signal: controller.signal }));
      request.promise = Promise.allSettled([read(getCurrent), read(getEntitlements)])
        .then(([current, entitlements]) => {
          if (inFlight !== request) return null;
          inFlight = null;
          if (getScope() !== scope || getToken() !== token) return null;

          const currentOK = current.status === "fulfilled";
          const entitlementsOK = entitlements.status === "fulfilled";
          lastCompleteAt = currentOK && entitlementsOK ? now() : null;
          publish({
            ...snapshot,
            currentSubscription: currentOK ? current.value ?? null : snapshot.currentSubscription,
            entitlements: entitlementsOK ? entitlements.value ?? null : snapshot.entitlements,
            planCode:
              (entitlementsOK && entitlements.value?.plan) ||
              (currentOK && current.value?.plan_code) ||
              snapshot.planCode,
            errors: {
              currentSubscription: currentOK ? null : getErrorMessage(current.reason, "Failed to load current subscription."),
              entitlements: entitlementsOK ? null : getErrorMessage(entitlements.reason, "Failed to load subscription entitlements."),
            },
            loading: false,
            refreshing: false,
          });
          return snapshot;
        });
      return request.promise;
    },
  };
}
