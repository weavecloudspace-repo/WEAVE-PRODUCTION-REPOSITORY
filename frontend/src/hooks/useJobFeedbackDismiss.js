import { useCallback, useEffect, useState } from "react";

export function useJobFeedbackDismiss(onDismiss, duration, paused, job) {
  const [leavingJob, setLeavingJob] = useState(null);
  const leaving = leavingJob === job;
  const dismiss = useCallback(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) onDismiss();
    else setLeavingJob(job);
  }, [job, onDismiss]);

  useEffect(() => {
    if (leaving) {
      const timer = window.setTimeout(onDismiss, 180);
      return () => window.clearTimeout(timer);
    }
    if (paused || !(duration > 0)) return;
    const timer = window.setTimeout(dismiss, duration);
    return () => window.clearTimeout(timer);
  }, [dismiss, duration, leaving, onDismiss, paused]);

  return { leaving, dismiss };
}
