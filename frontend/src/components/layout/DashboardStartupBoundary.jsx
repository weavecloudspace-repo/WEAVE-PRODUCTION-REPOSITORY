import { useLayoutEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";

import { readCachedBranding } from "../../features/tenant-branding/tenantBranding";
import { authSession } from "../../services/api";
import LoadingState from "../shared/LoadingState";
import { isDashboardEntry, waitForDashboardStartup } from "./dashboardStartup";
import { DashboardStartupContext } from "./dashboardStartupContext";

function readStartupPrimary(pathname) {
  if (!isDashboardEntry(pathname) || /^\/superadmin(?:\/|$)/.test(pathname)) return undefined;

  try {
    const user = authSession.getUser();
    const branding = readCachedBranding(user?.tenant_id || user?.tenant?.id);
    if (!branding?.is_enabled || branding.is_default_theme) return undefined;

    const tokens = document.documentElement.dataset.theme === "dark"
      ? branding.dark_tokens
      : branding.light_tokens;
    return tokens["--color-primary"];
  } catch {
    // In a browser that blocks storage, use the workspace default.
    return undefined;
  }
}

export default function DashboardStartupBoundary({ children }) {
  const { pathname } = useLocation();
  const [pending, setPending] = useState(() => isDashboardEntry(pathname));
  const [startupPrimary] = useState(() => readStartupPrimary(pathname));
  const surfaceRef = useRef(null);

  useLayoutEffect(() => {
    if (!pending || !surfaceRef.current) return undefined;
    return waitForDashboardStartup(surfaceRef.current, () => setPending(false));
  }, [pending]);

  return (
    <DashboardStartupContext.Provider value={pending}>
      <div ref={surfaceRef} className="contents" inert={pending || undefined}>
        {children}
      </div>
      {pending && (
        <div
          className="fixed inset-0 z-[2100] grid place-items-center bg-background"
          data-dashboard-startup-overlay=""
          style={startupPrimary ? { "--color-primary": startupPrimary } : undefined}
        >
          <LoadingState label="Loading dashboard..." />
        </div>
      )}
    </DashboardStartupContext.Provider>
  );
}
