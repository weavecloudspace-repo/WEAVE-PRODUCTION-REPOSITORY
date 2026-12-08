import { useEffect } from "react";
import { ACADEMIC_JOBS_CHANGED } from "../../services/academicJobsService";
import { realtimeClient } from "../../services/realtimeClient";
import { BULK_IMPORT_REALTIME_EVENTS } from "../../services/realtimeEventMatchers";

export function subscribeJobUpdates(refresh, onConnection = () => {}, onMessage = () => {}) {
  // Coalesce simultaneous local and WebSocket progress signals, without polling.
  let timer;
  const schedule = () => {
    if (timer != null) return;
    timer = window.setTimeout(() => {
      timer = undefined;
      refresh();
    }, 150);
  };
  const unsubscribe = ["academic_job.changed", "bulk_import_job.changed", "bulk_import.changed", "bulk_import.queued", ...BULK_IMPORT_REALTIME_EVENTS]
    .map((type) => realtimeClient.subscribe(type, (message) => {
      onMessage(message);
      schedule();
    }));
  unsubscribe.push(realtimeClient.subscribeConnection(({ status }) => {
    onConnection(status);
    if (status === "ready" || status === "reconnected") schedule();
  }));
  window.addEventListener(ACADEMIC_JOBS_CHANGED, schedule);
  return () => {
    window.removeEventListener(ACADEMIC_JOBS_CHANGED, schedule);
    window.clearTimeout(timer);
    unsubscribe.forEach((stop) => stop());
  };
}

export function useJobEvents(refresh, enabled = true) {
  useEffect(() => {
    if (!enabled) return undefined;
    let alive = true;
    let loading = false;
    let pending = false;
    const reconcile = async (force = false) => {
      if (loading) {
        pending = true;
        return;
      }
      loading = true;
      try {
        do {
          pending = false;
          await refresh({ force });
          force = true;
        } while (pending && alive);
      } finally {
        loading = false;
      }
    };
    const stop = subscribeJobUpdates(() => reconcile(true));
    reconcile();
    return () => {
      alive = false;
      stop();
    };
  }, [enabled, refresh]);
}
