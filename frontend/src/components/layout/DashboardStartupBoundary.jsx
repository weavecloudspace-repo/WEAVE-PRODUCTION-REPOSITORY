import { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useLocation } from "react-router-dom";

import { readCachedBranding } from "../../features/tenant-branding/tenantBranding";
import { authSession } from "../../services/api";
import LoadingState from "../shared/LoadingState";
import {
  createDashboardStartupCoordinator,
  DASHBOARD_STARTUP_DEADLINE_MS,
  getStartupBrandingTenantId,
  isDashboardEntry,
} from "./dashboardStartup";
import { DashboardStartupContext } from "./dashboardStartupContext";

// The root may temporarily still carry the previous workspace's startup theme.
const DEFAULT_STARTUP_PRIMARY = "29 78 216";
const OVERLAY_CLASS =
  "fixed inset-0 z-[2100] m-0 h-[100dvh] max-h-none w-full max-w-none overflow-hidden border-0 bg-background p-0 text-text";

function readStartupTenant(pathname) {
  try {
    return getStartupBrandingTenantId(pathname, authSession.getUser());
  } catch {
    return "";
  }
}

function readStartupPrimary(tenantId, dark) {
  try {
    const branding = readCachedBranding(tenantId);
    if (!branding?.is_enabled || branding.is_default_theme) return DEFAULT_STARTUP_PRIMARY;

    const tokens = dark ? branding.dark_tokens : branding.light_tokens;
    return tokens["--color-primary"];
  } catch {
    return DEFAULT_STARTUP_PRIMARY;
  }
}

function DashboardStartupOverlay({ primary, timedOut }) {
  const dialogRef = useRef(null);
  const [useTopLayer] = useState(() =>
    typeof HTMLDialogElement !== "undefined" &&
      typeof HTMLDialogElement.prototype.showModal === "function",
  );

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return undefined;

    // Native modal isolation also covers dropdowns/toasts portaled to body,
    // not just the dashboard shell underneath this boundary.
    dialog.showModal();
    return () => dialog.close();
  }, []);

  const content = (
    <div className="grid h-full place-items-center px-5">
      {timedOut ? (
        <section role="alert" className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 text-center shadow-sm">
          <h1 className="text-lg font-semibold">The dashboard is taking too long to load</h1>
          <p className="mt-2 text-sm text-text-soft">
            Check your connection, then try loading the dashboard again.
          </p>
          <button
            type="button"
            className="mt-5 min-h-11 rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-on-primary"
            onClick={() => window.location.reload()}
          >
            Retry loading dashboard
          </button>
        </section>
      ) : <LoadingState label="Loading dashboard..." />}
    </div>
  );
  const style = { "--color-primary": primary };
  if (!useTopLayer) {
    return <div className={OVERLAY_CLASS} data-dashboard-startup-overlay="" style={style}>{content}</div>;
  }
  return (
    <dialog
      ref={dialogRef}
      className={OVERLAY_CLASS}
      aria-label="Dashboard startup"
      data-dashboard-startup-overlay=""
      onCancel={(event) => event.preventDefault()}
      style={style}
    >
      {content}
    </dialog>
  );
}

export default function DashboardStartupBoundary({ children }) {
  const { pathname } = useLocation();
  const [coordinator] = useState(() => createDashboardStartupCoordinator(isDashboardEntry(pathname)));
  const snapshot = useSyncExternalStore(
    coordinator.subscribe,
    coordinator.getSnapshot,
    coordinator.getSnapshot,
  );
  const { active, timedOut } = snapshot;

  useLayoutEffect(() => {
    coordinator.commit();
  }, [coordinator, snapshot]);

  useEffect(() => {
    if (!active) return undefined;
    const deadline = window.setTimeout(coordinator.deadlineExpired, DASHBOARD_STARTUP_DEADLINE_MS);
    return () => window.clearTimeout(deadline);
  }, [active, coordinator]);

  const context = useMemo(() => ({ coordinator, active }), [coordinator, active]);
  const startupTenant = active ? readStartupTenant(pathname) : "";
  const dark = active && document.documentElement.dataset.theme === "dark";
  const primary = useMemo(() => readStartupPrimary(startupTenant, dark), [startupTenant, dark]);

  return (
    <DashboardStartupContext.Provider value={context}>
      <div className="contents" inert={active || undefined}>
        {children}
      </div>
      {active && <DashboardStartupOverlay primary={primary} timedOut={timedOut} />}
    </DashboardStartupContext.Provider>
  );
}
