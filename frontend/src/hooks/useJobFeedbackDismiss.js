import { useCallback, useEffect, useState } from "react";

// This is purely presentation; the server's job status is never delayed.
export function useJobFeedbackDismiss(onDismiss, duration, paused = false, animate = true) {
  const [leaving, setLeaving] = useState(false);
  const dismiss = useCallback(() => {
    if (!animate || window.matchMedia("(prefers-reduced-motion: reduce)").matches) onDismiss();
    else setLeaving(true);
  }, [animate, onDismiss]);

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
