// Capture the cold entry once. A later client-side navigation must not restart it.
export function isDashboardEntry(pathname) {
  return /^\/(admin|teacher|parent|student|superadmin)(?:\/|$)/.test(pathname);
}

export const dashboardStartupMarker = "[data-dashboard-startup-pending]";

export function waitForDashboardStartup(surface, onReady, {
  observe = (callback) => new MutationObserver(callback),
  frame = (callback) => window.requestAnimationFrame(callback),
  cancelFrame = (id) => window.cancelAnimationFrame(id),
} = {}) {
  let scheduled = null;
  let quietFrames = 0;
  let stopped = false;

  const stop = () => {
    stopped = true;
    observer.disconnect();
    if (scheduled !== null) cancelFrame(scheduled);
    scheduled = null;
  };

  const schedule = () => {
    if (stopped || scheduled !== null) return;
    scheduled = frame(() => {
      scheduled = null;
      if (surface.querySelector(dashboardStartupMarker)) {
        quietFrames = 0;
        return;
      }

      // A guard, lazy route and initial-data view can hand off over different
      // React commits. Do not expose the shell after a single quiet frame.
      quietFrames += 1;
      if (quietFrames < 2) {
        schedule();
      } else {
        stop();
        onReady();
      }
    });
  };

  const observer = observe(() => {
    if (surface.querySelector(dashboardStartupMarker)) quietFrames = 0;
    schedule();
  });
  observer.observe(surface, { childList: true, subtree: true });
  schedule();
  return stop;
}
