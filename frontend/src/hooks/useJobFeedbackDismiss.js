import { useCallback, useEffect, useState } from "react";

export function useJobFeedbackDismiss(onDismiss, duration, paused, job) {
  const [exit, setExit] = useState(null);
  const leaving = exit?.job === job;
  const dismiss = useCallback((reason = "manual") => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) onDismiss(reason);
    else setExit({ job, reason });
  }, [job, onDismiss]);

  useEffect(() => {
    if (leaving) {
      const timer = window.setTimeout(() => onDismiss(exit.reason), 180);
      return () => window.clearTimeout(timer);
    }
    if (paused || !(duration > 0)) return;
    const timer = window.setTimeout(() => dismiss("automatic"), duration);
    return () => window.clearTimeout(timer);
  }, [dismiss, duration, exit, leaving, onDismiss, paused]);

  return { leaving, dismiss };
}
