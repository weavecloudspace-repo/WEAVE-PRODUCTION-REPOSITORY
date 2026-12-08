import { createContext, useContext, useLayoutEffect } from "react";

export const DashboardStartupContext = createContext(null);

export function useDashboardStartupPending(pending) {
  const startup = useContext(DashboardStartupContext);
  const coordinator = startup?.coordinator;

  useLayoutEffect(() => {
    if (!pending || !coordinator) return undefined;
    return coordinator.acquire();
  }, [coordinator, pending]);

  return Boolean(startup?.active);
}
