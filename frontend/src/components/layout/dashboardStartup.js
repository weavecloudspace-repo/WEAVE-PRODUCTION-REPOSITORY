const DASHBOARD_ENTRY = /^\/(admin|teacher|parent|student|superadmin)(?:\/|$)/i;
export const DASHBOARD_STARTUP_DEADLINE_MS = 60_000;
const SCHOOL_PICKER = /^\/(teacher|parent)\/schools(?:\/|$)/i;

export function isDashboardEntry(pathname) {
  return DASHBOARD_ENTRY.test(pathname);
}

export function getStartupBrandingTenantId(pathname, user) {
  const routeRole = DASHBOARD_ENTRY.exec(pathname)?.[1].toLowerCase();
  if (!routeRole || routeRole === "superadmin" || SCHOOL_PICKER.test(pathname)) return "";

  const role = String(user?.role || user?.actor_type || user?.account_type || "").toLowerCase();
  const accountRole = role === "tenant_admin" ? "admin" : role;
  if (routeRole !== accountRole) return "";

  return String(user?.tenant_id || user?.tenant?.id || "");
}

export function createDashboardStartupCoordinator(active) {
  const claims = new Set();
  const listeners = new Set();
  let snapshot = { active: Boolean(active), timedOut: false };

  const publish = (nextActive, timedOut = nextActive && snapshot.timedOut) => {
    snapshot = { active: nextActive, timedOut };
    listeners.forEach((listener) => listener());
  };

  return {
    getSnapshot: () => snapshot,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    acquire() {
      if (!snapshot.active) return undefined;
      const claim = Symbol("dashboard-startup");
      claims.add(claim);
      return () => {
        // Only the final release can make a commit ready to settle startup.
        if (claims.delete(claim) && claims.size === 0) publish(true);
      };
    },
    deadlineExpired() {
      if (snapshot.active && !snapshot.timedOut && claims.size > 0) publish(true, true);
    },
    commit() {
      // React calls this after the whole commit's child layout effects. A
      // fallback cleanup and the next stage claiming readiness are atomic.
      if (snapshot.active && claims.size === 0) publish(false);
    },
  };
}
